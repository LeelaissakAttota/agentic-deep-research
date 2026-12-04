# Stage 0 — PostgreSQL-Only Architecture Verification (Workstream F)

**Scope label:** all findings are **[box copy, not laptop]**. READ-ONLY. **No database connection was made**, and no alembic or tests were run. Git-ignored SQLite files found on disk were identified by size, mtime and the 15-byte file header only. Their contents were **not opened**.
**Date:** 2026-12-04 (IST) · Owner rule: "PostgreSQL is mandatory. SQLite is not permitted."

## 1. Executive summary
- **Production runtime code is PostgreSQL-only (VERIFIED, static).** `src/` (main and wt) has **0** references to `sqlite`. URLs are normalised to `postgresql+psycopg://` and other schemes are rejected. The repository factory raises if `ADR_DATABASE_URL` is missing; there is no fallback. `sqlite3`/`aiosqlite` are banned by ruff.
- **SQLite still exists in 3 places, none of them production runtime code:**
  1. **Test:** `tests/unit/test_tenancy.py:124` `sa.create_engine("sqlite:///:memory:")` (wt, uncommitted).
  2. **Optional dependency:** `chromadb` (`memory` extra) persists through an embedded SQLite file. The upstream design is an ASSUMPTION, but the on-disk artefact below confirms it.
  3. **Historical local data (git-ignored):** five SQLite files under `data/` on the main checkout. One of them, `data/vector_store/chroma.sqlite3`, was modified on **2026-12-02 18:14**, so it is in **recent local use**.
- **Migration authority:** committed `main` still runs DDL at application start (runtime migrations in `persistence/migrations.py` plus Alembic 0001–0002, so two paths). The wt implements **D6 "Alembic only"** (`ensure_schema_at_head`, required head `0006`), uncommitted and unverified.
- **RLS and tenant isolation are implemented in wt migrations and code but NOT VERIFIED at runtime.** The default compose and CI DB user is the owner/superuser `adr`, which bypasses RLS.

## 2. Methodology
`rg` for `sqlite`, `.db` and `.sqlite` across the tree (main, worktrees, tests, docs, config, CI, Docker); read of the persistence, alembic, rag and tenancy modules; `.gitignore` checks with `git check-ignore --no-index`; file-header check (`head -c 15`) only.

## 3. Verification checklist
| Item | Status | Evidence |
|---|---|---|
| PostgreSQL is the authoritative backend | VERIFIED (code) | `persistence/factory.py:1-7,18-43` (raises `database_not_configured`, "there is no fallback"); `pyproject.toml:39-43` (sqlalchemy, psycopg, alembic are core) |
| Database configuration | VERIFIED (code) | `ADR_DATABASE_URL` via `ScaleSettings().secret("database_url")` (`factory.py:26-27`); scheme normalisation and rejection `sqlalchemy_repository.py:41-64`; `alembic/env.py:38-50` ("PostgreSQL only"); compose comment "no SQLite or in-memory fallback" `docker-compose.yml:111` |
| Opt-in non-PG repository | VERIFIED: present, explicit-only | `build_ephemeral_session_repository` (`factory.py:46-57`) is in-memory, not SQLite. Guarded at `api/research_service.py:898-904` ("only supported for deterministic offline runs") |
| Migration system | main: **two paths** (runtime DDL `persistence/migrations.py` main `:65` executes `SCHEMA_METADATA_DDL`; Alembic 0001–0002). wt: **Alembic only** (`migrations.py:1-14`, `:68` head `0006`, `:71` rejects `0004`), NOT VERIFIED on a DB | chain `0001→…→0006` (`revision/down_revision`); 0006 forward-only (`0006:20`) |
| ORM / access layer | VERIFIED (code) | SQLAlchemy 2.x Core (`sqlalchemy_repository.py`), psycopg 3 driver; RAG via raw parameterised SQL (`rag/pg_store.py:111-165`) |
| Tenant isolation / RLS | PARTIAL, runtime NOT VERIFIED | 0005 ENABLE+FORCE RLS + `tenant_isolation` (`0005:85-94`); 0006 strict policy, NULL quarantine, admin-only tables, `adr_migrator` (`0006:5-18,84-180`); wt `tenant_transaction` in the repo (6 sites) and RAG (4 sites). Recorded: restricted role sees 0 `research_sessions` rows without context, and `adr_tenants` is fully readable (`P0-2_WORKING_NOTES.md:49-51`) |
| Runtime DB role | **NOT SAFE by default** | compose `POSTGRES_USER: adr` (`docker-compose.yml:41`) and app URL `adr@postgres` (`:13`); CI `POSTGRES_USER: adr` (`quality.yml:34`). The owner/superuser bypasses RLS. D1 (`adr_app` LOGIN) is only in unapplied 0006 |
| Connection pooling | VERIFIED (code) | `pool_size` 5, `max_overflow` 10, timeout/recycle/connect timeouts validated (`sqlalchemy_repository.py:34-35,232-275`), `pool_pre_ping=True` (`:275`). Extra engines without disposal: `tenancy/db.py:33` (cached), `rag/pg_store.py:184` (per build, F-18) |
| Transaction management | VERIFIED (code) | `tenant_transaction`: transaction-local `set_config(..., true)`, rollback on `BaseException`, `RESET` on error, always closes (`tenancy/db.py:40-73`). Session write = single transaction with owner check (`sqlalchemy_repository.py:346-376`) |
| Persistence consistency | PARTIAL | 851 NULL-tenant `research_sessions` rows recorded (`P0-2_WORKING_NOTES.md:27`); D3 quarantine (no backfill) in 0006 `:16-18`. Legacy `PgVectorIndex` runtime DDL remains (`rag/index.py:202-208`, F-13) but has **0 callers** of `open_index` in `src/` |
| pgvector | VERIFIED (config) | pinned `pgvector/pgvector:0.8.7-pg16-bookworm@sha256:7b82…` in compose (`:37`) and CI (`quality.yml:32`); CI asserts `CREATE EXTENSION vector` (`:64-81`) |

