# Component 6 — PostgreSQL: Persistence · Migrations

Scope: box copy, not laptop.

| Part | Modules | Behaviour | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Session repository | `persistence/sqlalchemy_repository.py` (`save_session` `:334`, `load_session` `:388` owner-checked, `session_tenant_id` `:414`, `list_sessions` `:452` / `delete_session` `:472` tenant-scoped in wt) | orchestrator checkpoints every phase; reads through `tenant_transaction` (`tenancy/db.py:40-73`) | EXISTS-COMPLETE | YES | integration `test_postgres_persistence.py`, unit `test_api_persistence_error_status.py`, `test_persistence_connect_timeout.py` | VERIFIED (code) |
| Alembic | main: `0001_baseline`, `0002_grounded_rag_chunks`; **wt only (untracked):** `0003_tenants_and_rls`, `0004_tenant_jobs`, `0005_app_role_and_rls`, `0006_p0_2_tenant_context_rls` | wt runtime requires head exactly `0006_p0_2_tenant_context_rls` (`persistence/migrations.py:68,89-120`); entry `deep-research-migrate` | EXISTS (wt) | YES | `test_alembic_baseline.py`, `test_f7_pg_role_isolation.py` | VERIFIED |
| Legacy runtime DDL | `persistence/migrations.py:24-54` (`SCHEMA_METADATA_DDL`, research_sessions DDL, `TENANT_COLUMN_DDL`), `migrate()` `:128` | legacy path kept next to Alembic | PARTIAL (dual migration paths) | via `migrate` | — | VERIFIED |
| Auxiliary stores | `persistence/pg_store.py` (DB-API shim, `?` placeholders; `CREATE SCHEMA` at runtime `:76`); users `assistant/store.py:22-29` (5 tables), `learning/lessons.py:75-82` (4 tables), `scale/spanstore.py:31` (spans) | **10 tables created at runtime outside Alembic, no tenant column, no RLS**; logical ids `assistant.db`/`learning.db` are not SQLite files (`pg_store.py:1-8`) | EXISTS but outside governance | YES | `integration/test_aux_stores_postgres.py` | VERIFIED (code) |
| RAG chunks | migration 0002 + `rag/pg_store.py` | pgvector exact search | EXISTS | YES (opt-in) | `test_rag_grounding_migration.py` | VERIFIED |
| Tenancy tables | 0003: `adr_tenants`, `adr_organizations`, `adr_users`, `adr_memberships`, `adr_invitations`, `adr_audit_logs`; 0004: `adr_jobs` | RLS ENABLE+FORCE (0005/0006) | EXISTS (wt) | partially (jobs/audit unused) | `test_tenant_isolation.py`, `test_f7_security.py` | VERIFIED (code) |
| Backup/PITR | `persistence/backup.py` (pg_dump/restore command builders), `persistence/pitr.py` (194 LOC) | `pitr.py` has **0 importers** and no entry point | backup EXISTS; PITR ORPHANED | NO | 1 each | VERIFIED |

## SQLite references
Only `tests/unit/test_tenancy.py:124` `sa.create_engine("sqlite:///:memory:")` (S-12). None in `src/` or `alembic/`. VERIFIED (`rg -i sqlite`).

## Gaps / risks
1. **A-01 (new, MEDIUM-HIGH):** auxiliary stores create schemas/tables at runtime. Under D1 (`adr_app` without CREATE privilege) they would fail. They bypass Alembic (D6) and have no tenant isolation. VERIFIED code / runtime NOT VERIFIED.
2. Recorded DB is at `0005` (`P0-2_WORKING_NOTES.md:25`, REPORTED). wt code demands `0006`, so the wt app would refuse to start against that DB until 0006 is applied (fail closed, by design).
3. Tenancy migrations 0003–0006 exist **only as untracked wt files**. main has no tenancy at all. Integration risk if the laptop copy differs.
4. All integration tests are gated by `tests/pg_gate.py`. They skip without PG. Results NOT VERIFIED.
5. F-01: runtime connects as superuser `adr` (see security-status.md).
