#!/usr/bin/env python
"""Measured, offline local performance and reliability baseline (FV-14).

This script measures a self-hosted install on one machine against the loopback
PostgreSQL test database ``adr_test`` on port 5433. It opens no socket to a
remote host, makes no paid/live call, performs no DDL/migration and never
touches port 5434. The database URL is derived in-process and never printed.

Measured:
* API p50/p95/throughput for /health, /version, /ready and an authenticated
  research lookup, served by a uvicorn child this script starts itself.
* Jobs on the real in-process queue at concurrency 1, 5 and 10.
* Read-only SELECT 1 pool waves at concurrency 1, 5 and 10.
* System CPU and process peak working set during the workload.
* API restart (graceful stop, then restart) with only child PIDs this script
  started, checking that exactly one API process remains and DB state is intact.
* DB interruption using pg_terminate_backend on connections this script tagged
  with application_name='adr-fv14' and datname='adr_test' only.

The optional long soak is deliberately skipped; see the result row.
Machine-readable output: docs/benchmarks/results/local_reliability.json.

Usage:
    env -u PYTHONPATH -u VIRTUAL_ENV uv run python scripts/bench_local_reliability.py --with-lock
    env -u PYTHONPATH -u VIRTUAL_ENV uv run python scripts/bench_local_reliability.py --requests-per-level 100
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import sqlalchemy as sa
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "benchmarks" / "results" / "local_reliability.json"
BENCH_DB_NAME = "adr_test"
BENCH_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
BENCH_PORT = 5433
FORBIDDEN_PORT = 5434
CONCURRENCY_LEVELS = (1, 5, 10)
APP_NAME = "adr-fv14"
LOCK_DIR = Path.home() / ".adr-locks" / "pytest"
LOCK_OWNER = "FV-14"
LOCK_WAIT_SECONDS = 2700
API_START_TIMEOUT_SECONDS = 90
BENCH_BUDGET_SECONDS = 20 * 60
LOCAL_TOKEN: str = secrets.token_urlsafe(32)  # generated per run; never logged or written to results
TERMINAL_JOB_STATES = frozenset({"finished", "failed", "canceled"})
TERMINATE_SQL = """\
SELECT pg_terminate_backend(pid) FROM pg_stat_activity
 WHERE pid = :pid AND application_name = :app AND datname = :db
   AND pid <> pg_backend_pid()
