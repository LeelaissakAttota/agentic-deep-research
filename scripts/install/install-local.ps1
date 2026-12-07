# FV-16 local installer — Windows (PowerShell 7+).
# Creates placeholder-only env files; never writes real credentials and never commits them.
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root
Write-Host "FV-16 self-hosted local install (Windows / PowerShell)"

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker not found. Install Docker Desktop (Engine 24+) with Compose v2."
}
if (-not (docker compose version)) {
    throw "Docker Compose v2 not found."
}
if (-not (Test-Path "docker-compose.selfhost.yml")) {
    throw "docker-compose.selfhost.yml not found at $Root"
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (placeholders only). Edit it with local values."
}

if (-not (Test-Path ".env.selfhost")) {
    $selfhost = @'
# FV-16 self-hosted environment - PLACEHOLDERS ONLY. Never commit this file.
# Generate your own local values before exposing the API to anything but loopback.
ADR_PG_DB=adr_selfhost
ADR_PG_USER=adr
ADR_PG_PASSWORD=<generate-local-password>
# Owner URL used only by the one-shot migrate service on the compose network.
ADR_DATABASE_URL=postgresql+psycopg://adr:<generate-local-password>@postgres:5432/adr_selfhost
# After provisioning the restricted adr_app role, point the api service at it - see SELF_HOSTED_DEPLOYMENT.md.
DEEP_RESEARCH_CONTROL_TOKEN=<generate-16-plus-char-token>
DEEP_RESEARCH_RESEARCH_MODE=offline
ADR_DB_REQUIRE_RESTRICTED_ROLE=1
ADR_SELFHOST_PG_BIND=127.0.0.1
ADR_SELFHOST_PG_PORT=5441
ADR_SELFHOST_API_BIND=127.0.0.1
ADR_SELFHOST_API_PORT=8011
ADR_SELFHOST_VOLUME_PREFIX=adr-fv16
'@
    Set-Content -Path ".env.selfhost" -Value $selfhost -Encoding utf8NoBOM
    Write-Host "Created .env.selfhost with placeholders. Edit it before starting services."
}

Write-Host ""
Write-Host "FV-16 local install prepared. Next:"
Write-Host "  1. Edit .env.selfhost (replace all <generate-*> placeholders)."
Write-Host "  2. docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost up -d --build"
Write-Host "  3. See docs/deployment/INSTALLATION_GUIDE.md for health, backup and rollback."
