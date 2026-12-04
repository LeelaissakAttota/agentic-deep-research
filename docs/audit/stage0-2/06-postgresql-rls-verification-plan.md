# Stage 0.2 — Task 0.2-04: PostgreSQL-Only & RLS Verification Plan

**Scope label:** box copy, not laptop. **Plan only.** Nothing here was executed; no DB connection, migration or test run happened. Every check is currently **NOT VERIFIED** unless marked otherwise.
**Who runs it:** Leela, later, on the laptop. Run it against a **disposable copy** of the dev DB (`adr_test` or a fresh `createdb` clone), never `adr_demo`/production, and only after separate approval for Phase B.
**Secrets:** never paste URLs or passwords into chat or reports. Connect with `psql` using environment variables already set in your shell (e.g. `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, with `PGPASSWORD` or `.pgpass`). Do not echo them.

## Phase A — Read-only inspection (no writes; safe on any DB)
Run as the admin/owner user (e.g. `adr`). Every statement is a catalog or `SELECT` query.

| # | Check | Command / SQL | Expected (PASS) |
|---|---|---|---|
| A1 | Server | `SELECT version();` | PostgreSQL 16.x (P0-2 notes record 16.15; pgvector 0.8.7) |
| A2 | Migration head | `SELECT version_num FROM alembic_version;` | exactly `0006_p0_2_tenant_context_rls`. If `0005_app_role_and_rls`, **0006 is NOT applied**: record it and stop Phase B |
| A3 | Role attributes | `SELECT rolname, rolsuper, rolbypassrls, rolcanlogin, rolcreaterole, rolcreatedb, rolinherit FROM pg_roles WHERE rolname IN ('adr','adr_app','adr_migrator','adr_test') ORDER BY 1;` | `adr_app`: super f, bypassrls f, login **t** (after 0006), createrole f, createdb f, inherit f. `adr_migrator`: super f, bypassrls f. Note which roles are super/bypass (`adr`, `adr_test` expected t/t = **RLS bypass**) |
| A4 | RLS enabled + forced | `SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, pg_get_userbyid(c.relowner) AS owner FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema() AND c.relname IN ('research_sessions','adr_rag_doc_chunks','adr_jobs','adr_memberships','adr_invitations','adr_audit_logs','adr_organizations','adr_tenants','adr_users') ORDER BY 1;` | all 9: `t`, `t`; owner `adr_migrator` (0006:199-209) |
| A5 | Policies | `SELECT tablename, policyname, cmd, roles, qual, with_check FROM pg_policies WHERE schemaname=current_schema() ORDER BY 1,2;` | 7 tenant tables: `tenant_isolation` with `tenant_id = current_setting('app.current_tenant', true)` in both qual and with_check; `adr_tenants`/`adr_users`: `admin_only` |
| A6 | adr_app grants | `SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) FROM information_schema.role_table_grants WHERE grantee='adr_app' GROUP BY 1 ORDER BY 1;` | DML on `research_sessions, adr_rag_doc_chunks, adr_jobs, adr_invitations, adr_audit_logs, adr_organizations`; SELECT only on `adr_memberships`; **nothing** on `adr_tenants`, `adr_users` (D9) |
| A7 | S-13 read grants | `SELECT t, has_table_privilege('adr_app', t, 'SELECT') FROM unnest(ARRAY['alembic_version','schema_metadata']) t;` | must be `t` for the runtime head check (`persistence/migrations.py:89-120`). If `f`, **S-13 confirmed**: the app cannot start as `adr_app` |
| A8 | Schema privileges | `SELECT has_schema_privilege('adr_app', current_schema(), 'CREATE'), has_schema_privilege('adr_migrator', current_schema(), 'CREATE');` | `f`, `t` |
| A9 | NULL-tenant quarantine baseline | `SELECT count(*) AS total, count(*) FILTER (WHERE tenant_id IS NULL) AS null_tenant FROM research_sessions;` (repeat for `adr_rag_doc_chunks`, `adr_jobs`) | counts only; recorded baseline 1055 / 851 (`P0-2_WORKING_NOTES.md:27`). No backfill (D3) |
| A10 | Who the app connects as | `SELECT usename, application_name, count(*) FROM pg_stat_activity WHERE datname = current_database() GROUP BY 1,2;` (while the API runs) | app sessions as `adr_app`; **not** `adr`/`adr_test` (F-01) |
| A11 | Row security setting | `SHOW row_security;` | `on` |

## Phase B — Isolation behaviour as the restricted role (needs separate approval; disposable DB only)
Connect **as `adr_app`** (`PGUSER=adr_app`). Use explicit transactions ending in `ROLLBACK`. Tenant ids are placeholders `<A>` and `<B>`: two existing tenants with sessions, taken from A9 output as the admin.

| # | Check | SQL | Expected |
|---|---|---|---|
| B1 | No context = no rows | `BEGIN READ ONLY; SELECT count(*) FROM research_sessions; ROLLBACK;` | `0` (recorded earlier, `P0-2_WORKING_NOTES.md:51`) |
| B2 | Own tenant only | `BEGIN READ ONLY; SELECT set_config('app.current_tenant','<A>',true); SELECT count(*) AS mine, count(*) FILTER (WHERE tenant_id <> '<A>') AS foreign FROM research_sessions; ROLLBACK;` | `mine ≥ 0`, `foreign = 0` |
| B3 | NULL rows invisible | inside B2: `SELECT count(*) FROM research_sessions WHERE tenant_id IS NULL;` | `0` (quarantined, D3) |
| B4 | Admin tables denied | `SELECT count(*) FROM adr_tenants;` and `… FROM adr_users;` | `ERROR: permission denied` (fixes the recorded 240-row leak) |
| B5 | Cross-tenant write denied | `BEGIN; SELECT set_config('app.current_tenant','<A>',true); UPDATE research_sessions SET status = status WHERE tenant_id = '<B>'; ROLLBACK;` | `UPDATE 0` (B rows invisible) |
| B6 | Cross-tenant insert denied | `BEGIN; SELECT set_config('app.current_tenant','<A>',true); INSERT INTO adr_jobs (job_id, tenant_id, operation) VALUES ('verify-tmp','<B>','verify'); ROLLBACK;` (other columns have defaults, `0004_tenant_jobs.py:17-34`) | `ERROR: new row violates row-level security policy` |
| B7 | DDL denied | `BEGIN; CREATE TABLE rls_probe(x int); ROLLBACK;` | `ERROR: permission denied for schema` |
| B8 | Context reset after commit (pooling) | `BEGIN; SELECT set_config('app.current_tenant','<A>',true); COMMIT; SELECT current_setting('app.current_tenant', true);` | empty string or NULL: the transaction-local setting does not leak to the next use of the pooled connection (`tenancy/db.py:40-73`) |
| B9 | Context reset after error | `BEGIN; SELECT set_config('app.current_tenant','<A>',true); SELECT 1/0; ROLLBACK; SELECT current_setting('app.current_tenant', true);` | empty or NULL |
| B10 | Audit insert path (F-05/F-01 #11) | `BEGIN; INSERT INTO adr_audit_logs (audit_id, tenant_id, action, outcome) VALUES ('verify-tmp','<A>','verify','success'); ROLLBACK;` **without** `set_config` | expect RLS violation. Confirms `record_audit` must run inside `tenant_transaction` |

## Phase C — Test suite as the restricted role (needs separate approval; disposable DB)
- `ADR_REQUIRE_PG=1` and `ADR_TEST_DATABASE_URL` pointing at the restricted role, set in the shell, never printed.
- `pytest -q tests/integration/test_f7_pg_role_isolation.py tests/integration/test_f7_security.py tests/integration/test_tenant_isolation.py tests/unit/test_p0_cross_tenant_isolation.py tests/unit/test_rag_backend_policy.py -p no:randomly`
- Expected: 0 failed, 0 errors. Recorded earlier as the restricted role: 8 failed / 6 errors from harness limits (`P0-2_WORKING_NOTES.md:45-48`). Any harness change must keep or strengthen assertions.
- Migration 0006 evidence: before and after `alembic upgrade head` (run **as `adr_migrator`**, separate approval, disposable DB), capture A2–A7 output. That pair is the 0006 application evidence. It does not exist today: **NOT VERIFIED**.

## Phase D — SQLite sweep (read-only; repo + environment)
| # | Scope | Command | Expected / current box result |
|---|---|---|---|
| D1 | source | `rg -n -i "sqlite" src alembic` | 0 hits (box: **VERIFIED 0**) |
| D2 | tests | `rg -n -i "sqlite" tests` | box: **1 hit** `tests/unit/test_tenancy.py:124` (S-12) |
| D3 | deps (lock) | `rg -n -i '^name = "(aiosqlite\|pysqlite.*\|sqlite.*)"' uv.lock` and `rg -n '"chromadb' pyproject.toml` | box: no SQLite driver; chromadb (embedded SQLite) in the `memory` extra |
| D4 | installed env | `uv pip list --format freeze \| findstr /I "chromadb sqlite"` (PowerShell: `Select-String`) | lists only, no install. Laptop result unknown: **BLOCKED** |
| D5 | runtime data | `Get-ChildItem -Recurse -Force data -Include *.sqlite,*.sqlite3,*.db \| Select FullName,Length,LastWriteTime` | **list only; do not open, move or delete.** Box copy: 5 files (`data/research_memory.sqlite`, `data/learning.db`, `data/assistant.db`, `data/traces/spans.db`, `data/vector_store/chroma.sqlite3`) |
| D6 | ruff ban | `rg -n "sqlite3\|aiosqlite" pyproject.toml` | ban at `pyproject.toml:126-127` (VERIFIED) |

## Pass criteria for "PostgreSQL-only + RLS VERIFIED"
A2 = 0006; A3–A8 as expected; A10 shows `adr_app`; B1–B10 as expected; Phase C green as the restricted role; D1 = 0; D2 resolved (test moved to PG); D3/D4 chromadb removed (D-03 plan); D5 files preserved and documented as legacy. Until all hold, status stays **PARTIAL / NOT VERIFIED**.