## 4. SQLite inventory
| # | Location | Category | Evidence | Status |
|---|---|---|---|---|
| Q1 | `src/**` (main + wt) | production runtime | `rg -i sqlite src` = **0** hits; ruff ban `pyproject.toml:124-127` | CLEAN |
| Q2 | `tests/unit/test_tenancy.py:124` (wt) | test-only | `sa.create_engine("sqlite:///:memory:")` for tenancy model tests | VIOLATION of the owner rule in test code (not production). Replacing it needs separate approval and must not weaken the test |
| Q3 | `chromadb` (memory extra) | optional runtime dependency | `memory/vector_store.py:125-128` `PersistentClient`; `pyproject.toml:60` | SQLite-backed store via a dependency. Removal proposed (impact analysis) |
| Q4 | `data/vector_store/chroma.sqlite3` | local data, git-ignored | header "SQLite format 3", 1,929,216 B, mtime **2026-12-02 18:14** | recent use. Do not delete (owner rule). Owner decision needed |
| Q5 | `data/research_memory.sqlite` | historical local data, ignored | header SQLite, 4,841,472 B, mtime 2026-11-19 15:05 | legacy. No current code path references it |
| Q6 | `data/learning.db`, `data/assistant.db`, `data/traces/spans.db` | historical local data, ignored | SQLite headers; mtimes 2026-11-09…11-14 | code now uses PostgreSQL under these "logical ids" (`core/config.py:175`, `assistant/store.py:39-46`). The names look like SQLite but are PG-backed (VERIFIED in docs `docs/SCALE.md:142`, `docs/CONTROL_API.md:34`) |
| Q7 | `docs/ASSISTANT.md:5` | documentation | says `<memory_dir>/assistant.db` "(default `data/assistant.db`…)" as if it were a file | **Conflicting record** with `docs/SCALE.md:142` (PG-backed). Not resolved here |
| Q8 | historical migrations | — | Alembic 0001–0006 contain no SQLite | CLEAN |
| Q9 | `uv.lock` | dependency | no `aiosqlite` or other SQLite driver | CLEAN |

## 5. Findings
| ID | Severity | Finding | Verified? |
|---|---|---|---|
| PG-01 | HIGH | Default runtime/CI DB user is the owner/superuser, so RLS is bypassed. Restricted-role operation (D1) exists only in unapplied 0006 | VERIFIED (config) |
| PG-02 | MEDIUM | Main has two migration authorities (runtime DDL + Alembic). D6 Alembic-only exists only in wt | VERIFIED |
| PG-03 | MEDIUM | chromadb adds an SQLite store, and a recent `chroma.sqlite3` exists | VERIFIED (file header/mtime) |
| PG-04 | MEDIUM | SQLite in-memory engine in `test_tenancy.py:124` | VERIFIED |
| PG-05 | LOW | 851 NULL-tenant rows need the D3 quarantine to be applied and verified | RECORDED |
| PG-06 | LOW | Legacy runtime-DDL `PgVectorIndex` remains selectable but has no caller (F-13) | VERIFIED |

## 6. Verified vs unverified
VERIFIED: code paths, configs, file presence. NOT VERIFIED: live DB revision, role attributes, RLS behaviour, row counts (only recorded values quoted), contents of SQLite files (deliberately not opened).

## 7. Recommendations (recommendations only)
1. P0-2: apply 0006 on a disposable PostgreSQL, connect the app as `adr_app` (D1), and re-run the isolation suite as that role. Record the evidence.
2. Owner decision on Q2/Q3/Q4. The chromadb removal is in the impact analysis. Keep the data files (no deletion without explicit OK).
3. Reconcile `docs/ASSISTANT.md:5` in a later approved docs change.

## 8. Blockers
B-F1: no DB access in this stage, so RLS is unverifiable. B-F2: the laptop is offline, and the laptop DB state is unknown beyond the P0-2 notes.
