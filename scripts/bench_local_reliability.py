#!/usr/bin/env python
"""Measured, offline local-reliability benchmark for the PostgreSQL backend.

This is the FV-14 local performance and reliability baseline. It is offline
(``DEEP_RESEARCH_DISABLE_DOTENV=1``), uses only the loopback PostgreSQL test
database ``adr_test_v2`` on port 5433, and never mutates ``ADR_TEST_DATABASE_URL``
in the process environment.

What it measures (real, not synthetic):

* Connection-pool latency: read-only ``SELECT 1`` waves at concurrency 1, 5 and 10.
* Per level: p50 ms, p95 ms and throughput (queries / second).

Machine-readable output is ``docs/benchmarks/results/local_reliability.json`` by
default; the dashboard reads that file. No schema, data, dependency or network
change is made. The benchmark URL is derived in-process and passed explicitly to
callers; no URL (or part of one) is ever printed.

Usage:
    env -u PYTHONPATH -u VIRTUAL_ENV uv run python scripts/bench_local_reliability.py
    uv run python scripts/bench_local_reliability.py --requests-per-level 100
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "benchmarks" / "results" / "local_reliability.json"
BENCH_DB_NAME = "adr_test_v2"
BENCH_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
BENCH_PORT = 5433
FORBIDDEN_PORT = 5434
CONCURRENCY_LEVELS = (1, 5, 10)


def _offline_env() -> None:
    """Prevent any developer .env from switching on live mode or a remote backend."""
    os.environ["DEEP_RESEARCH_DISABLE_DOTENV"] = "1"
    os.environ["DEEP_RESEARCH_ENV_FILE"] = str(ROOT / "tests" / "__no_env_file__")


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile of an already sorted, non-empty sequence."""
    if not sorted_values:
        raise ValueError("percentile of an empty sequence")
    if not 0.0 <= q <= 1.0:
        raise ValueError("quantile must be between 0 and 1")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (len(sorted_values) - 1) * q
    lower = int(rank)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = rank - lower
    return float(sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction)


