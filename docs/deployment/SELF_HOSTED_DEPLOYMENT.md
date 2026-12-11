# Self-Hosted Deployment — Agentic Deep Research FV-16

## Profile summary

`docker-compose.selfhost.yml` is a portable local/VPS profile (not SaaS, not cloud).
PostgreSQL + pgvector is mandatory; no Redis, MinIO or Neo4j are started here.
All host ports are bound to `127.0.0.1` by default; nothing is published to `0.0.0.0`.

Always pass `--env-file .env.selfhost`: Compose otherwise reads `.env`, whose values are
local-dev placeholders and whose `ADR_DATABASE_URL` targets the 5433 demo database.

| Service | Host port | Container port | Bind | Notes |
|---|---|---|---|---|
| `postgres` | 5441 | 5432 | 127.0.0.1 | pgvector 0.8.7 / PG16, digest-pinned |
| `api` | 8011 | 8000 | 127.0.0.1 | FastAPI, non-root `appuser` (uid 10001) |
| `migrate` | — | — | — | one-shot `alembic upgrade head`, no DDL in API |

Ports `5433/5434/8502` are reserved for other local workflows and are never used by
this profile.

## Environment (`.env.selfhost`)

Created by `scripts/install/install-local.sh` / `install-local.ps1` with placeholders
only; never commit it. Key variables:

| Variable | Default | Description |
|---|---|---|
| `ADR_SELFHOST_PG_BIND` | `127.0.0.1` | PostgreSQL bind address (loopback only) |
| `ADR_SELFHOST_PG_PORT` | `5441` | PostgreSQL host port |
| `ADR_SELFHOST_API_BIND` | `127.0.0.1` | API bind address (loopback only) |
| `ADR_SELFHOST_API_PORT` | `8011` | API host port |
| `ADR_PG_PASSWORD` | _(required)_ | Local PostgreSQL owner password (no default) |
| `ADR_DATABASE_URL` | _(required)_ | Runtime role URL; use restricted `adr_app` |
| `DEEP_RESEARCH_CONTROL_TOKEN` | _(required)_ | Bearer token, 16+ chars |
| `ADR_DB_REQUIRE_RESTRICTED_ROLE` | `1` | Fail closed unless `adr_app` is used |
| `ADR_ALLOW_PRIVILEGED_DB_ROLE` | _(unset)_ | Local-development override; tenant-scoped tokens otherwise require the restricted-role guard |
| `ADR_SELFHOST_VOLUME_PREFIX` | `adr-fv16` | Named-volume prefix (written by the installer; not present in `.env.example`) |

### Runtime role caveat (observed during FV-16 validation)

The compose default is `ADR_DB_REQUIRE_RESTRICTED_ROLE=1`. A **legacy unbound**
`DEEP_RESEARCH_CONTROL_TOKEN` has no tenant id: forced RLS on `research_sessions`
rejects session writes by the restricted `adr_app` role (503 `store_unavailable` /
`status=failed`). A restricted-role deployment needs a **tenant-bound** token
(`DEEP_RESEARCH_API_TOKENS` plus `DEEP_RESEARCH_API_TOKEN_TENANTS` and membership rows;
`.env.example` lists only `DEEP_RESEARCH_API_TOKEN_TENANTS`, so add
`DEEP_RESEARCH_API_TOKENS` to `.env.selfhost` yourself). Verification on 2026-12-11
confirmed the restricted `adr_app` runtime with tenant-bound tokens works; the extra
database `CREATE` grant is **not required**. The earlier FV-16 validation used the
owner role with `ADR_DB_REQUIRE_RESTRICTED_ROLE=0`; that remains the historical result
for that validation run.

When `DEEP_RESEARCH_API_TOKEN_TENANTS` contains tenant bindings, startup requires
`ADR_DB_REQUIRE_RESTRICTED_ROLE=1`. For local development only, explicitly set
`ADR_ALLOW_PRIVILEGED_DB_ROLE=1` to override that startup requirement. A privileged
database connection (database/table owner, superuser, or `BYPASSRLS`) always emits
a warning without logging the role name or connection details; with the restricted-role
guard enabled, database/table owners, superusers, and `BYPASSRLS` connections are refused.

## Volumes and persistence

`adr-fv16-postgres-data` (from `${ADR_SELFHOST_VOLUME_PREFIX:-adr-fv16}-postgres-data`)
holds all research data and survives restarts and rebuilds. It is never removed by the
upgrade path. Logical backup/restore uses `pg_dump -Fc` / `pg_restore --clean` into the
**same** `adr_selfhost` database (see `INSTALLATION_GUIDE.md`).

## Migrations and health

```bash
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost up -d --build
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost run --rm migrate   # optional idempotent re-check; up -d already starts migrate

# DB health (inside compose)
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost \
  exec postgres pg_isready -U adr -d adr_selfhost
# API health (from host)
curl -s http://127.0.0.1:8011/health
```

The compose API healthcheck probes `http://127.0.0.1:8000/health` **inside** the
container; the host-side equivalent is port `8011`. The repository `Dockerfile` already
has a non-root `USER appuser` and a `HEALTHCHECK`; no Dockerfile or base
`docker-compose.yml` change is required for this profile.

## Upgrade / rollback

1. `git pull`, then rebuild with `docker compose ... up -d --build --remove-orphans`.
2. Re-run `migrate` only when the release includes schema changes.
3. Rollback: preserve `adr-fv16-postgres-data`, check out the prior release, rebuild;
   use `alembic downgrade <rev>` through `migrate` only with an explicit rollback plan.
   Never use `down -v` unless deleting all data is intended.
