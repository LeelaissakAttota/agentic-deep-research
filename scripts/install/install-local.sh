#!/usr/bin/env bash
# FV-16 local installer — Linux / WSL / macOS.
# Creates placeholder-only env files; never writes real credentials and never commits them.
set -eu

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "FV-16 self-hosted local install (Linux / WSL / macOS)"

if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: Docker not found. Install Docker Engine 24+ or Docker Desktop." >&2
    exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
    echo "ERROR: Docker Compose v2 not found." >&2
    exit 1
fi
if [ ! -f docker-compose.selfhost.yml ]; then
    echo "ERROR: docker-compose.selfhost.yml not found at $ROOT" >&2
    exit 1
fi

# Local application env (the repo's committed template has placeholders only).
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env from .env.example (placeholders only). Edit it with local values."
fi

# Self-host env: generated here so no extra committed template is required.
if [ ! -f .env.selfhost ]; then
    cat > .env.selfhost <<'EOF'
# FV-16 self-hosted environment — PLACEHOLDERS ONLY. Never commit this file.
# Generate your own local values before exposing the API to anything but loopback.
ADR_PG_DB=adr_selfhost
ADR_PG_USER=adr
ADR_PG_PASSWORD=<generate-local-password>
# Owner URL used only by the one-shot migrate service on the compose network.
ADR_DATABASE_URL=postgresql+psycopg://adr:<generate-local-password>@postgres:5432/adr_selfhost
# After provisioning the restricted adr_app role, point the api service at it via
# ADR_DATABASE_URL below (or set it in your shell) — see SELF_HOSTED_DEPLOYMENT.md.
DEEP_RESEARCH_CONTROL_TOKEN=<generate-16-plus-char-token>
DEEP_RESEARCH_RESEARCH_MODE=offline
ADR_DB_REQUIRE_RESTRICTED_ROLE=1
ADR_SELFHOST_PG_BIND=127.0.0.1
ADR_SELFHOST_PG_PORT=5441
ADR_SELFHOST_API_BIND=127.0.0.1
ADR_SELFHOST_API_PORT=8011
ADR_SELFHOST_VOLUME_PREFIX=adr-fv16
EOF
    echo "Created .env.selfhost with placeholders. Edit it before starting services."
fi

echo
echo "FV-16 local install prepared. Next:"
echo "  1. Edit .env.selfhost (replace all <generate-*> placeholders)."
echo "  2. docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost up -d --build"
echo "  3. See docs/deployment/INSTALLATION_GUIDE.md for health, backup and rollback."
