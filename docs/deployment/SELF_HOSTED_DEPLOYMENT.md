# Self-Hosted Deployment — Agentic Deep Research FV-16

## Profile Summary

The `selfhost` compose profile (`docker-compose.selfhost.yml`) provides a portable local or VPS deployment of the Agentic Deep Research application. It uses only loopback binding (127.0.0.1) for PostgreSQL and API services, with no ports published to `0.0.0.0` by default.

## Service Map

| Service | Host Port | Container Port | Bind Address | Notes |
|---|---|---|---|---|
| postgres | 5441 | 5432 | 127.0.0.1 | pgvector-enabled, loopback-only |
| api | 8011 | 8000 | 127.0.0.1 | FastAPI research API, non-root user |

## Environment Variables (`.env.selfhost`)

Copy `.env.selfhost.example` to `.env.selfhost` and generate local values. Key variables:

| Variable | Default | Description |
|---|---|---|
| `ADR_SELFHOST_PG_BIND` | `127.0.0.1` | PostgreSQL bind address (loopback only) |
| `ADR_SELFHOST_PG_PORT` | `5441` | PostgreSQL host port |
| `ADR_SELFHOST_API_BIND` | `127.0.0.1` | API bind address (loopback only) |
| `ADR_SELFHOST_API_PORT` | `8011` | API host port |
| `ADR_PG_PASSWORD` | _(generate)_ | PostgreSQL superuser password |
| `DEEP_RESEARCH_CONTROL_TOKEN` | _(generate 16+ chars)_ | API bearer token for `/research` |
| `ADR_DB_REQUIRE_RESTRICTED_ROLE` | `1` | Enforce restricted `adr_app` role for API |

## Volume Naming

Volumes are prefixed with `${ADR_SELFHOST_VOLUME_PREFIX:-adr-fv16}` to isolate deployments:

- `adr-fv16-postgres-data` — PostgreSQL data directory
- No Redis, Minio, or Neo4j in the selfhost profile (opt-in via other compose profiles)

## Migration Workflow

Migrations run once via the `migrate` service before the API starts:

```bash
docker compose -p adr-fv16 -f docker-compose.selfhost.yml up migrate
```

This executes `alembic upgrade head` against the fresh `adr_selfhost` database using the owner URL. The runtime API uses the restricted `adr_app` role with RLS enabled; **no DDL runs inside API containers**.

## Health Checks

- **PostgreSQL**: `pg_isready -U adr -d adr_selfhost` (interval 10s in compose)
- **API**: `python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8011/health', timeout=4).status == 200 else 1)"` (interval 30s)

Both services have `restart: unless-stopped`.

## Upgrade Path

1. `git pull` to obtain latest code and compose files
2. `docker compose -p adr-fv16 -f docker-compose.selfhost.yml up -d --build`
3. If schema changes exist, re-run: `docker compose -p adr-fv16 -f docker-compose.selfhost.yml up migrate`
4. Verify health checks pass

## Rollback

- Use `docker compose -p adr-fv16 -f docker-compose.selfhost.yml down -v` to remove volumes (data loss!)
- Or preserve the `adr-fv16-postgres-data` volume and re-run from a prior compose version
- Never restart the PostgreSQL container with a different data directory without backing up first