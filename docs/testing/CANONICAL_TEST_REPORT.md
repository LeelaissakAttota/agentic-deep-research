# Canonical Test Report — ADR-FV-12

**Baseline commit:** `2ae6cbdb8d5f03616cbd40e3df4bd8dc175e88d5` (target `main`, current
`origin/main` at fetch time). Local task worktree: `adr-final-engineering-completion`
at that commit, with the ADR-FV implementation changes described in the final report.
**Report date:** 2026-12-06.

## Environment (VERIFIED)

| Item | Value |
|---|---|
| OS | Windows 11 (host), Docker Desktop Linux containers |
| Python | 3.12.10 (project `.venv`; system Python 3.15.2 is not used) |
| pytest | 9.2.0; pytest-asyncio 1.5.0 |
| PostgreSQL | 16.15 (Debian 16.15-1.pgdg12+2) in `adr-test-postgres` |
| pgvector | 0.8.7 (`pgvector/pgvector:0.8.7-pg16-bookworm`) |
| SQLAlchemy / psycopg / Alembic | 2.1.9 / 3.3.9 / 1.20.1 |
| Test DB | `postgresql://…@127.0.0.1:5433/adr_test` (value read from local `.env`, never printed) |
| Import isolation | `PYTHONPATH=<worktree>\src;<worktree>` so imports resolve to the baseline worktree, not the stale main checkout |
| PG gate | `ADR_REQUIRE_PG=1` (missing PG infrastructure fails, never silently skips) |

## Historical counts (REPORTED — not current results)

| Source | Claim | Classification |
|---|---|---|
| `README.md:481` | 2409 passed / 62 skipped (2026-12-05) | REPORTED in docs |
| PR #60 / task brief | 2460 passed / 31 skipped | REPORTED in PR/task brief |
| `CHANGELOG.md` / `PROJECT_STATUS.md` | 2022 passed / 9 skipped; 1732 collected / 1674 passed / 58 skipped; older values | REPORTED historical snapshots |

None of these were copied as current results.

## Reproduction sequence (VERIFIED)

1. Fetch/inspect remote `main` (read-only). Local main checkout was stale at `ba974cf…`
   (60 commits behind); the dedicated worktree at `2ae6cbd` was used for all work.
2. `alembic upgrade head` against the disposable `adr_test` database. **This step is
   required**: without it, 54 tests fail with `PersistenceSchemaError` and 5 error in
   the restricted-role fixture. The first baseline run (before this step) measured
   **2436 passed / 10 skipped / 54 failed / 5 errors** — an environment misconfiguration,
   not an application defect.
3. Full suite with `ADR_TEST_DATABASE_URL`, `ADR_REQUIRE_PG=1` and worktree import path.

## Final canonical result (VERIFIED)

**Update (2026-12-06, T1 benchmark env-leak fix — VERIFIED, CURRENT):** **2525 passed, 10 skipped, 0 failed, 4 warnings** in 669.24 s (11:09) — **2535 collected** (2525 + 10). Command: from the worktree, `<main repo>/.venv/Scripts/python.exe -m pytest -q -rs` with `ADR_REQUIRE_PG=1`, `PYTHONPATH=<worktree>\src;<worktree>`, `ADR_TEST_DATABASE_URL` read from the local `.env` (never printed), and the `pytest` lock held and then removed. Environment as in the table above. Skip #7, `tests/unit/test_rag.py:315` (`test_pgvector_round_trip`), is **RESOLVED**: it now runs and passes because `scripts/bench_performance.py::_bench_url()` returns the benchmark URL without mutating `os.environ["ADR_TEST_DATABASE_URL"]`; two new regression tests in `tests/unit/test_bench_performance.py` assert the env value is unchanged (explaining the +2 collected tests). The remaining 10 skips are unchanged and listed below. The 2522/11 result immediately below is historical.

**Update (2026-12-06, Group A fixes — VERIFIED, HISTORICAL):** **2522 passed, 11 skipped, 0 failed, 4 warnings** in 689.43 s (11:29) — full suite, 2533 collected (2524 + 9 new Group A regression tests), real PostgreSQL 16.15 + pgvector 0.8.7 (`adr_test`, loopback 5433), `ADR_REQUIRE_PG=1`, project `.venv` (Python 3.12.10, all optional extras installed) with the worktree `src` first on `PYTHONPATH`. Command: `$env:ADR_REQUIRE_PG='1'; $env:PYTHONPATH="$PWD\src"; ..\..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -rs` (PowerShell, from the worktree; `ADR_TEST_DATABASE_URL` is taken from the local `.env` and never printed). The 11 skip reasons are unchanged. The result below is the previous run, kept for history.

