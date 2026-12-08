# Installation Guide — Agentic Deep Research FV-16

## Overview

This guide covers the portable self-hosted and VPS deployment profile (FV-16). It is a
self-hosted app you install on your own Windows or Linux machine (or your own VPS) —
not a SaaS. PostgreSQL + pgvector is mandatory. AWS and Azure are **templates/docs only**
(`deploy/aws/**`, `deploy/azure/**`, all marked `EXAMPLE, NOT APPLIED`); no cloud account
or credentials are needed or used here.

## Prerequisites

- Python 3.11–3.13 with `uv`
- Docker Engine 24+ with Compose v2 (Docker Desktop on Windows/macOS)
- PostgreSQL 16 + pgvector 0.8.7 (digest-pinned in `docker-compose.selfhost.yml`)
- Loopback-only PostgreSQL binding; ~4 GiB RAM for the API, ~2 GiB for PostgreSQL
- Optional for VPS: nginx/Traefik reverse proxy with TLS
- No Makefile is provided in this repository: use `scripts/install/install-local.sh` /
  `install-local.ps1` and `docker compose`; there are no `make` targets to run.

## Local install — Linux / WSL / macOS

```bash
git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
cd agentic-deep-research
uv sync --frozen --extra test

bash scripts/install/install-local.sh
```

The installer copies `.env.example` to `.env` and creates `.env.selfhost` with
**placeholder values only** (never committed, matched by `.gitignore`'s `.env.*` rule).
Edit both files: replace every `<generate-*>` placeholder with a locally generated
value. Generate a token with
`python -c "import secrets;print(secrets.token_urlsafe(32))"` (16+ chars).

## Local install — Windows (PowerShell)

```powershell
git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
cd agentic-deep-research
uv sync --frozen --extra test

.\scripts\install\install-local.ps1
```

Then edit `.env` and `.env.selfhost` in your editor. All published ports are bound to
`127.0.0.1`, so the same commands work on Windows and Linux.

## Start, migrate, verify

Migrations are run by a one-shot `migrate` service on the compose network, against the
**fresh `adr-fv16` database only**. The API container never runs DDL.

Before the smoke test below, check the role setting: the installer writes an owner
`ADR_DATABASE_URL` together with `ADR_DB_REQUIRE_RESTRICTED_ROLE=1`, which fails closed
on session writes. The verified local path sets `ADR_DB_REQUIRE_RESTRICTED_ROLE=0`.
The restricted `adr_app` path needs tenant-bound `DEEP_RESEARCH_API_TOKENS` (add it to
`.env.selfhost` yourself — `.env.example` only lists `DEEP_RESEARCH_API_TOKEN_TENANTS`)
plus membership rows and is **unverified**; see `SELF_HOSTED_DEPLOYMENT.md`.
`ADR_SELFHOST_VOLUME_PREFIX` is written by the installer, not by `.env.example`; add it
to a hand-written `.env.selfhost` to keep the `adr-fv16-postgres-data` volume name.

```bash
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost up -d --build

# PostgreSQL health
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost \
  exec postgres pg_isready -U adr -d adr_selfhost

# API health
curl -s http://127.0.0.1:8011/health

# One offline research run (no keys, no network calls)
curl -s http://127.0.0.1:8011/research \
  -H "Authorization: Bearer <control-token>" -H "Content-Type: application/json" \
  -d '{"objective":"Local self-hosted smoke test"}'
```

Published host ports are **5441** (PostgreSQL) and **8011** (API), both bound to
`127.0.0.1`. Ports `5433/5434/8502` belong to other local workflows and are never used
by this profile. The named volume is `adr-fv16-postgres-data`.

## VPS profile (reverse proxy + TLS, firewall, backup/restore, upgrade/rollback)

1. Use the same compose profile, but keep `ADR_SELFHOST_PG_BIND=127.0.0.1` and
   `ADR_SELFHOST_API_BIND=127.0.0.1`. Terminate TLS at nginx/Traefik on `443` and
   proxy to `127.0.0.1:8011`. Set `DEEP_RESEARCH_API_TRUSTED_PROXY_COUNT` only to the
   number of proxies **you control**; leave it at `0` otherwise.
2. **Firewall:** allow only SSH, `80/tcp` and `443/tcp`; deny `5441`, `5432` and `8011`
   from any network interface other than loopback (e.g. `ufw default deny incoming`,
   `ufw allow 22/tcp`, `ufw allow 80/tcp`, `ufw allow 443/tcp`, `ufw enable`). Never
   set a compose bind to `0.0.0.0`.
3. **Backup** (logical dump, consistent — do not tar a live PostgreSQL data directory):

   ```bash
   docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost \
     exec -T postgres pg_dump -U adr -d adr_selfhost -Fc > adr-fv16-backup.dump
   ```

4. **Restore into the same `adr-fv16` database** (never into a different DB):

   ```bash
   docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost \
     exec -T postgres pg_restore -U adr -d adr_selfhost --clean --if-exists < adr-fv16-backup.dump
   ```

5. **Upgrade:** `git pull`, edit env files if new keys appear, rebuild with
   `docker compose ... up -d --build --remove-orphans`, then re-run the `migrate`
   service if the release contains schema changes. Verify both health checks.
6. **Rollback:** keep `adr-fv16-postgres-data` intact, check out the previous release,
   rebuild, and — only with an explicit rollback plan — run `alembic downgrade <rev>`
   through the `migrate` service. Do **not** use `down -v` unless you intend to delete
   all research data.

## Security notes

- Non-root where practical: the image already runs as `appuser` (uid 10001) and the
  compose services set `no-new-privileges` and `cap_drop: ALL` where applicable.
- No default production credentials: compose requires `ADR_PG_PASSWORD`,
  `ADR_DATABASE_URL` and `DEEP_RESEARCH_CONTROL_TOKEN` via `:?`; `.env.example` contains
  placeholders only. Secrets live outside git (`.env`, `.env.selfhost`).
- PostgreSQL is bound to loopback by default and is not published to `0.0.0.0`.
- Restricted runtime role: set `ADR_DB_REQUIRE_RESTRICTED_ROLE=1` and use the `adr_app`
  role URL for the API (see `docs/deployment/SELF_HOSTED_DEPLOYMENT.md`).
