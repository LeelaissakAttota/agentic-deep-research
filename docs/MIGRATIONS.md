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

## Revision history (0001–0009)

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
| `0007_hnsw_rag_embedding` | Partial HNSW index for 256-dimension RAG embeddings. `downgrade` drops only that index. |
| `0008_aux_tenant_scope` | Alembic-owned assistant, learning and span tables with tenant RLS. See below. |
| `0009_research_schedules` | `research_schedules` (scheduled research definitions); tenant-owned strict RLS; `adr_app` DML. See below. |

`alembic heads` is `0009_research_schedules`. `0006b` and `0006c` file docstrings still
carry a “NEEDS OWNER APPROVAL before it is applied to any real database” note; this
document does not treat that note as cleared.

### 0009 — scheduled research

**Status: NEEDS OWNER APPROVAL — not applied to any real database.** Additive: one new table
`research_schedules` (id uuid, `tenant_id`, name, query, frequency hourly/daily/weekly, minute, hour,
weekday Mon=0, timezone default `Asia/Kolkata`, enabled, next/last run bookkeeping, created/updated).
`UNIQUE (tenant_id, name)`, index `(enabled, next_run_at)`, ENABLE + FORCE RLS with the standard
`tenant_isolation` policy, `adr_app` SELECT/INSERT/UPDATE/DELETE, owned by `adr_migrator`.
`downgrade` drops only this table and its policy (schedule definitions only).

Because the runtime accepts exactly one head (`REQUIRED_ALEMBIC_HEAD`), a build containing this
revision refuses a database still at `0008` until the owner runs `alembic upgrade head` as
`adr_migrator`. Take a `pg_dump` first. See `docs/SCHEDULED_RESEARCH.md` for the worker.

### 0008 — assistant, learning and span stores

**Self-hosted deployment status (2026-12-11): APPLIED** — applied to the self-hosted
DB on 2026-12-11 (single attempt, exit 0). It was applied as `adr_migrator` before
deploying a build that connects as `adr_app`; the application does not apply it
automatically.

Operators must run `alembic upgrade head` as the **migrator role** (`adr_migrator`)
before deploying an application build that connects as `adr_app`. The runtime no
longer creates these tables. A database that is not at head fails closed when an
assistant, lesson or span store opens.

What the revision adds (no existing table or column is dropped):

* Base tables `adr_assistant_chat`, `adr_assistant_kv`, `adr_assistant_notes`,
  `adr_assistant_reminders`, `adr_assistant_shares`, `adr_lessons`,
  `adr_tool_stats`, `adr_learning_runs`, `adr_identity_versions`, `adr_spans`.
  Each row has `tenant_id` (NOT NULL), `store_key` (NOT NULL) and `user_id`
  (nullable). `user_id` matches the audit pattern: recorded when the caller has
  a user, not a second isolation key.
* Compatibility views under the old names (`chat`, `kv`, `lessons`, `spans`, …)
  that expose the original columns and filter to
  `app.current_tenant` and `app.store_key`. The `shares` view also allows a
  single-id lookup (`app.share_lookup`) inside the same store so a public share
  link can be opened without the creator's tenant context. The token check
  stays in the application. `list` and `revoke` do not set that lookup, so
  tenants still cannot list each other's shares.
* ENABLE + FORCE row level security with the same predicate. `adr_app` gets
  DML only. `adr_migrator` owns the tables, views and identity sequences.

**Existing rows.** Older builds kept one PostgreSQL schema per store,
`adr_<kind>_<12 hex>`. Those schemas are copied, not moved and not dropped:

| Column | Backfill |
|---|---|
| `tenant_id` | `'legacy'` (the same sentinel the process uses when no tenant context is set). NULL is not used: strict RLS would hide it, and the column is NOT NULL. |
| `store_key` | The source schema name, so the same path still finds its rows. |
| `user_id` | NULL. The old tables had no user. |

A tenant-bound request does not see `legacy` rows. To move a copied row under a
real tenant, update `tenant_id` as a superuser. `adr_migrator` is NOBYPASSRLS and
FORCE RLS rejects a cross-tenant `UPDATE`.

`downgrade` drops only the views, policies and tables this revision created.
The original per-store schemas stay, so `upgrade` can copy them again. Rows that
were written only to the new tables (no legacy schema) are removed with those
tables; dump them first if that copy must be kept.

Revisions through `0007` still need a superuser the first time (they create the
`vector` extension and the roles). From a database already at `0007`,
`alembic upgrade head` as `adr_migrator` applies `0008`. CI does that split.

### Upgrading an EXISTING install with legacy schemas

The CI procedure in `.github/workflows/quality.yml` assumes a **fresh** database.
On an existing install the legacy `adr_learning_*`, `adr_assistant_*` and
`adr_tracing_*` schemas are owned by `adr_app`, so `adr_migrator` cannot read them
by default. Before `alembic upgrade head`, grant **temporary** access for each
legacy schema `<s>`:

- `GRANT USAGE ON SCHEMA <s> TO adr_migrator;`
- `GRANT SELECT ON ALL TABLES IN SCHEMA <s> TO adr_migrator;`

After the upgrade is verified, **REVOKE both grants** from `adr_migrator` on every
`<s>`. The backfill only **reads** the legacy schemas (`INSERT … SELECT` into the
new migrated tables); it never moves, alters or drops them — they stay intact.

Always take a `pg_dump` backup before starting. On failure, do **not** stamp the
revision, do **not** blindly retry, and do **not** run the upgrade as a
superuser; stop and diagnose with the operator. Role and key names are documented
here; no connection URLs, ports or secret values belong in these docs.

### Deferred: drop unused enterprise tables

A proposed migration that drops the unused enterprise tables (organizations,
invitations, and the tenant job store remnants) is **not** in `alembic/versions/`.
It is not revision `0007_hnsw_rag_embedding` or `0008_aux_tenant_scope`. By owner
decision (2026-12-11), this drop is deferred indefinitely and is **not planned**;
the unused tables are not needed for the demo. Do not create or apply a destructive
drop migration.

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