**2513 passed, 11 skipped, 0 failed, 4 warnings** in 717.01 s (11:57) — full suite,
real PostgreSQL 16.15 + pgvector 0.8.7, `ADR_REQUIRE_PG=1`. 2524 tests collected
(2505 at baseline + 19 new regression tests). All 4 warnings are pre-existing
SQLAlchemy notices that the `public.vector` column type is not reflected by
plain SQLAlchemy (`SAWarning: Did not recognize type 'public.vector'`) — they are
not failures and were present before this work package.

An earlier identical run after the steps-RBAC fix reported 1 failure only because
the README static-count snapshot was 1927 while the suite had grown to 1932 test
definitions; the snapshot was corrected to 1932 and the suite re-run clean.

### Exact skipped tests and reasons (`pytest -rs`, reproduced 2026-12-06)
| Node ID | Reason |
|---|---|
| `tests/integration/test_social_sources_live.py:21` | live network smoke test; set `ADR_LIVE_TESTS=1` |
| `tests/integration/test_social_sources_live.py:30` | live network smoke test; set `ADR_LIVE_TESTS=1` |
| `tests/integration/test_social_sources_live.py:40` | live network smoke test; set `ADR_LIVE_TESTS=1` |
| `tests/unit/test_finalize_fixes.py:124` | POSIX permission bits (not applicable on Windows) |
| `tests/unit/test_optional_features.py:37` | only meaningful where every extra is installed; CI optional-features job sets `ADR_REQUIRE_ALL_EXTRAS=1` |
| `tests/unit/test_phase7_fixes.py:170` | set `ADR_TEST_NEO4J_URI` to test real Neo4j |
| `tests/unit/test_rag.py:315` | pgvector extension not installed on the test server (this unit path does not use the configured DB) — **Correction (2026-12-06):** the extension *is* installed (0.8.7); in the full suite it skipped because `tests/unit/test_bench_performance.py` runs `scripts/bench_performance.py`, whose `_bench_url()` rewrote `os.environ["ADR_TEST_DATABASE_URL"]` to the benchmark database for the rest of the session. **RESOLVED (2026-12-06, T1, VERIFIED):** `_bench_url()` no longer mutates the env var; the test now runs and passes in the full suite. Row retained as history. |
| `tests/unit/test_scale_graph.py:140` | set `ADR_TEST_NEO4J_URI` to test real Neo4j |
| `tests/unit/test_scale_multiworker.py:34` | set `ADR_TEST_REDIS_URL` and `ADR_TEST_DATABASE_URL` for the real topology test |
| `tests/unit/test_scale_queue.py:123` | set `ADR_TEST_REDIS_URL` to run against real Redis |
| `tests/unit/test_scale_storage.py:167` | set `ADR_TEST_S3_*` to test real MinIO/S3 |

Skips are reported as skips, never as passes.

## Quality gates (VERIFIED)

| Gate | Command | Result |
|---|---|---|
| Ruff | `python -m ruff check .` | All checks passed (exit 0) |
| MyPy strict | `python -m mypy src` | Success — 212 source files, exit 0 |
| MyPy win32 | `python -m mypy --platform win32 src` | Success — 212 source files, exit 0 |
| UV lock | `uv lock --check --offline` | Resolved 187 packages, exit 0 |
| Whitespace | `git diff --check` | Clean (exit 0; only CRLF normalization notices) |
| Secret scan | regex scan of all changed files for API-key/password/bearer patterns | 0 hits |
| Alembic | `alembic upgrade head` and `alembic upgrade … --sql` (offline mode) | Both succeed at head `0007_hnsw_rag_embedding` |
| pgvector integration | `tests/integration/test_hnsw_index.py` (real PG) | 2 passed |
| RLS integration | `tests/integration/test_f7_pg_role_isolation.py` (real PG) | 5 passed |

## Security scan / Docker status

- Trivy container evidence is documented in `docs/A08_*` and `SECURITY_SCAN_SUMMARY.md`:
  0 Critical / 53 High base-OS findings with no upstream fix; release gate intentionally
  fails. No new container build or Trivy execution was performed in this work package.
- Docker Desktop stopped once during concurrent suite runs (resource exhaustion); it was
  restarted and the disposable test container was brought back. No application image
  rebuild was performed — existing build/smoke evidence remains historical (REPORTED).

## Notebook

Raw output is retained **outside the repository** at
`C:\Users\leela\AppData\Local\Temp\opencode\adr_evidence\canonical_full_final.txt`
(also `focused_rbac.txt` and `canonical_full.txt` for the earlier run). No raw log was
added to the worktree, so no temporary log can be staged accidentally. Historical
baselines in `README.md`, `CHANGELOG.md`, `internal-docs/PROJECT_STATUS.md` and
`internal-docs/TASKS.md` are preserved as dated history and are not overwritten.
