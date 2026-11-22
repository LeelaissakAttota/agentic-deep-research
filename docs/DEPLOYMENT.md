# Deployment Architecture & Reproducibility Runbook (P7-01)

This runbook documents the **actual** topology in `Dockerfile` and
`docker-compose.yml`. It adds no new mandatory infrastructure: PostgreSQL is
already mandatory for persistence, and every other backend is opt-in. The
application already runs offline by default and makes no paid API calls.

## 1. Topology (authoritative: `docker-compose.yml`)

| Service | Profile | Host binding (default) | Purpose | Required? |
| --- | --- | --- | --- | --- |
| `postgres` | — | `127.0.0.1:${ADR_PG_PORT:-5433}:5432` | Mandatory session store (pgvector 0.8.7 / PG16) | Yes |
| `redis` | — | `127.0.0.1:${ADR_REDIS_PORT:-6379}:6379` | Optional RQ queue | No |
| `minio` / `minio-init` | — | `127.0.0.1:${ADR_MINIO_PORT:-9000}:9000` (+ console `9001`) | Optional S3 artifacts | No |
| `otel-collector` | — | `127.0.0.1:${ADR_OTEL_PORT:-4318}:4318` | Optional tracing | No |
| `neo4j` | `graph` | `127.0.0.1:${ADR_NEO4J_PORT_HTTP:-7474}:7474` | Optional GraphRAG | No |
| `api` | `api` | `127.0.0.1:${ADR_API_PORT:-8000}:8000` | FastAPI research API | Optional |

Every published port is bound to loopback. The container's uvicorn binds
`0.0.0.0` only so a published port can reach it from the host; do **not** publish
it on all host interfaces. All third-party images are pinned by tag *and*
digest. Named volumes: `postgres-data`, `redis-data`, `minio-data`, `neo4j-data`.

The image (`Dockerfile`) uses `python:3.13-slim`, installs the project with
`pip install .`, runs as non-root `appuser` (uid 10001), disables bytecode and
pip caches, excludes secrets/tests/docs via `.dockerignore`, and has a
`/health` Docker HEALTHCHECK. `api` additionally sets `no-new-privileges`,
drops all Linux capabilities and caps processes at 256 (P7-02).

## 2. Prerequisites

- Python 3.11–3.13, Docker Engine 29+ with Compose v5+, and Git.
- Locally generated values for `ADR_PG_PASSWORD` and `ADR_MINIO_PASSWORD`
  (`ADR_NEO4J_PASSWORD` only with `--profile graph`). Never commit them.
- `DEEP_RESEARCH_CONTROL_TOKEN` with **at least 16 characters** for the API;
  research requests fail closed without it.
- No network credentials are needed for offline mode. `pip install .` resolves
  from PyPI; in a fully air-gapped environment pre-populate a wheel cache or
  install from the checked-in `uv.lock` before building.

## 3. Reproducible clean-environment deployment

```bash
# 1. Obtain a clean checkout and create an isolated environment.
python -m venv .venv
.venv\Scripts\python -m pip install .          # Windows
# or: uv sync --frozen                          # uses uv.lock

# 2. Configure secrets locally (never commit .env).
cp .env.example .env
#   set ADR_DATABASE_URL, ADR_PG_PASSWORD, ADR_MINIO_PASSWORD,
#   DEEP_RESEARCH_CONTROL_TOKEN in .env

# 3. Start the mandatory backend, then optional ones as needed.
docker compose up -d postgres                  # or: up -d (all default services)
docker compose --profile api up --build -d api # optional API container

# 4. Validate the resolved topology without starting anything.
$env:ADR_PG_PASSWORD='<locally-generated>'; $env:ADR_MINIO_PASSWORD='<locally-generated>'
docker compose config                          # must exit 0

# 5. Forward migrations are applied transactionally on first repository use
#    (persistence/migrations.py::migrate), so no separate migrate step is needed.

# 6. Smoke-test the API from the host.
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
curl -H "Authorization: Bearer $env:DEEP_RESEARCH_CONTROL_TOKEN" \
     http://127.0.0.1:8000/version

# 7. Tear down without deleting named volumes (data is preserved).
docker compose --profile api down
```

## 4. Validation record (executed in this implementation batch)

- `docker compose config` with locally generated placeholder passwords: **pass**
  (see audit report for the exact command and exit status).
- Static topology contract tests: `tests/unit/test_deployment_architecture.py`
  assert loopback publishing, profile gating, pinned images, non-root runtime,
  healthcheck and the P7-02 hardening fields.
- A full `docker build` requires PyPI access because `pip install .` resolves
  dependencies; it is therefore **not** claimed as an offline validation here.
  The layering and non-root runtime are verified by source assertions instead.

## 5. Known limitations (honest, not blockers)

- The base image `python:3.13-slim` is tag-pinned but not digest-pinned, while
  Compose third-party images are digest-pinned. World-reproducible builds would
  require pinning the base digest and using `uv.lock` inside the image; that is
  a deliberate follow-up, not silently assumed here.
- Compose is a loopback/local-development topology. Fronting it with a reverse
  proxy, TLS and external secret management is an operator responsibility.
- PostgreSQL is single-writer; `docs/SCALE.md` records the tested two-worker
  topology and its constraints.
- `/ready` reports dependency configuration state without changing its public
  contract, so an operator cannot rely on it as a liveness-only signal.
