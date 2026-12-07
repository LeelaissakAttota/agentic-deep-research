# FV-14 local performance and reliability baseline

Status: **measured** on **2026-12-07** (UTC) on one local Windows laptop against
loopback PostgreSQL `adr_test` on port 5433. This is a self-hosted local
baseline, not a capacity estimate and not a SaaS/cloud claim. Machine-readable
output: `docs/benchmarks/results/local_reliability.json` (suite
`local_reliability`, 53 measured rows, 1 intentionally skipped row).

## Hardware and run metadata

| Field | Value |
| --- | --- |
| OS | Windows-11-10.0.26300-SP0 |
| Python | 3.12.10 |
| Logical CPUs | 4 |
| Total physical memory | 12,564,533,248 bytes (~11.7 GiB) |
| Database | `adr_test`, 127.0.0.1:5433 |
| Git SHA | `d5906fbffc392fff8b73da43d83514e3a0179ffd` |
| Generated at | 2026-12-07T00:48:21.538490+00:00 |
| Benchmark wall time | 16.9 s (limit: 20 min) |
| Optional 30-minute soak | **skipped** by scope |

## Exact command

```bash
env -u PYTHONPATH -u VIRTUAL_ENV uv run python scripts/bench_local_reliability.py --with-lock
```

The script holds the shared pytest lock (`~/.adr-locks/pytest`, owner `FV-14`)
for the whole run and removes only the lock directory it created. It loads no
`.env` in-process, sends no provider credential, opens no remote socket, makes
no paid/live call, and performs no DDL, migration or schema change. Every child
process is started by the benchmark and stopped by its own PID; no other
process, container or PostgreSQL service is touched. Port 5434 is refused.

## What is measured and how

* **API** — a uvicorn child serves `deep_research.api.main:app` on an ephemeral
  loopback port with a sanitized offline/deterministic environment. 100 GETs
  per endpoint at concurrency 5 go through the real ASGI stack via `httpx`.
  `/health` and `/version` are liveness/build routes; `/ready` performs a real
  database ping; `/research/{session_id}` exercises bearer auth plus the
  database fallback on a well-formed missing-session lookup.
* **Jobs** — the real `deep_research.scale.queue.InProcessQueue` with a
  deterministic local handler (5 ms sleep, no network/provider/DB access),
  100 jobs at concurrency 1, 5 and 10, measuring submit-to-terminal latency
  and throughput. This is the queue the self-hosted app uses by default when
  no Redis URL is configured.
* **Pool** — 100 read-only `SELECT 1` queries per level at concurrency 1, 5
  and 10 behind a one-shot start gate, measured from just before checkout to
  just after check-in. p50/p95 use linear interpolation; throughput counts
  attempts. Physical opens are counted with SQLAlchemy `connect` events.
* **CPU and memory** — system CPU is sampled with `GetSystemTimes`; peak
  working set is sampled for the benchmark process and its API child with
  `GetProcessMemoryInfo`. Both are sampled across the whole workload.
* **DB interruption** — a benchmark-owned connection tagged
  `application_name='adr-fv14'` is terminated with `pg_terminate_backend`,
  filtered by that exact application name, `datname='adr_test'`, the captured
  PID and `pid <> pg_backend_pid()`. Only that one backend is terminated; a
  fresh connection is then required to succeed.
* **Restart and graceful shutdown** — the first API child is stopped
  gracefully (CTRL_BREAK_EVENT on Windows, SIGINT elsewhere), confirmed dead,
  then a single replacement is started and health-checked. `research_sessions`
  table presence is compared before and after (read-only) as a state check.

## Measured results

### API (100 requests per endpoint, concurrency 5)

| Endpoint | p50 (ms) | p95 (ms) | Requests/s | Errors |
| --- | --- | --- | --- | --- |
| `/health` | 10.153 | 19.514 | 425.6 | 0 |
| `/version` | 6.878 | 16.301 | 600.4 | 0 |
| `/ready` (DB ping) | 47.130 | 127.294 | 72.0 | 0 |
| `/research/{session_id}` (bearer, DB fallback) | 106.487 | 391.042 | 34.8 | 0 |

