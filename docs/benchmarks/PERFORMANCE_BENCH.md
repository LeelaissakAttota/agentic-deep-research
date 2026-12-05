# Offline performance benchmarks: pool, cache, dedup

Status: **measured** on 2026-12-05 on one local Windows laptop. These are
small, repeatable, offline measurements of code that already exists in `src/`;
they are **not** production capacity numbers. Machine-readable output:
`docs/benchmarks/results/performance.json` (suite `performance`).

## What is measured and how

* **Connection pool** — the real engine factory
  `deep_research.persistence.factory.build_session_repository` /
  `SQLAlchemyResearchRepository._build_engine()` is used unchanged
  (`pool_size=5`, `max_overflow=10`, `pool_timeout=30 s`, `pool_recycle=1800 s`,
  `pool_pre_ping=True`, `connect_timeout=10 s`). The benchmark reads
  `ADR_TEST_DATABASE_URL`, rewrites **only** the database name to `adr_test_v2`
  in this process, enforces loopback and port `5433`, and refuses any other port.
  No URL is printed. Each level runs 300 read-only `SELECT 1` queries at
  concurrency 1, 10 and 25 behind a one-shot start gate. Latency is measured
  from just before `engine.connect()` to just after the connection context
  exits, so it includes pool checkout, query and checkin. p50/p95 use linear
  interpolation; throughput is attempts/elapsed. SQLAlchemy `connect` and
  `checkout` events count physical opens and pool checkouts; `reused =
  checkouts - opens`. A separate contention experiment uses the same factory
  with `pool_size=2`, `max_overflow=0`, `pool_timeout=0.25 s`, 10 concurrent
  queries and a synthetic 50 ms hold to expose checkout exhaustion. No DDL,
  DML, migration or schema change is performed.
* **Caching** — the real `ResearchApplication.get()` path with a hand-written
  in-process stub repository (0.2 ms synthetic `session_saved_at` delay, 1.0 ms
  synthetic `load_session` delay; no network, no paid calls, no Redis). Cold
  latency uses a fresh application per sample; warm latency uses one warmed
  application. Hit ratio comes from the existing
  `adr_cache_events_total{outcome=hit|miss}` counter on a deterministic
  workload of 12 sessions and 300 lookups (12 cold, 288 repeated). For TTL,
  the existing `_cache_ttl_seconds` is overridden to 0.05 s, the authoritative
  token is left unchanged, and the script sleeps 0.07 s and confirms that a
  repository load happens: stale entries expire, not just token invalidation.
* **Deduplication** — `deep_research.verification.source_dedup.build_source_dedup`
  is run on `tests/fixtures/perf_bench/dedup_sources.json`: 40 hand-written
  sources in 23 labelled groups (tracking params, http/https, trailing slash,
  scheme/www/case, same content at different URLs, reworded near-duplicates,
  URL-less identical text, and true non-duplicates). Scoring is pairwise over
  the labels: TP/FP/FN pairs give precision, recall and F1; `ms_per_source` is
  the mean of 50 detector runs divided by 40 sources.

## Exact command

```bash
git fetch origin
uv sync --frozen --extra test
uv run python scripts/bench_performance.py
```

Optional flags: `--requests-per-level N` (default 300, minimum 25) and
`--output PATH` (default `docs/benchmarks/results/performance.json`). The
script writes JSON and prints a short human-readable summary; it never prints
the database URL or any `.env` value. If `ADR_TEST_DATABASE_URL` is absent, the
pool rows are emitted as `status: "skipped"` with a reason and the cache/dedup
rows are still measured.

Unit tests (no full suite):

```bash
uv run pytest -q tests/unit/test_bench_performance.py tests/unit/test_finalize_fixes.py
```

## Measured results

Run metadata in `performance.json`: `git_sha` `8196da7b0d36e834cd377c65cff8d37a40b08d3f`,
`generated_at` recorded by the script, OS `Windows-11-10.0.26300-SP0`, Python
3.12.10. **No rows were skipped** in this run.

### Connection pool (db `adr_test_v2` on local SQL database, loopback:5433)

| Concurrency | p50 (ms) | p95 (ms) | Throughput (qps) | Timeouts | Errors | Connections opened | Checkouts reused |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2.322 | 5.344 | 331.9 | 0 | 0 | 1 | 299 |
| 10 | 7.838 | 14.224 | 986.3 | 0 | 0 | 9 | 291 |
| 25 | 13.444 | 57.769 | 869.7 | 0 | 0 | 10 | 290 |

Contention experiment (2 connections, 0 overflow, 0.25 s checkout timeout,
10 concurrent queries, 50 ms hold): **8 timeouts**, 0 errors. The main
workload's default pool (15 possible connections) produced **0 timeouts**.

Opened/reused are per 300-query wave; overflow connections are closed when
returned to a full pool, so `opened` includes that churn and is not a
steady-state pool-size measurement.

### Cache (in-process `_states` + stub backend)

| Metric | Value |
| --- | --- |
| Cold p50 | 1.593 ms |
| Warm p50 | 0.696 ms |
| Repeated-query hit ratio | 0.96 (288 hits, 12 misses) |
| Stale entry expires per TTL | yes (`ttl_expiry_reload = 1`) |

Warm lookups are ~2.3x faster than cold in this stubbed control-flow run; the
delay constants are synthetic, so do not read this as a real database speedup.

### Duplicate source detection (40 labelled sources)

| Metric | Value |
| --- | --- |
| Precision | 1.0 |
| Recall | 0.6667 |
| F1 | 0.8000 |
| ms per source | 0.0034 |

Pairwise confusion: TP 12, FP 0, FN 6 out of 18 expected duplicate pairs.
Every false negative is a group the existing URL-first fingerprint cannot see
(same text at different URLs, or reworded near-duplicates); URL-normalization
groups and URL-less content-hash groups were all found, hence no false
positives.

## Caveats

* One local Windows 11 laptop, one local SQL database on loopback `5433`, small
  fixtures (300 queries per level, 40 sources, 12 cached sessions). A single
  run is a sample, not a trend and not a capacity estimate.
* p95 is sensitive to laptop load, GC and OS scheduling; do not compare these
  numbers across machines or times of day. Throughput counts all attempts.
* The pool work is read-only and uses no writes, migrations or schema changes;
  the contention scenario's 50 ms hold is synthetic and only exists to make
  exhaustion observable.
* The cache backend is an in-process stub with fixed delays. It measures the
  real `get()` control flow and TTL/token decisions, not Redis or real session
  I/O. No network or paid call was made.
* Dedup has no similarity/near-duplicate logic and prefers URL over content
  whenever a URL is present; the measured recall reflects that existing
  behaviour rather than a fixture error.
* No dependency, lockfile or `src/` change was made for this benchmark.
