# Load smoke test (local API)

Status: a **smoke test**, not a load test and not capacity planning. Real local
numbers were measured on 2026-12-05 on one Windows laptop; see **Results** below.

## What this is

`scripts/load_smoke.py` sends a bounded number of read-only `GET` requests to one
loopback endpoint and reports success/error counts, status and exception breakdowns,
latency percentiles, elapsed time and throughput. It is a quick "is the API up and
roughly responsive" check after a local change, nothing more.

The unit tests (`tests/unit/test_load_smoke.py`) run the checker against a tiny
in-process `http.server` on `127.0.0.1` with a random port. They need no external
network and no database.

## HTTP client

`httpx` is already a core dependency (`pyproject.toml`: `httpx>=0.27.0`; resolved
0.29.0 in this worktree after `uv sync --frozen --extra test` picked up the merged
dependabot lock). No new dependency was added for this measurement.

## Endpoints worth targeting

From `src/deep_research/api/main.py`:

| Endpoint | Auth | Notes |
| --- | --- | --- |
| `GET /health` | none | Liveness only: 200 while the process is alive, no database call. |
| `GET /ready` | none | 503 when PostgreSQL/configuration is unavailable; a 503 is counted as an error. |
| `GET /version` | none | Build metadata. |
| `GET /metrics` | bearer token | Opt-in and loopback-only; not the default and needs a token. |

`POST /research` is a write/LLM-costing route. The script only issues `GET` and never
calls it, so no research work or model cost is created.

## How to run

Start the API on loopback with your normal local command, then:

```bash
uv run python scripts/load_smoke.py \
  --base-url http://127.0.0.1:8000 \
  --requests 100 \
  --concurrency 10 \
  --endpoint /health
```

Defaults are `--base-url http://127.0.0.1:8000`, `--requests 100`,
`--concurrency 10`, `--endpoint /health`. Hard caps: 1000 requests and 50
concurrency.

Machine-readable output:

```bash
uv run python scripts/load_smoke.py --base-url http://127.0.0.1:8000 --json
```

Exit codes: `0` = every request was 2xx; `1` = at least one error (non-2xx or a
transport exception such as connection refused/timeout); `2` = invalid arguments or a
non-loopback target, refused before any request is sent.

## Safety limits

- **Loopback only.** The host must be `127.0.0.1`, `localhost` or `::1`. Any other
  host exits `2` before a request is made, so the check cannot be pointed at a shared
  or production service.
- **Read-only GET only.** No auth tokens are read, sent or printed; any userinfo,
  query string or fragment in `--base-url`/`--endpoint` is dropped from printed
  output. There is no POST/PUT/DELETE path.
- **Bounded.** 1–1000 requests, 1–50 concurrency, and a per-request timeout
  (default 10 s, `--timeout`).
- **No secrets printed.** The target shown has credentials, query strings and
  fragments stripped.
- **Your machine only.** Do not point this at the Docker demo stack on port 5434 or at
  another session's database; use an API instance you own and are allowed to test.

## How to read results

- **Success** = 2xx responses. **Errors** = non-2xx responses (e.g. 500) or transport
  exceptions. `Status counts` and `Exception counts` break the errors down.
- **p50 / p95 / p99 / max** are per-request wall-clock latencies in milliseconds,
  measured for every attempt (successful and failed) from just before the request to
  just after the response or exception.
- **Elapsed** is wall-clock for the whole run. **Throughput** = total requests /
  elapsed, not successful-only.
- A single run is a smoke sample, not a benchmark. CPU contention, process startup,
  GC and machine load move these numbers substantially. Do not compare runs across
  machines or times of day as a trend, and do not set capacity from them.
- A `503` from `/ready` means the readiness/dependency check failed (for example the
  database is unavailable or unconfigured); inspect the environment before blaming
  the API process.

## Results

Measured 2026-12-05 on one Windows 11 laptop (11th Gen Intel Core i3-1115G4 @ 3.00 GHz,
4 logical CPUs, 11.7 GB RAM, Python 3.12.10, httpx 0.29.0). The API ran locally on
`127.0.0.1:8765` in offline research mode with a process-scoped test-database override
(the URL is not recorded here). `monitor_health.py --once` confirmed `/health` and
`/ready` both returned 200 before any smoke run.

Exact commands (from the repository root; `--no-sync` avoided re-resolving dependencies):

```bash
uv run --no-sync python -m uvicorn deep_research.api.main:app --host 127.0.0.1 --port 8765
uv run --no-sync python scripts/monitor_health.py --base-url http://127.0.0.1:8765 --once

# three runs each, documented defaults (100 requests, concurrency 10)
uv run --no-sync python scripts/load_smoke.py --base-url http://127.0.0.1:8765 --requests 100 --concurrency 10 --endpoint /health --json
uv run --no-sync python scripts/load_smoke.py --base-url http://127.0.0.1:8765 --requests 100 --concurrency 10 --endpoint /ready --json

# one run at the documented max concurrency bound
uv run --no-sync python scripts/load_smoke.py --base-url http://127.0.0.1:8765 --requests 100 --concurrency 50 --endpoint /health --json
```

| Scenario | Runs | Requests | Concurrency | Success | p50 ms | p95 ms | p99 ms | max ms | req/s |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| `/health`, defaults | median of 3 | 100 | 10 | 100% | 6.14 | 13.32 | 16.12 | 19.17 | 288.20 |
| `/ready`, defaults | median of 3 | 100 | 10 | 100% | 34.16 | 41.96 | 76.82 | 87.21 | 154.15 |
| `/health`, max concurrency | single run | 100 | 50 | 100% | 30.55 | 63.84 | 68.88 | 74.33 | 277.64 |

Every run returned 100/100 HTTP 200 responses with zero transport exceptions. The p50/p95/p99/max
columns are per-request wall-clock latencies; `req/s` is total requests divided by wall-clock
elapsed. The per-run spread is visible in the numbers (for example `/health` p95 ranged 13.17–16.29 ms
across the three default runs), which is why these are samples rather than stable figures.

Caveats: this is loopback only, read-only `GET` only, and no research run, model call or paid API
call was involved. `/ready` pings the database, so its numbers depend on DB round trips; `/health`
does not. Cold start: the first `/ready` call took about 1.5 s while the DB connection pool opened;
the figures in the table are from later calls. Raising concurrency from 10 to 50 raised tail
latency on `/health` without raising throughput here. These figures come from one machine, one
time, one small bounded sample: they are
**not** a capacity claim, a production estimate, or a comparison baseline across machines.

## What this is not, and future work

This is not a load test. It is a single, bounded, unthrottled sample with no ramp,
soak, spike, think time, resource sampling or pass/fail thresholds, and it does not
model production traffic, concurrency limits or data volume. Real load testing is
future work and needs a dedicated load driver, a realistic dataset, sustained-run
design, resource and error-rate targets, and a cleanup plan; it should not be pointed
at shared infrastructure without approval.

## Tests and gates

```bash
uv run pytest -q tests/unit/test_load_smoke.py
uv run ruff check .
uv run mypy src
uv run mypy --platform win32 src
```

The full test suite was not run for this change (the test database on port 5433 is
shared with other sessions).