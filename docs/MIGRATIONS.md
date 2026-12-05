# Database migrations (Alembic)

PostgreSQL is the only supported database. Alembic manages the schema of the
`research_sessions` and `schema_metadata` tables; the URL is **never** stored in
`alembic.ini` — `alembic/env.py` reads `ADR_DATABASE_URL` at runtime and validates
that it is a PostgreSQL URL using the application's own URL helpers.

## Prerequisites

```bash
# A disposable PostgreSQL URL, e.g. from docker compose up -d postgres
export ADR_DATABASE_URL="postgresql+psycopg://adr:...@127.0.0.1:5433/adr"
uv sync                       # includes Alembic as a core dependency
```

Never commit a real URL. `alembic.ini` intentionally has an empty
`sqlalchemy.url`; a missing `ADR_DATABASE_URL` fails with a credential-free error.

## New (empty) database

```bash
alembic upgrade head          # creates the baseline schema and stamps revision 0001_baseline
alembic current               # shows the current revision
alembic check                 # must report "No new upgrade operations detected"
```

`upgrade head` creates both tables, the `ix_research_sessions_saved_at` index,
and the `schema_metadata` row at version 1. The application's existing forward
migration then sees the expected version and does not replay any DDL.

## Existing database (created by the application's forward migration)

Do **not** run `upgrade head` against a database that already has the schema —
it would try to create tables that exist. Mark it as already at the baseline:

```bash
alembic stamp head            # bookkeeping only: no CREATE, no DROP, no data changes
alembic current               # 0001_baseline
alembic check                 # no autogenerate diff
```

`stamp` is safe on a populated database: it only writes Alembic's
`alembic_version` row. The baseline `downgrade()` is deliberately a no-op, so
`alembic downgrade base` never drops a table, index or row.

## Revision history (0001–0006c)

| Revision | One-line change |
|---|---|
| `0001_baseline` | Initial PostgreSQL research schema (`research_sessions`, `schema_metadata`) from hand-reviewed autogeneration; `downgrade` is a deliberate no-op. |
| `0002_grounded_rag_chunks` | Adds the grounded RAG chunk table with pgvector and guarded extension creation. |
| `0003_tenants_and_rls` | Tenant/organization tables, `tenant_id` columns, and tenant RLS policies (F7). |
| `0004_tenant_jobs` | Persistent tenant-aware job table (F7-C5). |
| `0005_app_role_and_rls` | Creates the restricted `adr_app` role, strict tenant policies, and least-privilege DML grants. |
| `0006_p0_2_tenant_context_rls` | `adr_app` LOGIN NOSUPERUSER NOBYPASSRLS, separate `adr_migrator`, admin-only identity tables, NULL-tenant quarantine, additive tenant indexes. |
| `0006a_s13_app_metadata_read` | SELECT-only grants on `alembic_version` / `schema_metadata` for `adr_app` so runtime head checks work. |
| `0006b_hitl_state` | `adr_hitl_audit` (append-only) and `adr_control_settings`; control-plane tables with no `tenant_id`/RLS. |
| `0006c_run_token_usage` | Per-run/per-agent token ledger; tenant-owned RLS; `adr_app` may SELECT/INSERT (append-only). |

`0006b` and `0006c` are in the Alembic head chain (`alembic heads` →
`0006c_run_token_usage`). Their file docstrings still carry a
“NEEDS OWNER APPROVAL before it is applied to any real database” note; this document
does not treat that note as cleared. Confirm the approval gate before applying the
head to a production database.

### Deferred: 0007 (drop unused enterprise tables)

A proposed migration that drops the unused enterprise tables (organizations,
invitations, and the tenant job store remnants) is **not** in `alembic/versions/`.
It is deferred and REQUIRES a backup and owner approval. Do not hand-write it against
production without a tested restore path.

## Offline SQL

```bash
alembic upgrade head --sql    # emits SQL without connecting (ADR_DATABASE_URL still required for validation)
```

## Authoring a new revision

```bash
alembic revision --autogenerate -m "add some column"
```

Always review the generated file by hand before committing:

* additive, forward-only DDL; **no `DROP`, no data loss, no column type narrowing**;
* never rewrite an existing migration — add a new revision instead;
* backfills must be idempotent and preserve existing rows;
* update `src/deep_research/persistence/schema.py` (the canonical SQLAlchemy
  metadata used for autogeneration) in the same change;
* add or update tests, then run the gates: `ruff check .`, `mypy src`,
  `mypy --platform win32 src`, `uv lock --check`, and the full suite with a real
  PostgreSQL instance and `ADR_REQUIRE_PG=1`.

## Tests

`tests/integration/test_alembic_baseline.py` runs against disposable schemas on
`ADR_TEST_DATABASE_URL` and checks: `upgrade head` on an empty database, no
autogenerate diff against the models, `stamp` on a populated legacy database,
and that the baseline downgrade is a no-op. With `ADR_REQUIRE_PG=1`, a skipped
PostgreSQL test fails the gate.
