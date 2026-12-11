#!/usr/bin/env python3
"""Offline-by-default scheduled research runner for an OS scheduler.

Read a JSON jobs file, validate it strictly, and either print a dry-run plan or
run each enabled job through the existing ``deep_research.cli.run_once`` entry
point. This module adds no dependency and never changes provider settings:
``run_once`` builds its ``Settings`` from the current environment, whose
``research_mode`` defaults to ``offline`` (src/deep_research/core/config.py).

Exit codes: 0 = all ok, 1 = a run/lock failure, 2 = bad input.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

import structlog

# Standalone mypy invocation does not put src/ on its search path; the package resolves at runtime.
from deep_research.observability.redaction import redact_event  # type: ignore[import-not-found]

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_INPUT = 2

DEFAULT_LOCK_TIMEOUT_SECONDS = 3600.0
JOB_KEYS = frozenset({"name", "query", "tenant_id", "enabled"})
REQUIRED_JOB_KEYS = frozenset({"name", "query", "enabled"})


class _StdoutLogger:
    """Resolve ``sys.stdout`` on every emit; never cache a captured (then closed) stream."""

    def msg(self, message: str, **_kwargs: Any) -> None:
        print(message, file=sys.stdout, flush=True)

    log = debug = info = warning = warn = error = critical = exception = fatal = failure = err = msg


# A private logger avoids mutating the process-wide structlog configuration: a global
# configure() would capture pytest's capsys stream and break every later test on close.
logger = structlog.wrap_logger(
    _StdoutLogger(),
    processors=[
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_event,
        structlog.processors.JSONRenderer(),
    ],
)


class JobsFileError(ValueError):
    """Invalid jobs file or job definition (mapped to exit code 2)."""


class LockBusy(RuntimeError):
    """Another scheduler run already holds the overlap lock (exit code 1)."""


@dataclass(frozen=True)
class Job:
    """One validated job. Only fields declared in the jobs file are accepted."""

    name: str
    query: str
    enabled: bool
    tenant_id: str | None = None


@dataclass(frozen=True)
class Lock:
    """Handle for the exclusive overlap lock; release on exit."""

    path: Path

    def release(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def __enter__(self) -> Lock:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


def _require_string(value: Any, label: str, *, max_length: int) -> str:
    if not isinstance(value, str):
        raise JobsFileError(f"{label}: must be a string")
    text = value.strip()
    if not text:
        raise JobsFileError(f"{label}: must not be empty")
    if "\x00" in text:
        raise JobsFileError(f"{label}: must not contain null characters")
    if len(text) > max_length:
        raise JobsFileError(f"{label}: must be at most {max_length} characters")
    return text


def _parse_job(item: Any, index: int, seen: set[str]) -> Job:
    label = f"jobs[{index}]"
    if not isinstance(item, dict):
        raise JobsFileError(f"{label}: must be an object")
    unknown = sorted(str(key) for key in set(item) - JOB_KEYS)
    if unknown:
        raise JobsFileError(f"{label}: unknown key(s): {', '.join(unknown)}")
    missing = sorted(REQUIRED_JOB_KEYS - set(item))
    if missing:
        raise JobsFileError(f"{label}: missing key(s): {', '.join(missing)}")
    name = _require_string(item["name"], f"{label}.name", max_length=200)
    if name in seen:
        raise JobsFileError(f"{label}.name: duplicate job name")
    seen.add(name)
    query = _require_string(item["query"], f"{label}.query", max_length=10_000)
    enabled = item["enabled"]
    if not isinstance(enabled, bool):
        raise JobsFileError(f"{label}.enabled: must be true or false")
    raw_tenant = item.get("tenant_id")
    tenant_id = None if raw_tenant is None else _require_string(raw_tenant, f"{label}.tenant_id", max_length=200)
    return Job(name=name, query=query, enabled=enabled, tenant_id=tenant_id)


def _job_list(raw: Any) -> list[Any]:
    if isinstance(raw, dict):
        if set(raw) != {"jobs"}:
            raise JobsFileError("top-level object may only contain the 'jobs' key")
        items = raw["jobs"]
    elif isinstance(raw, list):
        items = raw
    else:
        raise JobsFileError("jobs file must be a JSON array or an object with a single 'jobs' array")
    if not isinstance(items, list):
        raise JobsFileError("'jobs' must be an array")
    return items


def parse_jobs(raw: Any) -> list[Job]:
    """Strictly validate a decoded jobs document; error messages contain no values."""
    seen: set[str] = set()
    return [_parse_job(item, index, seen) for index, item in enumerate(_job_list(raw))]


def load_jobs(path: str | Path) -> list[Job]:
    """Read and validate the jobs file. No network, LLM or DB access."""
    file = Path(path).expanduser()
    if not file.is_file():
        raise JobsFileError("jobs file not found")
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        raise JobsFileError("jobs file must be UTF-8 text") from None
    except json.JSONDecodeError as exc:
        raise JobsFileError(f"jobs file is not valid JSON (line {exc.lineno}, column {exc.colno})") from None
    except OSError as exc:
        raise JobsFileError(f"jobs file could not be read ({type(exc).__name__})") from None
    return parse_jobs(raw)


def lock_path_for(jobs_file: str | Path, state_dir: str | Path) -> Path:
    """Stable lock path per jobs file, so two schedulers contend for one lock."""
    key = hashlib.sha256(str(Path(jobs_file).expanduser().resolve()).encode("utf-8")).hexdigest()[:16]
    return Path(state_dir).expanduser() / f"scheduled_research-{key}.lock"


def _write_lock(path: Path) -> None:
    payload = json.dumps({"pid": os.getpid(), "created_at": datetime.now(timezone.utc).isoformat()})
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(payload)


def _is_stale(path: Path, timeout_seconds: float) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        created = datetime.fromisoformat(str(data["created_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return True
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - created > timedelta(seconds=timeout_seconds)


def acquire_lock(path: Path, timeout_seconds: float) -> Lock:
    """Create an exclusive lock, reclaiming it only when older than the timeout."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _write_lock(path)
        return Lock(path)
    except FileExistsError:
        pass
    if _is_stale(path, timeout_seconds):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        try:
            _write_lock(path)
            return Lock(path)
        except FileExistsError:
            pass
    raise LockBusy("another scheduled run holds the lock")


