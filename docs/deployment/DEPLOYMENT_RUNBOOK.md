# Deployment Runbook — Agentic Deep Research

Scope: self-hosted deployment of the existing Docker/compose artifacts. This is an
operator procedure, not an automated deploy. All commands are illustrative and must be
adapted to the operator's environment. Never place real credentials in this repository.

## 0. Preconditions

- Docker Engine 24+ with Compose v2; PostgreSQL 16 with `pgvector` 0.8.7 (the bundled
  image is pinned by digest in `docker-compose.yml`).
- A strong `DEEP_RESEARCH_CONTROL_TOKEN` (16+ chars) and, for tenant mode, the scoped
  token/tenant-identity JSON described in `docs/SECURITY_MODEL.md`.
- `ADR_DB_REQUIRE_RESTRICTED_ROLE=true` in production so RLS cannot be bypassed by a
  superuser/owner connection (`docs/KNOWN_LIMITATIONS.md:21-35`).

## 1. First install / upgrade

1. `cp .env.example .env` and set the required `ADR_*` variables (passwords, token, DB
   URL, optional S3/Redis/Neo4j). Confirm `git status` shows `.env` ignored.
2. Apply migrations **as the migrator/owner role**, once, before starting the API:
   ```
   ADR_DATABASE_URL=postgresql+psycopg://<migrator>@<host>:5432/<db> \
     python -m alembic -c alembic.ini upgrade head
   ```
   Verify: `alembic current` reports the expected head (currently
   `0007_hnsw_rag_embedding`). The runtime role performs **no** DDL
   (`persistence/migrations.py::ensure_schema_at_head`).
3. Provision the restricted runtime role and RLS policies from
   `docs/DEMO.md` / `alembic/versions/0005_app_role_and_rls.py` and
   `0006_p0_2_tenant_context_rls.py`. Confirm `rolbypassrls = false` for `adr_app`.
4. Apply migrations, then start backends and API:
   ```
   docker compose --profile demo run --rm migrate   # one-shot owner migration (migrate is in the demo profile)
   docker compose --profile api up -d               # api waits for postgres, not for migrate
   ```
   `migrate` is profile-gated to `demo` in `docker-compose.yml`, so `--profile api`
   alone does not start it; migrations must be applied first. The postgres healthcheck
   still gates API startup.

## 2. Health verification

- `GET /health` → 200 liveness; `GET /ready` → 200 only when PostgreSQL is reachable
  (503 otherwise); `GET /version` → build metadata.
- Verify non-root: `docker compose --profile api exec api id` should show uid 10001.
- Verify logs are JSON and secret-free: `docker compose --profile api logs api`.
- If metrics are enabled, confirm `/metrics` is loopback-only and token-protected.

## 3. Routine operations

- **Restart API:** `docker compose --profile api restart api`. The lifespan handler
  disposes the DB engine on shutdown; in-flight requests may be interrupted but no
  schema change occurs.
- **Restart worker:** RQ workers are started manually (`docs/SCALE.md`); use the documented
  `deep-research-worker` command and graceful stop. Jobs carry TTLs and an enqueue
  deadline (`scale/queue.py`).
- **Scale-out:** see `docs/SCALE.md` for the two-worker topology and single-writer
  constraints. Approval-mode runs remain in-process by design.
- **RAG backfill:** opt-in via `ADR_RAG_BACKFILL_ON_START`; failure is logged, not fatal.

## 4. Backup and restore

- Follow `docs/DATABASE_BACKUP_RECOVERY.md` exactly. Logical `pg_dump`/`pg_restore` and
  WAL/PITR were executed on two disposable PG16 containers with verified row equality
  (`docs/BACKUP_RESTORE_EVIDENCE.md`).
- **Full-cluster physical restore was not executed by this project** — it remains an
  operator drill. Do not declare DR verified until you have performed one.
- Take a backup **before** any Alembic upgrade or major version change.

## 5. Failure response

- API/worker crash: restart the service; PostgreSQL is authoritative and checkpoints
  survive (`tests/integration/test_failure_recovery.py`).
- Provider timeout: bounded fallback records a reason, never fabricates evidence.
- DB interruption: the repository fails closed and `ensure_schema_at_head` blocks
  operation if the schema is not at head; restore connectivity, verify head, retry.
- Cross-tenant denial: generic 403, no target id echoed; audit event emitted.
- Escalate the 53 High base-image findings per `docs/A08_*` before public exposure.

## 6. Rollback

Application rollback is image-tag plus Alembic downgrade to the previous revision,
**after a verified backup**. Index/data migrations in this work package
(`0007_hnsw_rag_embedding`) are additive-only: `downgrade()` is intentionally empty and
dropping the index is optional and non-destructive. Never edit an already-applied
migration.

## 7. Known gaps

Load testing is a loopback smoke test (10/50 concurrency, GET only); live crash/chaos,
CI container scanning, and a production full-cluster restore drill are outstanding. See
`docs/deployment/PRODUCTION_READINESS.md` and the final completion report.
