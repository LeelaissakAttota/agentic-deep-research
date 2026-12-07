# Installation Guide — Agentic Deep Research FV-16

## Overview

This guide covers the portable self-hosted and VPS deployment profile (FV-16) for the Agentic Deep Research application. The profile is designed for local Windows/Linux development and VPS deployment behind a TLS reverse proxy.

## Prerequisites

- Docker Engine 24+ with Compose v2
- PostgreSQL 16 with pgvector 0.8.7 (pinned by digest in docker-compose.yml)
- At least 4 GiB RAM for the API container, 2 GiB for PostgreSQL
- A machine-local or VPS host with loopback-only PostgreSQL binding (not publicly exposed)
- Optional: Nginx/Traefik reverse proxy with TLS for VPS deployment

## Quick Start (Local Development)

1. **Set up environment variables**

   ```bash
   cp .env.example .env
   # Edit .env with your values; ADR_TEST_DATABASE_URL is pre-configured for 127.0.0.1:5433/adr_test
   # For self-hosted profile, copy .env.selfhost.example to .env.selfhost and customize
   ```

2. **Start the self-hosted profile**

   ```bash
   docker compose -p adr-fv16 -f docker-compose.selfhost.yml up -d --build
   ```

   This brings up:
   - `postgres` on 127.0.0.1:5441 (loopback only, not 0.0.0.0)
   - `api` on 127.0.0.1:8011 (loopback only)
   - Volumes: `adr-fv16-postgres-data` (named via ADR_SELFHOST_VOLUME_PREFIX)

3. **Run migrations (one-time)**

   ```bash
   docker compose -p adr-fv16 -f docker-compose.selfhost.yml up migrate
   ```

   The `migrate` service runs `alembic upgrade head` against the fresh adr-fv16 database.

4. **Verify health**

   ```bash
   # PostgreSQL health
   docker compose -p adr-fv16 exec postgres pg_isready -U adr -d adr_selfhost

   # API health
   curl -s http://127.0.0.1:8011/health
   ```

5. **Run an offline research session**

   ```bash
   # The API defaults to offline mode; no model keys needed
   curl -s http://127.0.0.1:8011/research -H "Authorization: Bearer <control-token>"
   ```

   Replace `<control-token>` with the value from `.env.selfhost` (`DEEP_RESEARCH_CONTROL_TOKEN`).

## VPS Deployment

For a VPS behind a TLS reverse proxy (nginx/traefik):

1. Same steps 1-4, but:
   - Keep `ADR_SELFHOST_PG_BIND=127.0.0.1` and `ADR_SELFHOST_API_BIND=127.0.0.1` (loopback only)
   - Place a reverse proxy in front of the API on port 443 with TLS
   - The reverse proxy should forward to `127.0.0.1:8011`
   - Never expose PostgreSQL ports (5441/5432) to public networks

2. **Backup and restore** (see `docs/DATABASE_BACKUP_RECOVERY.md`)

   ```bash
   # Backup the adr-fv16 volume
   docker run --rm -v adr-fv16-postgres-data:/volume -v /backup:/backup alpine tar czf /backup/adr-fv16-postgres-data.tar.gz /volume

   # Restore into same adr-fv16 DB (never into a different database)
   docker run --rm -v adr-fv16-postgres-data:/volume -v /backup:/backup alpine tar xzf /backup/adr-fv16-postgres-data.tar.gz -C /
   ```

## Security Notes

- PostgreSQL is bound to loopback by default (127.0.0.1); do not change to 0.0.0.0
- No default production credentials; all passwords must be generated locally and stored only in `.env.selfhost` (never committed)
- The API runs as non-root user uid 10001 inside the container (Dockerfile USER appuser)
- Secrets outside git: all `ADR_*` values live in `.env.selfhost` or operator-provided environment
- `DEEP_RESEARCH_CONTROL_TOKEN` must be 16+ characters; generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"`

## Rollback / Upgrade

- **Rollback migrations**: alembic downgrade to a known prior head (never upgrade DDL on production without explicit rollback plan)
- **Upgrade**: Pull latest images, re-run `docker compose -p adr-fv16 -f docker-compose.selfhost.yml up -d --build --force-orphans`
- Preserve the `adr-fv16-postgres-data` volume across restarts to persist research data