async def _submit(job: Job) -> Any:
    # Imported lazily: dry-run and validation never touch the research engine.
    from deep_research.cli import run_once  # type: ignore[import-not-found]

    if job.tenant_id is None:
        return await run_once(job.query, [], mode=None)
    from deep_research.tenancy.context import (  # type: ignore[import-not-found]
        TenantContext,
        bind_tenant_context,
        reset_tenant_context,
    )

    binding = bind_tenant_context(TenantContext(tenant_id=job.tenant_id))
    try:
        return await run_once(job.query, [], mode=None)
    finally:
        reset_tenant_context(binding)


def run_research_job(job: Job) -> Any:
    """Start one run through the existing CLI service function, settings untouched."""
    return asyncio.run(_submit(job))


def _execute(jobs: list[Job], *, runner: Callable[[Job], Any]) -> int:
    enabled = succeeded = failed = 0
    for job in jobs:
        if not job.enabled:
            logger.info("job_skipped", job=job.name, reason="disabled")
            continue
        enabled += 1
        try:
            runner(job)
        except Exception as exc:  # one job must never stop the others
            failed += 1
            logger.warning("job_failed", job=job.name, error_type=type(exc).__name__)
        else:
            succeeded += 1
            logger.info("job_succeeded", job=job.name)
    logger.info("run_summary", enabled=enabled, succeeded=succeeded, failed=failed)
    return EXIT_FAILED if failed else EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scheduled_research", description="Run scheduled research jobs safely")
    parser.add_argument("jobs", help="path to the JSON jobs file")
    parser.add_argument("--execute", action="store_true", help="run enabled jobs (default: print a dry-run plan)")
    parser.add_argument("--state-dir", default=None, help="directory for the overlap lock file")
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=DEFAULT_LOCK_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help="age after which an existing lock is treated as stale (default: 3600)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:  # noqa: C901 - flat CLI dispatch
    args = build_parser().parse_args(argv)
    if args.lock_timeout <= 0:
        print("error: --lock-timeout must be greater than zero", file=sys.stderr)
        return EXIT_BAD_INPUT
    try:
        jobs = load_jobs(args.jobs)
    except JobsFileError as exc:
        print(f"jobs file error: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT
    if not args.execute:
        for job in jobs:
            if job.enabled:
                print(json.dumps({"name": job.name, "query": job.query}, ensure_ascii=False))
        return EXIT_OK
    state_dir = args.state_dir or str(Path(tempfile.gettempdir()) / "deep_research_scheduled")
    lock_path = lock_path_for(args.jobs, state_dir)
    try:
        lock = acquire_lock(lock_path, args.lock_timeout)
    except LockBusy:
        logger.warning("lock_busy")
        return EXIT_FAILED
    except OSError as exc:
        logger.error("lock_error", error_type=type(exc).__name__)
        return EXIT_FAILED
    with lock:
        return _execute(jobs, runner=run_research_job)


if __name__ == "__main__":
    raise SystemExit(main())
