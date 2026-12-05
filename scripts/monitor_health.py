"""Small local health monitor for an OS scheduler (loopback only, no alert delivery).

Checks GET /health and /ready, optionally /metrics, and emits one JSON line per HTTP check:
UTC timestamp, endpoint, status code, latency in ms, ok/fail and the consecutive-cycle failure
count. No headers, tokens or response bodies are logged. A bearer token can be supplied only by
naming an environment variable with --token-env; it is never accepted as a CLI value or printed.

Exit codes: 0 healthy, 1 unhealthy (a --once failure or N consecutive failed cycles), 2 bad args.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT_S = 5.0
DEFAULT_MAX_FAILURES = 3
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ENDPOINTS = ("/health", "/ready")


class UsageError(Exception):
    """Raised when arguments or the target URL are not allowed."""


@dataclass(frozen=True)
class Config:
    base_url: str
    once: bool
    interval: float | None
    max_consecutive_failures: int
    timeout: float
    out: Path | None
    include_metrics: bool
    token: str | None = None


def _validate_base_url(base_url: str) -> str:
    """Same loopback-only guard as scripts/load_smoke.py; userinfo is dropped, never forwarded."""
    parts = urlsplit(base_url)
    if parts.scheme not in {"http", "https"}:
        raise UsageError("--base-url must use http:// or https://")
    host = parts.hostname
    if host is None:
        raise UsageError("--base-url must include a host")
    if host not in LOCAL_HOSTS:
        raise UsageError(f"refusing non-loopback host {host!r}: only 127.0.0.1, localhost and ::1 are allowed")
    netloc = parts.netloc.rsplit("@", 1)[-1]
    safe = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    return safe.rstrip("/")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="loopback API base URL")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="run one cycle and exit (default)")
    mode.add_argument("--interval", type=float, metavar="SECONDS", help="repeat every SECONDS")
    parser.add_argument(
        "--max-consecutive-failures",
        type=int,
        default=DEFAULT_MAX_FAILURES,
        help=f"unhealthy cycles before exit 1 (default {DEFAULT_MAX_FAILURES})",
    )
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT_S, help=f"per-request timeout in seconds (default {DEFAULT_TIMEOUT_S})"
    )
    parser.add_argument("--out", type=Path, help="append JSON lines to this file")
    parser.add_argument("--include-metrics", action="store_true", help="also check GET /metrics")
    parser.add_argument("--token-env", metavar="ENV_VAR", help="name of env var holding an optional bearer token")
    return parser


def config_from_args(args: argparse.Namespace) -> Config:
    """Validate everything before any request; the token is read from the named env var only."""
    base_url = _validate_base_url(args.base_url)
    if args.interval is not None and args.interval <= 0:
        raise UsageError("--interval must be greater than 0")
    if args.max_consecutive_failures < 1:
        raise UsageError("--max-consecutive-failures must be at least 1")
    if args.timeout <= 0:
        raise UsageError("--timeout must be greater than 0")
    token: str | None = None
    if args.token_env:
        token = os.environ.get(args.token_env, "")
        if not token.strip():
            raise UsageError(f"token env var {args.token_env!r} is not set")
    return Config(
        base_url=base_url,
        once=args.interval is None,
        interval=args.interval,
        max_consecutive_failures=args.max_consecutive_failures,
        timeout=args.timeout,
        out=args.out,
        include_metrics=args.include_metrics,
        token=token,
    )


def _probe(client: httpx.Client, url: str, headers: dict[str, str], endpoint: str, cycle: int) -> tuple[dict[str, Any], bool]:
    began = time.perf_counter()
    status: int | None = None
    error: str | None = None
    try:
        response = client.get(url, headers=headers)
        status = response.status_code
        ok = 200 <= status < 300
    except httpx.TimeoutException:
        error = "timeout"
        ok = False
    except Exception as exc:  # noqa: BLE001 - one failed probe must never abort the monitor
        error = type(exc).__name__
        ok = False
    record = {
        "ts": _utc_now(),
        "cycle": cycle,
        "endpoint": endpoint,
        "status": status,
        "latency_ms": round((time.perf_counter() - began) * 1000, 2),
        "ok": ok,
        "error": error,
    }
    return record, ok


def _run_cycle(
    session: httpx.Client, config: Config, headers: dict[str, str], endpoints: list[str], cycle: int
) -> tuple[list[dict[str, Any]], bool]:
    """Probe every endpoint once; the cycle fails if any required probe fails."""
    records: list[dict[str, Any]] = []
    cycle_ok = True
    for endpoint in endpoints:
        record, ok = _probe(session, f"{config.base_url}{endpoint}", headers, endpoint, cycle)
        records.append(record)
        cycle_ok = cycle_ok and ok
    return records, cycle_ok


def _emit(record: dict[str, Any], cycle_ok: bool, consecutive: int, emit: Callable[[str], None] | None, handle: Any) -> None:
    """Write one JSON line, with no headers, tokens or response bodies."""
    record["cycle_ok"] = cycle_ok
    record["consecutive_failures"] = consecutive
    line = json.dumps(record, sort_keys=True)
    if emit is not None:
        emit(line)
        return
    print(line)
    if handle is not None:
        handle.write(line + "\n")
        handle.flush()


def run(
    config: Config,
    *,
    client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
    emit: Callable[[str], None] | None = None,
    max_cycles: int | None = None,
) -> int:
    """Run cycles until healthy, N consecutive failures, --once, or the test-only cycle cap."""
    owns_client = client is None
    session = client or httpx.Client(timeout=config.timeout, follow_redirects=False)
    headers = {"Authorization": f"Bearer {config.token}"} if config.token else {}
    endpoints = [*ENDPOINTS, *(["/metrics"] if config.include_metrics else [])]
    handle = config.out.open("a", encoding="utf-8") if config.out else None
    cycle = 0
    consecutive = 0
    try:
        while True:
            cycle += 1
            records, cycle_ok = _run_cycle(session, config, headers, endpoints, cycle)
            consecutive = 0 if cycle_ok else consecutive + 1
            for record in records:
                _emit(record, cycle_ok, consecutive, emit, handle)
            if config.once:
                return 0 if cycle_ok else 1
            if consecutive >= config.max_consecutive_failures:
                return 1
            if max_cycles is not None and cycle >= max_cycles:
                return 0
            sleep(config.interval or 0.0)
    finally:
        if handle is not None:
            handle.close()
        if owns_client:
            session.close()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = config_from_args(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return run(config)


if __name__ == "__main__":
    raise SystemExit(main())