def _read_test_url() -> str:
    """Read only the ADR_TEST_DATABASE_URL key, from env or local .env files."""
    raw = os.environ.get("ADR_TEST_DATABASE_URL", "").strip()
    if raw:
        return raw
    for path in (ROOT / ".env", ROOT.parents[1] / ".env"):
        try:
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if line.strip().startswith("ADR_TEST_DATABASE_URL="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


def _bench_url() -> tuple[str | None, str | None]:
    """Derive the process-only benchmark URL; refuse anything but loopback :5433."""
    raw = _read_test_url()
    if not raw:
        return None, "ADR_TEST_DATABASE_URL is absent (no PostgreSQL benchmark URL)"
    try:
        parsed = make_url(raw)
        if parsed.host not in BENCH_HOSTS:
            return None, "benchmark requires a loopback PostgreSQL host"
        if parsed.port == FORBIDDEN_PORT:
            return None, "port 5434 is reserved and is never used by this benchmark"
        if parsed.port != BENCH_PORT:
            return None, "benchmark requires PostgreSQL on port 5433"
        target = parsed.set(database=BENCH_DB_NAME).render_as_string(hide_password=False)
    except Exception:
        return None, "ADR_TEST_DATABASE_URL could not be parsed as a PostgreSQL URL"
    return target, None


def _instrument(engine: Any, stats: dict[str, int]) -> None:
    """Count physical opens and pool checkouts using SQLAlchemy pool events."""

    @sa.event.listens_for(engine, "connect")
    def _on_connect(_dbapi_connection: Any, _record: Any) -> None:
        stats["opened"] += 1

    @sa.event.listens_for(engine, "checkout")
    def _on_checkout(_dbapi_connection: Any, _record: Any, _proxy: Any) -> None:
        stats["checkouts"] += 1


def run_wave(engine: Any, requests: int, concurrency: int, stats: dict[str, int]) -> dict[str, float | int]:
    """Run read-only SELECT 1 queries concurrently and summarize query latency."""
    if requests < concurrency or concurrency < 1:
        raise ValueError("requests must be at least concurrency")
    start_gate = threading.Event()
    latencies_ms: list[float] = []
    lock = threading.Lock()
    arrived = 0
    start = {key: stats[key] for key in ("opened", "checkouts", "timeouts", "errors")}

    def one_query() -> None:
        nonlocal arrived
        with lock:
            arrived += 1
            if arrived == concurrency:
                start_gate.set()
        start_gate.wait()
        started = time.perf_counter()
        try:
            with engine.connect() as connection:
                connection.execute(sa.text("SELECT 1")).scalar_one()
        except sa.exc.TimeoutError:
            with lock:
                stats["timeouts"] += 1
        except Exception:
            with lock:
                stats["errors"] += 1
        finally:
            with lock:
                latencies_ms.append((time.perf_counter() - started) * 1000.0)

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        list(executor.map(lambda _index: one_query(), range(requests)))
    elapsed = time.perf_counter() - started
    ordered = sorted(latencies_ms)
    opened = stats["opened"] - start["opened"]
    checkouts = stats["checkouts"] - start["checkouts"]
    return {
        "p50_ms": round(percentile(ordered, 0.5), 3),
        "p95_ms": round(percentile(ordered, 0.95), 3),
        "throughput_qps": round(requests / elapsed, 1),
        "timeouts": stats["timeouts"] - start["timeouts"],
        "errors": stats["errors"] - start["errors"],
        "opened": opened,
        "reused": max(0, checkouts - opened),
    }


def _hardware() -> dict[str, Any]:
    """Best-effort hardware snapshot; never secret."""
    info: dict[str, Any] = {"os": platform.platform(), "python": platform.python_version()}
    try:
        info["cpu_count"] = os.cpu_count()
    except Exception:
        info["cpu_count"] = None
    try:
        if sys.platform == "win32":
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemStatus()
            status.dwLength = ctypes.sizeof(_MemStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
            info["total_memory_bytes"] = status.ullTotalPhys
        else:
            info["total_memory_bytes"] = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except Exception:
        info["total_memory_bytes"] = None
    return info


def git_sha() -> str:
    """Short-lived git query; no repository mutation."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return completed.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def result(
    capability: str,
    metric: str,
    value: float | int | None,
    unit: str,
    higher_is_better: bool,
    fixture: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Build one dashboard row with the exact required key set."""
    return {
        "capability": capability,
        "metric": metric,
        "value": value,
        "unit": unit,
        "higher_is_better": higher_is_better,
        "fixture": fixture,
        "status": "measured" if value is not None else "skipped",
        "reason": reason if value is None else None,
    }


def main(argv: Sequence[str] | None = None) -> int:
    _offline_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="machine-readable JSON output path")
    parser.add_argument("--requests-per-level", type=int, default=200, help="SELECT 1 queries per concurrency level")
    args = parser.parse_args(argv)
    if args.requests_per_level < max(CONCURRENCY_LEVELS):
        print(f"--requests-per-level must be at least {max(CONCURRENCY_LEVELS)}", file=sys.stderr)
        return 2

    target_url, reason = _bench_url()
    results: list[dict[str, Any]] = []
    fixture = (
        f"adr_test_v2 on loopback:5433, SELECT 1 only, {args.requests_per_level} queries per level"
    )
    if target_url is None:
        for level in CONCURRENCY_LEVELS:
            results.append(result("pool", f"p50_ms_c{level}", None, "ms", False, fixture, reason))
            results.append(result("pool", f"p95_ms_c{level}", None, "ms", False, fixture, reason))
            results.append(result("pool", f"throughput_qps_c{level}", None, "qps", True, fixture, reason))
        lines = [f"pool skipped: {reason}"]
    else:
        engine = sa.create_engine(target_url)
        stats = {"opened": 0, "checkouts": 0, "timeouts": 0, "errors": 0}
        _instrument(engine, stats)
        lines = []
        try:
            for level in CONCURRENCY_LEVELS:
                wave = run_wave(engine, args.requests_per_level, level, stats)
                results.append(result("pool", f"p50_ms_c{level}", wave["p50_ms"], "ms", False, fixture))
                results.append(result("pool", f"p95_ms_c{level}", wave["p95_ms"], "ms", False, fixture))
                results.append(
                    result("pool", f"throughput_qps_c{level}", wave["throughput_qps"], "qps", True, fixture)
                )
                lines.append(
                    f"c{level} p50_ms={wave['p50_ms']} p95_ms={wave['p95_ms']} "
                    f"throughput_qps={wave['throughput_qps']} errors={wave['errors']}"
                )
        finally:
            engine.dispose()

    payload = {
        "suite": "local_reliability",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_sha": git_sha(),
        "env": {"os": platform.platform(), "python": platform.python_version()},
        "hardware": _hardware(),
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for line in lines:
        print(line)
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())