#!/usr/bin/env python
"""Measured, offline benchmarks for three features that already exist in src/.

* Connection pool: the real PostgreSQL engine factory, read-only ``SELECT 1``.
* Caching: ``ResearchApplication.get`` with an in-process stub backend, no network.
* Deduplication: ``build_source_dedup`` against hand-written labelled fixtures.

The machine-readable output is ``docs/benchmarks/results/performance.json`` by
default; the dashboard reads that file. No schema, data, dependency or network
change is made. The benchmark URL is derived in-process and passed explicitly to
callers; ``ADR_TEST_DATABASE_URL`` is never mutated, and no URL (or part of one)
is ever printed.

Usage:
    uv run python scripts/bench_performance.py
    uv run python scripts/bench_performance.py --requests-per-level 100 --output /tmp/perf.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "perf_bench" / "dedup_sources.json"
DEFAULT_OUTPUT = ROOT / "docs" / "benchmarks" / "results" / "performance.json"
BENCH_DB_NAME = "adr_test_v2"
BENCH_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
BENCH_PORT = 5433
FORBIDDEN_PORT = 5434
CONCURRENCY_LEVELS = (1, 10, 25)
CACHE_TOKEN_DELAY_MS = 0.2
CACHE_LOAD_DELAY_MS = 1.0
CACHE_LOOKUPS = 300
CACHE_SESSIONS = 12
DEDUP_REPEATS = 50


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


def precision_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    """Pairwise P/R/F1 with zero denominators reported as zero (rounded to 4 dp)."""
    precision = round(tp / (tp + fp), 4) if tp + fp else 0.0
    recall = round(tp / (tp + fn), 4) if tp + fn else 0.0
    f1 = round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0
    return precision, recall, f1


def hit_ratio(hits: int, total: int) -> float:
    """Share of lookups served by the cache (rounded to 4 dp)."""
    if total <= 0:
        raise ValueError("hit ratio needs at least one lookup")
    return round(hits / total, 4)


def result(
    capability: str,
    metric: str,
    value: float | None,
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
    """Derive the process-only benchmark URL; refuse anything but loopback :5433.

    Returns ``(url, reason)``. The derived URL is passed explicitly to callers;
    ``os.environ`` is deliberately left untouched so a benchmark run cannot leak
    its isolated database name into later tests in the same process.
    """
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


def run_wave(engine: Any, requests: int, concurrency: int, stats: dict[str, int], hold_ms: float = 0.0) -> dict[str, float | int]:
    """Run read-only SELECT 1 queries concurrently and summarize checkout+query latency."""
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
                if hold_ms:
                    time.sleep(hold_ms / 1000.0)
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


class StubSessionRepository:
    """In-process backend with fixed synthetic delays: no network, no writes."""

    def __init__(self, token_delay_ms: float = CACHE_TOKEN_DELAY_MS, load_delay_ms: float = CACHE_LOAD_DELAY_MS) -> None:
        self.snapshots: dict[UUID, Any] = {}
        self.loads = 0
        self.token_delay_ms = token_delay_ms
        self.load_delay_ms = load_delay_ms

    def save(self, snapshot: Any) -> None:
        self.snapshots[snapshot.state.id] = snapshot

    def session_saved_at(self, session_id: UUID) -> str | None:
        time.sleep(self.token_delay_ms / 1000.0)
        snapshot = self.snapshots.get(session_id)
        return snapshot.saved_at.isoformat() if snapshot is not None else None

    def load_session(self, session_id: UUID) -> Any:
        self.loads += 1
        time.sleep(self.load_delay_ms / 1000.0)
        snapshot = self.snapshots.get(session_id)
        if snapshot is None:
            from deep_research.persistence.contracts import PersistenceNotFoundError

            raise PersistenceNotFoundError("session not found", error_code="session_not_found")
        return snapshot


def make_stub_snapshot(session_id: UUID) -> Any:
    """Minimal real ResearchSessionSnapshot for the existing cache path."""
    from deep_research.domain.research.research_state import ResearchState
    from deep_research.domain.research_request import ResearchRequest
    from deep_research.persistence.contracts import ResearchSessionSnapshot

    request = ResearchRequest(id=uuid4(), objective="offline cache benchmark")
    state = ResearchState(id=session_id, request_id=request.id)
    return ResearchSessionSnapshot(request=request, state=state)


def make_stub_app(repo: StubSessionRepository) -> tuple[Any, Any]:
    """Wire the real ResearchApplication to the stub backend and a local registry."""
    from deep_research.api.research_service import ResearchApplication
    from deep_research.core.config import Settings
    from deep_research.observability.metrics import MetricsRegistry

    app = ResearchApplication(Settings(_env_file=None), session_repository=repo)  # type: ignore[arg-type]
    registry = MetricsRegistry(enabled=True)
    app.metrics = registry
    return app, registry


def _metric_count(registry: Any, outcome: str) -> int:
    text = registry.render()
    match = re.search(rf'^adr_cache_events_total\{{outcome="{outcome}"\}} ([0-9.]+)$', text, re.M)
    return int(float(match.group(1))) if match else 0


def _timed(call: Callable[[], Any]) -> float:
    started = time.perf_counter()
    call()
    return (time.perf_counter() - started) * 1000.0


def benchmark_pool(requests: int) -> tuple[list[dict[str, Any]], list[str]]:
    """Pool metrics for concurrency 1/10/25, skipped cleanly when DB is absent."""
    from deep_research.persistence.factory import build_session_repository

    fixture = f"{BENCH_DB_NAME} on loopback:{BENCH_PORT}, SELECT 1 only, {requests} queries per level"
    url, reason = _bench_url()
    if reason is not None or url is None:
        keys = ("p50_ms", "p95_ms", "throughput_qps", "timeouts")
        return [result("pool", key, None, _pool_unit(key), _pool_higher(key), fixture, reason) for key in keys], [
            f"pool: skipped: {reason}"
        ]
    try:
        repository = build_session_repository(url)
        engine = getattr(repository, "engine")
    except Exception as exc:
        keys = ("p50_ms", "p95_ms", "throughput_qps", "timeouts")
        skip_reason = f"PostgreSQL engine unavailable ({type(exc).__name__})"
        return [result("pool", key, None, _pool_unit(key), _pool_higher(key), fixture, skip_reason) for key in keys], [
            f"pool: skipped: {skip_reason}"
        ]

    outcomes: dict[int, dict[str, float | int]] = {}
    lines: list[str] = []
    stats = {"opened": 0, "checkouts": 0, "timeouts": 0, "errors": 0}
    _instrument(engine, stats)
    try:
        for concurrency in CONCURRENCY_LEVELS:
            wave = run_wave(engine, requests, concurrency, stats)
            outcomes[concurrency] = wave
            lines.append(
                f"pool c={concurrency} p50_ms={wave['p50_ms']} p95_ms={wave['p95_ms']} "
                f"qps={wave['throughput_qps']} timeouts={wave['timeouts']} errors={wave['errors']} "
                f"opened={wave['opened']} reused={wave['reused']}"
            )
    finally:
        engine.dispose()

    results: list[dict[str, Any]] = []
    for metric in ("p50_ms", "p95_ms", "throughput_qps", "timeouts", "opened", "reused"):
        unit, higher = _pool_unit(metric), _pool_higher(metric)
        for concurrency in CONCURRENCY_LEVELS:
            value = float(outcomes[concurrency][metric])
            results.append(
                result(
                    "pool",
                    f"{metric}_c{concurrency}",
                    value,
                    unit,
                    higher,
                    f"{fixture}; concurrency={concurrency}",
                )
            )

    try:
        from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository

        contender = SQLAlchemyResearchRepository(url, pool_size=2, max_overflow=0, pool_timeout=0.25)
        contender_engine = getattr(contender, "engine")
        contention_stats = {"opened": 0, "checkouts": 0, "timeouts": 0, "errors": 0}
        _instrument(contender_engine, contention_stats)
        try:
            contention = run_wave(contender_engine, requests=20, concurrency=10, stats=contention_stats, hold_ms=50.0)
        finally:
            contender_engine.dispose()
        lines.append(
            f"pool contention(2 connections, 0 overflow, 0.25s timeout, c=10, 50ms hold) "
            f"timeouts={contention['timeouts']} errors={contention['errors']}"
        )
        results.append(
            result(
                "pool",
                "contention_timeouts",
                float(contention["timeouts"]),
                "count",
                False,
                "2 connections, no overflow, 0.25 s checkout timeout, 10 concurrent SELECT 1 with 50 ms hold",
            )
        )
    except Exception as exc:
        results.append(
            result(
                "pool",
                "contention_timeouts",
                None,
                "count",
                False,
                "2 connections, no overflow, 0.25 s checkout timeout, 10 concurrent SELECT 1 with 50 ms hold",
                f"contention experiment unavailable ({type(exc).__name__})",
            )
        )
    return results, lines


def _pool_unit(metric: str) -> str:
    if metric.endswith("_ms"):
        return "ms"
    if metric == "throughput_qps":
        return "queries_per_second"
    return "count"


def _pool_higher(metric: str) -> bool:
    return metric not in {"p50_ms", "p95_ms", "timeouts", "opened"}


def benchmark_cache() -> tuple[list[dict[str, Any]], list[str]]:
    """Cold/warm latency, repeated-query hit ratio and TTL expiry on the real cache path."""
    repo = StubSessionRepository()
    session_ids = [uuid4() for _ in range(CACHE_SESSIONS + 1)]
    for session_id in session_ids:
        repo.save(make_stub_snapshot(session_id))

    cold_app, _ = make_stub_app(repo)
    sid = session_ids[0]
    cold_app.get(sid)
    warm_app, registry = make_stub_app(repo)
    warm_app.get(sid)

    cold_samples = []
    for _ in range(30):
        fresh_app, _ = make_stub_app(repo)
        cold_samples.append(_timed(lambda app=fresh_app: app.get(sid)))
    warm_samples = [_timed(lambda: warm_app.get(sid)) for _ in range(CACHE_LOOKUPS)]

    lookup_app, lookup_registry = make_stub_app(repo)
    for index in range(CACHE_LOOKUPS):
        lookup_app.get(session_ids[1:][index % CACHE_SESSIONS])
    hits = _metric_count(lookup_registry, "hit")
    misses = _metric_count(lookup_registry, "miss")
    ratio = hit_ratio(hits, hits + misses)

    ttl_app, _ = make_stub_app(repo)
    ttl_app._cache_ttl_seconds = 0.05
    assert ttl_app.get(sid) is not None
    before = repo.loads
    time.sleep(0.07)
    ttl_app.get(sid)
    expired = 1.0 if repo.loads > before else 0.0

    cold_p50 = round(percentile(sorted(cold_samples), 0.5), 3)
    warm_p50 = round(percentile(sorted(warm_samples), 0.5), 3)
    fixture = (
        f"in-process _states cache + stub backend ({CACHE_TOKEN_DELAY_MS} ms token / "
        f"{CACHE_LOAD_DELAY_MS} ms load), {CACHE_SESSIONS} sessions, {CACHE_LOOKUPS} lookups"
    )
    results = [
        result("cache", "cold_p50_ms", cold_p50, "ms", False, fixture),
        result("cache", "warm_p50_ms", warm_p50, "ms", False, fixture),
        result("cache", "hit_ratio", ratio, "ratio", True, fixture),
        result(
            "cache", "ttl_expiry_reload", expired, "boolean", True, "0.05 s TTL override, same authoritative token, one sleep past expiry"
        ),
    ]
    lines = [
        f"cache cold_p50_ms={cold_p50} warm_p50_ms={warm_p50} hit_ratio={ratio} "
        f"hits={hits} misses={misses} ttl_expiry_reload={int(expired)}"
    ]
    return results, lines


def load_fixture() -> dict[str, Any]:
    """Load the hand-written dedup labels."""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def dedup_confusion(fixture: dict[str, Any]) -> tuple[int, int, int]:
    """Pairwise confusion counts for the real detector against the fixture labels."""
    from itertools import combinations

    from deep_research.verification.source_dedup import build_source_dedup

    rows: list[dict[str, Any]] = fixture["sources"]
    groups: dict[str, Any] = fixture["groups"]
    expected: set[frozenset[str]] = set()
    for group in groups.values():
        expected.update(frozenset(pair) for pair in combinations(group["members"], 2))

    report = {"citations": [{key: row[key] for key in ("number", "source_id", "url", "title", "excerpt") if key in row} for row in rows]}
    detected = build_source_dedup(report)
    predicted: set[frozenset[str]] = set()
    for group in detected["groups"]:
        predicted.update(frozenset(pair) for pair in combinations(group["source_ids"], 2))
    return len(expected & predicted), len(predicted - expected), len(expected - predicted)


def benchmark_dedup() -> tuple[list[dict[str, Any]], list[str]]:
    """Precision/recall/F1 and ms per source for the existing detector."""
    fixture = load_fixture()
    tp, fp, fn = dedup_confusion(fixture)
    precision, recall, f1 = precision_recall_f1(tp, fp, fn)

    from deep_research.verification.source_dedup import build_source_dedup

    report = {
        "citations": [
            {key: row[key] for key in ("number", "source_id", "url", "title", "excerpt") if key in row} for row in fixture["sources"]
        ]
    }
    started = time.perf_counter()
    for _ in range(DEDUP_REPEATS):
        build_source_dedup(report)
    ms_per_source = round((time.perf_counter() - started) * 1000.0 / (DEDUP_REPEATS * len(fixture["sources"])), 4)

    fixture_label = f"{len(fixture['sources'])} labelled sources, {len(fixture['groups'])} groups"
    results = [
        result("dedup", "precision", precision, "ratio", True, fixture_label),
        result("dedup", "recall", recall, "ratio", True, fixture_label),
        result("dedup", "f1", f1, "ratio", True, fixture_label),
        result("dedup", "ms_per_source", ms_per_source, "ms", False, fixture_label),
    ]
    lines = [f"dedup precision={precision} recall={recall} f1={f1} tp={tp} fp={fp} fn={fn} ms_per_source={ms_per_source}"]
    return results, lines


def git_sha() -> str:
    """Short-lived git query; no repository mutation."""
    try:
        completed = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
        return completed.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def main(argv: Sequence[str] | None = None) -> int:
    _offline_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="machine-readable JSON output path")
    parser.add_argument("--requests-per-level", type=int, default=300, help="SELECT 1 queries per concurrency level")
    args = parser.parse_args(argv)
    if args.requests_per_level < CONCURRENCY_LEVELS[-1]:
        print("--requests-per-level must be at least 25", file=sys.stderr)
        return 2

    pool_results, pool_lines = benchmark_pool(args.requests_per_level)
    cache_results, cache_lines = benchmark_cache()
    dedup_results, dedup_lines = benchmark_dedup()
    results = [*pool_results, *cache_results, *dedup_results]
    payload = {
        "suite": "performance",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_sha": git_sha(),
        "env": {"os": platform.platform(), "python": platform.python_version()},
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for line in [*pool_lines, *cache_lines, *dedup_lines]:
        print(line)
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