"""


@contextmanager
def offline_env() -> Iterator[None]:
    """Disable .env/live providers for this process and restore the env on exit."""
    saved = dict(os.environ)
    os.environ["DEEP_RESEARCH_DISABLE_DOTENV"] = "1"
    os.environ["DEEP_RESEARCH_ENV_FILE"] = str(ROOT / "tests" / "__no_env_file__")
    for key in list(os.environ):
        keep = {"DEEP_RESEARCH_DISABLE_DOTENV", "DEEP_RESEARCH_ENV_FILE"}
        if key.startswith("DEEP_RESEARCH_") and key not in keep:
            os.environ.pop(key, None)
        elif key in {"ADR_REDIS_URL", "ADR_DATABASE_URL", "ADR_NEO4J_URI"}:
            os.environ.pop(key, None)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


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


def summarize(latencies_ms: Sequence[float], elapsed: float, unit: str = "req") -> dict[str, float | int]:
    """Summarize a wave; throughput counts attempts, not only successes."""
    ordered = sorted(latencies_ms)
    return {
        "p50_ms": round(percentile(ordered, 0.5), 3),
        "p95_ms": round(percentile(ordered, 0.95), 3),
        "throughput": round(len(ordered) / elapsed, 1) if elapsed > 0 else 0.0,
        "unit": unit,
    }


def _read_test_url() -> str:
    """Read only the ADR_TEST_DATABASE_URL key, from env or the local .env file."""
    raw = os.environ.get("ADR_TEST_DATABASE_URL", "").strip()
    if raw:
        return raw
    path = ROOT / ".env"
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip().startswith("ADR_TEST_DATABASE_URL="):
                return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _bench_url() -> tuple[str | None, str | None]:
    """Derive a process-only URL for adr_test; never mutate the environment."""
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


def _child_env(test_url: str) -> dict[str, str]:
    """Sanitized environment for every child the benchmark starts."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("ADR_", "DEEP_RESEARCH_"))}
    env.update(
        {
            "ADR_TEST_DATABASE_URL": test_url,
            "ADR_DATABASE_URL": test_url,
            "DEEP_RESEARCH_DISABLE_DOTENV": "1",
            "DEEP_RESEARCH_ENV_FILE": str(ROOT / "tests" / "__no_env_file__"),
            "DEEP_RESEARCH_RESEARCH_MODE": "offline",
            "DEEP_RESEARCH_AGENT_MODE": "deterministic",
            "DEEP_RESEARCH_API_MAX_CONCURRENT_RESEARCH": "10",
            "DEEP_RESEARCH_API_RATE_LIMIT_PER_CLIENT": "0",
            "DEEP_RESEARCH_MAX_RESEARCH_TIME_SECONDS": "60",
            "DEEP_RESEARCH_CONTROL_TOKEN": LOCAL_TOKEN,
            "DEEP_RESEARCH_API_TOKENS": json.dumps(
                {LOCAL_TOKEN: ["research:read", "research:submit", "control:admin"]}
            ),
            "DEEP_RESEARCH_HITL_STORE": "file",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


@contextmanager
def pytest_lock(with_lock: bool, wait_seconds: int = LOCK_WAIT_SECONDS) -> Iterator[bool]:
    """Hold the shared pytest lock; remove only the directory this call created."""
    if not with_lock:
        yield False
        return
    deadline = time.monotonic() + wait_seconds
    created = False
    while not created:
        try:
            LOCK_DIR.mkdir(parents=True, exist_ok=False)
            created = True
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise RuntimeError("pytest lock is held by another run") from None
            time.sleep(60)
    try:
        (LOCK_DIR / "owner.txt").write_text(LOCK_OWNER + "\n", encoding="utf-8")
        yield True
    finally:
        (LOCK_DIR / "owner.txt").unlink(missing_ok=True)
        LOCK_DIR.rmdir()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_api(env: dict[str, str], port: int) -> tuple[subprocess.Popen[bytes], str]:
    """Start one uvicorn child; return its handle and loopback base URL."""
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "deep_research.api.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-access-log",
        "--log-level",
        "warning",
    ]
    options: dict[str, Any] = {"env": env, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(command, **options)
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + API_START_TIMEOUT_SECONDS
    with httpx.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("API child exited before becoming ready")
            try:
                if client.get(f"{base_url}/health").status_code == 200:
                    return process, base_url
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
    _stop_api(process)
    raise RuntimeError("API child did not become ready in time")


def _stop_api(process: subprocess.Popen[bytes], graceful: bool = True) -> None:
    """Stop only the child PID this script started."""
    if process.poll() is not None:
        return
    if graceful:
        try:
            if sys.platform == "win32":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                process.send_signal(signal.SIGINT)
            process.wait(timeout=15)
            return
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
    process.kill()
    process.wait(timeout=15)


def _run_wave(operation: Callable[[int], None], requests: int, concurrency: int) -> tuple[list[float], float, int]:
    """Run a gated concurrent wave; return latencies, elapsed seconds and error count."""
    if requests < concurrency or concurrency < 1:
        raise ValueError("requests must be at least concurrency")
    gate = threading.Event()
    lock = threading.Lock()
    arrived = 0
    latencies: list[float] = []
    errors = 0

    def one(index: int) -> None:
        nonlocal arrived, errors
        with lock:
            arrived += 1
            if arrived == concurrency:
                gate.set()
        gate.wait()
        started = time.perf_counter()
        try:
            operation(index)
        except Exception:
            with lock:
                errors += 1
        finally:
            with lock:
                latencies.append((time.perf_counter() - started) * 1000.0)

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        list(executor.map(one, range(requests)))
    return latencies, time.perf_counter() - started, errors


def _api_rows(base_url: str, headers: dict[str, str], requests: int) -> list[dict[str, Any]]:
    """Measure key endpoints through the real ASGI stack with httpx."""
    targets = (
        ("health", "/health"),
        ("version", "/version"),
        ("ready", "/ready"),
        ("research_lookup", "/research/00000000-0000-0000-0000-000000000000"),
    )
    rows: list[dict[str, Any]] = []
    with httpx.Client(base_url=base_url, headers=headers, timeout=10.0) as client:
        for name, path in targets:
            latencies, elapsed, errors = _run_wave(lambda index, p=path: _get(client, p), requests, 5)
            summary = summarize(latencies, elapsed, "request")
            fixture = f"offline uvicorn child, GET {path}, {requests} requests, concurrency 5"
            rows.append(result("api", f"p50_ms_{name}", summary["p50_ms"], "ms", False, fixture))
            rows.append(result("api", f"p95_ms_{name}", summary["p95_ms"], "ms", False, fixture))
            rows.append(result("api", f"req_per_s_{name}", summary["throughput"], "req/s", True, fixture))
            rows.append(result("api", f"errors_{name}", errors, "count", False, fixture))
    return rows


def _get(client: httpx.Client, path: str) -> None:
    response = client.get(path)
    if response.status_code >= 500:
        raise RuntimeError("endpoint returned server error")


def _offline_job(payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministic in-process job: no network, provider or DB access."""
    time.sleep(0.005)
    return {"objective": str(payload.get("objective", "")), "ok": True}


def _job_rows(requests: int) -> list[dict[str, Any]]:
    """Measure the real InProcessQueue at the three required concurrency levels."""
    from deep_research.scale.queue import InProcessQueue, TERMINAL

    rows: list[dict[str, Any]] = []
    for level in CONCURRENCY_LEVELS:
        queue = InProcessQueue(func=_offline_job, workers=10)

        def operation(index: int, q: InProcessQueue = queue) -> None:
            job_id = q.submit({"objective": f"fv14-{index}"})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                state = q.status(job_id)
                if state["status"] in TERMINAL:
                    if state["status"] != "finished":
                        raise RuntimeError(str(state["error"] or "job did not finish"))
                    return
                time.sleep(0.001)
            raise TimeoutError("job did not reach a terminal state")

        latencies, elapsed, errors = _run_wave(operation, requests, level)
        summary = summarize(latencies, elapsed, "job")
        fixture = f"offline InProcessQueue, {requests} jobs, concurrency {level}"
        rows.append(result("jobs", f"p50_ms_c{level}", summary["p50_ms"], "ms", False, fixture))
        rows.append(result("jobs", f"p95_ms_c{level}", summary["p95_ms"], "ms", False, fixture))
        rows.append(result("jobs", f"jobs_per_s_c{level}", summary["throughput"], "jobs/s", True, fixture))
        rows.append(result("jobs", f"errors_c{level}", errors, "count", False, fixture))
        queue._pool.shutdown(wait=True)
    return rows


def _pool_rows(url: str, requests: int) -> list[dict[str, Any]]:
    """Read-only SELECT 1 waves on adr_test through a SQLAlchemy pool."""
    engine = sa.create_engine(url, pool_pre_ping=True)
    stats = {"opened": 0, "checkouts": 0}

    @sa.event.listens_for(engine, "connect")
    def on_connect(_connection: Any, _record: Any) -> None:
        stats["opened"] += 1

    @sa.event.listens_for(engine, "checkout")
    def on_checkout(_connection: Any, _record: Any, _proxy: Any) -> None:
        stats["checkouts"] += 1

    rows: list[dict[str, Any]] = []
    try:
        for level in CONCURRENCY_LEVELS:
            before = dict(stats)

            def operation(index: int, e: Any = engine) -> None:
                with e.connect() as connection:
                    connection.execute(sa.text("SELECT 1")).scalar_one()

            latencies, elapsed, errors = _run_wave(operation, requests, level)
            summary = summarize(latencies, elapsed, "query")
            fixture = f"adr_test on loopback:5433, SELECT 1 only, {requests} queries, concurrency {level}"
            rows.append(result("pool", f"p50_ms_c{level}", summary["p50_ms"], "ms", False, fixture))
            rows.append(result("pool", f"p95_ms_c{level}", summary["p95_ms"], "ms", False, fixture))
            rows.append(result("pool", f"throughput_qps_c{level}", summary["throughput"], "qps", True, fixture))
            rows.append(result("pool", f"errors_c{level}", errors, "count", False, fixture))
            rows.append(result("pool", f"connections_opened_c{level}", stats["opened"] - before["opened"], "count", False, fixture))
    finally:
        engine.dispose()
    return rows


class _MemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _FileTime(ctypes.Structure):
    _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]


def _filetime_value(value: _FileTime) -> int:
    return int(value.high) << 32 | int(value.low)


def _system_cpu_percent(sample: Callable[[], tuple[int, int]]) -> Callable[[], float]:
    """Return a CPU sampler: (idle, total) ticks captured by ``sample``."""
    previous = sample()

    def measure() -> float:
        nonlocal previous
        current = sample()
        idle = current[0] - previous[0]
        total = current[1] - previous[1]
        previous = current
        return round(100.0 * (1.0 - idle / total), 1) if total > 0 else 0.0

    return measure


def _system_cpu_sample(sample: Callable[[], tuple[int, int]]) -> Callable[[], float]:
    """Turn two (idle, total) tick samples into a CPU-percent sampler."""
    previous = sample()

    def measure() -> float:
        nonlocal previous
        current = sample()
        idle = current[0] - previous[0]
        total = current[1] - previous[1]
        previous = current
        return round(100.0 * (1.0 - idle / total), 1) if total > 0 else 0.0

    return measure


def _windows_cpu_sample() -> tuple[int, int] | None:
    if sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        idle, kernel, user, _ = _FileTime(), _FileTime(), _FileTime(), _FileTime()
        kernel32.GetSystemTimes(None, ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        idle_ticks = _filetime_value(idle)
        total_ticks = _filetime_value(kernel) + _filetime_value(user)
        return idle_ticks, total_ticks
    except Exception:
        return None


@contextmanager
def resource_probe(pids: Sequence[int]) -> Iterator[Callable[[], dict[str, float | None]]]:
    """Sample system CPU and peak working set of this process plus children."""
    cpu = _system_cpu_sample(_windows_cpu_sample) if sys.platform == "win32" else None
    psapi = ctypes.windll.psapi if sys.platform == "win32" else None  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32 if sys.platform == "win32" else None  # type: ignore[attr-defined]

    def memory_bytes() -> float | None:
        if psapi is None or kernel32 is None:
            return None
        peak = 0
        for pid in [os.getpid(), *pids]:
            try:
                handle = kernel32.OpenProcess(0x1010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
                if not handle:
                    continue
                counters = _MemoryCounters()
                counters.cb = ctypes.sizeof(_MemoryCounters)
                try:
                    if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                        peak = max(peak, int(counters.PeakWorkingSetSize))
                finally:
                    kernel32.CloseHandle(handle)
            except Exception:
                continue
        return float(peak) if peak else None

    def measure() -> dict[str, float | None]:
        return {"cpu_percent": cpu() if cpu is not None else None, "memory_bytes": memory_bytes()}

    yield measure


def _resource_rows(probes: Sequence[dict[str, float | None]]) -> list[dict[str, Any]]:
    fixture = "Windows system CPU plus peak working set of the benchmark process and its API child"
    cpu = [probe["cpu_percent"] for probe in probes if probe["cpu_percent"] is not None]
    memory = [probe["memory_bytes"] for probe in probes if probe["memory_bytes"] is not None]
    rows = [
        result("resources", "cpu_peak_percent", round(max(cpu), 1) if cpu else None, "%", False, fixture),
        result("resources", "memory_peak_bytes", round(max(memory)) if memory else None, "bytes", False, fixture),
    ]
    if not cpu:
        rows[-2]["reason"] = "CPU counters unavailable on this platform"
    if not memory:
        rows[-1]["reason"] = "process memory counters unavailable on this platform"
    return rows


def _db_state_rows(url: str) -> int:
    engine = sa.create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            return int(
                connection.execute(
                    sa.text("SELECT count(*) FROM information_schema.tables WHERE table_name = 'research_sessions'")
                ).scalar_one()
            )
    finally:
        engine.dispose()


def _db_interrupt_rows(url: str) -> list[dict[str, Any]]:
    """Terminate only this script's adr-fv14-tagged backend, then verify recovery."""
    victim = sa.create_engine(url, pool_pre_ping=True, connect_args={"application_name": APP_NAME, "connect_timeout": 5})
    controller = sa.create_engine(
        url, pool_pre_ping=True, connect_args={"application_name": f"{APP_NAME}-ctl", "connect_timeout": 5}
    )
    fixture = "pg_terminate_backend filtered by application_name='adr-fv14', datname='adr_test', own pid only"
    try:
        with victim.connect() as connection:
            pid = int(connection.execute(sa.text("SELECT pg_backend_pid()")).scalar_one())
            started = time.perf_counter()
            with controller.begin() as control:
                terminated = int(
                    control.execute(
                        sa.text(TERMINATE_SQL), {"pid": pid, "app": APP_NAME, "db": BENCH_DB_NAME}
                    ).scalar_one()
                    or 0
                )
            time.sleep(0.2)
            try:
                connection.execute(sa.text("SELECT 1")).scalar_one()
                broken = False
            except sa.exc.DBAPIError:
                broken = True
        with victim.connect() as fresh:
            fresh.execute(sa.text("SELECT 1")).scalar_one()
        healthy = True
        recovery_ms = round((time.perf_counter() - started) * 1000.0, 1)
    finally:
        victim.dispose()
        controller.dispose()
    return [
        result("reliability", "own_backends_terminated", terminated, "count", False, fixture),
        result("reliability", "terminated_backend_broken", int(broken), "boolean", True, fixture),
        result("reliability", "fresh_connection_recovered", int(healthy), "boolean", True, fixture),
        result("reliability", "db_interrupt_recovery_ms", recovery_ms, "ms", False, fixture),
    ]


def git_sha() -> str:
    """Short-lived, read-only git query."""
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
        "reason": None if value is not None else reason,
    }


def _rest_rows(url: str | None, reason: str | None, requests: int) -> list[dict[str, Any]]:
    """API/job/pool/resource/reliability rows; all skipped if no DB URL."""
    rows: list[dict[str, Any]] = []
    if url is None:
        assert reason is not None
        for capability in ("api", "jobs", "pool", "resources", "reliability"):
            rows.append(result(capability, "unavailable", None, "n/a", False, "offline local benchmark", reason))
        return rows
    api_process: subprocess.Popen[bytes] | None = None
    proc_ids: list[int] = []
    probes: list[dict[str, float | None]] = []
    try:
        with resource_probe(proc_ids) as sample:
            probes.append(sample())
            child_env = _child_env(url)
            api_process, base_url = _start_api(child_env, _free_port())
            proc_ids.append(int(api_process.pid))
            headers = {"Authorization": f"Bearer {LOCAL_TOKEN}"}
            rows.extend(_api_rows(base_url, headers, requests))
            probes.append(sample())
            rows.extend(_job_rows(requests))
            probes.append(sample())
            rows.extend(_pool_rows(url, requests))
            probes.append(sample())
            state_before = _db_state_rows(url)
            rows.extend(_db_interrupt_rows(url))
            probes.append(sample())
            old_pid = int(api_process.pid)
            _stop_api(api_process, graceful=True)
            api_process = None
            old_stopped = int(not _pid_alive(old_pid))
            proc_ids.clear()
            restarted, base_after = _start_api(child_env, _free_port())
            proc_ids.append(int(restarted.pid))
            try:
                with httpx.Client(base_url=base_after, timeout=5.0) as client:
                    healthy = int(client.get("/health").status_code == 200)
                state_after = _db_state_rows(url)
                live = sum(1 for pid in proc_ids if _pid_alive(pid))
                fixture = "one API child stopped gracefully, one restarted; only benchmark-owned PIDs"
                rows.append(result("reliability", "api_restart_healthy", healthy, "boolean", True, fixture))
                rows.append(result("reliability", "old_api_process_stopped", old_stopped, "boolean", True, fixture))
                rows.append(result("reliability", "state_preserved", int(state_after == state_before), "boolean", True, fixture))
                rows.append(result("reliability", "api_processes_after_restart", live, "count", False, fixture))
            finally:
                _stop_api(restarted, graceful=True)
                api_process = restarted
            probes.append(sample())
            rows.extend(_resource_rows(probes))
    finally:
        if api_process is not None:
            _stop_api(api_process, graceful=True)
    return rows


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            kernel32.CloseHandle(handle)
            return True
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="machine-readable JSON output path")
    parser.add_argument("--requests-per-level", type=int, default=100, help="requests per measured wave")
    parser.add_argument("--with-lock", action="store_true", help="hold the shared pytest lock for the whole run")
    parser.add_argument("--no-soak", action="store_true", help="keep the optional soak skipped (default)")
    args = parser.parse_args(argv)
    if args.requests_per_level < max(CONCURRENCY_LEVELS):
        print(f"--requests-per-level must be at least {max(CONCURRENCY_LEVELS)}", file=sys.stderr)
        return 2
    with offline_env(), pytest_lock(args.with_lock):
        url, reason = _bench_url()
        results = _rest_rows(url, reason, args.requests_per_level)
        results.append(
            result(
                "soak",
                "optional_30m_soak",
                None,
                "n/a",
                False,
                "optional long soak",
                "skipped by FV-14 scope; benchmark kept under 20 minutes",
            )
        )
        payload = {
            "suite": "local_reliability",
            "generated_at": datetime.now(UTC).isoformat(),
            "git_sha": git_sha(),
            "env": {"os": platform.platform(), "python": platform.python_version()},
            "results": results,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for row in results:
        if row["capability"] in {"api", "jobs", "pool", "resources", "reliability"}:
            print(f"{row['capability']} {row['metric']}={row['value']} ({row['status']})")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