### Jobs (100 jobs per level)

| Concurrency | p50 (ms) | p95 (ms) | Jobs/s | Errors |
| --- | --- | --- | --- | --- |
| 1 | 6.395 | 8.585 | 148.3 | 0 |
| 5 | 6.377 | 8.715 | 711.6 | 0 |
| 10 | 6.466 | 11.766 | 1,321.9 | 0 |

### Connection pool (`SELECT 1`, 100 queries per level)

| Concurrency | p50 (ms) | p95 (ms) | Throughput (qps) | Errors | Connections opened |
| --- | --- | --- | --- | --- | --- |
| 1 | 3.881 | 9.379 | 185.3 | 0 | 1 |
| 5 | 12.653 | 37.492 | 277.9 | 0 | 4 |
| 10 | 34.878 | 82.264 | 224.0 | 0 | 5 |

### CPU and memory

| Metric | Value |
| --- | --- |
| Peak system CPU during workload | 12.0 % |
| Peak working set (benchmark + API child) | 74,719,232 bytes (~71.3 MiB) |

### Reliability

| Metric | Value |
| --- | --- |
| Own backends terminated | 1 |
| Terminated backend actually broken | 1 (yes) |
| Fresh connection recovered | 1 (yes) |
| DB-interrupt recovery | 304.3 ms |
| API healthy after graceful stop and restart | 1 (yes) |
| Old API process stopped | 1 (yes) |
| DB state preserved across restart | 1 (yes) |
| API processes alive after restart | 1 (exactly one) |
| Optional 30-minute soak | skipped by scope |

## Recommended targets — **for owner approval**

These are proposals derived from this single local sample with headroom. They
are **not** CI gates and are not enforced until the owner approves them.

| Area | Proposed target |
| --- | --- |
| `/health` p95 | ≤ 50 ms |
| `/version` p95 | ≤ 50 ms |
| `/ready` p95 | ≤ 250 ms |
| Authenticated research lookup p95 | ≤ 750 ms |
| API error count | 0 per endpoint wave |
| Jobs p95 at concurrency 10 | ≤ 25 ms |
| Job throughput at concurrency 10 | ≥ 500 jobs/s |
| Pool p95 at concurrency 10 | ≤ 150 ms |
| `SELECT 1` throughput at concurrency 10 | ≥ 150 qps |
| Peak system CPU | ≤ 50 % |
| Peak working set | ≤ 256 MiB |
| DB-interrupt recovery | ≤ 2 s, with a fresh connection healthy |
| Restart | old PID gone, exactly one API child, DB state preserved |
| Full local suite | 0 failed / 0 errors |

## Defects found

* The pre-existing FV-14 work-in-progress test file was copied from the
  performance-benchmark tests and did not match this script: it called a
  non-existent `hit_ratio`, passed an unsupported `--concurrency-levels` flag,
  used `tmp_path` without the fixture, and asserted stale capabilities.
  Observed evidence before the fix: `5 failed, 2 passed`. It was rewritten to
  test the actual FV-14 script; no `src/` change was needed.
* No application defect was confirmed by this benchmark: all API, job, pool
  and reliability waves completed with 0 errors and the expected recovery.

## Caveats

* One laptop, one PostgreSQL instance, one run. p95 is sensitive to OS
  scheduling and GC; these numbers are a sample, not a trend or a capacity
  claim. Do not compare them across machines.
* The job handler is deliberately synthetic (5 ms local sleep) and measures
  the real queue control flow, not a real research pipeline. The research
  lookup is a 404 path chosen to avoid creating database rows; it exercises
  auth and the DB fallback, not a full research run.
* `adr_test_v2` exists on this machine but was created by earlier benchmark
  work (`32667a5`, 2026-12-05) and is **not** used or modified by FV-14. It was
  left untouched and was not dropped.
* No dependency, lockfile, migration, schema, container, service or `src/`
  change was made for this benchmark.
