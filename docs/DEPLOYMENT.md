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

The image (`Dockerfile`) uses a digest-pinned `python:3.13-slim` base, installs
the project from the checked-in `uv.lock` with pinned `uv`, runs as non-root
`appuser` (uid 10001), and has a `/health` Docker HEALTHCHECK. `.dockerignore`
excludes source control, virtualenvs, caches, tests, docs, local secrets and
runtime artifacts. `api` additionally sets `no-new-privileges`, drops all Linux
capabilities and caps processes at 256 (P7-02).

## 2. Prerequisites

- Python 3.11–3.13, Docker Engine 29+ with Compose v5+, and Git.
- Locally generated values for `ADR_PG_PASSWORD` and `ADR_MINIO_PASSWORD`
  (`ADR_NEO4J_PASSWORD` only with `--profile graph`). Never commit them.
- `DEEP_RESEARCH_CONTROL_TOKEN` with **at least 16 characters** for the API;
  research requests fail closed without it.
- No network credentials are needed for offline runtime. The image build does
  require package-index access to resolve `uv.lock`; in a fully air-gapped
  environment pre-populate a wheel cache or mirror before building.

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

## 4. Validation record (executed 2026-11-22)

- `docker compose config` with locally generated placeholder passwords: **pass**.
- Static topology contract tests (`tests/unit/test_deployment_architecture.py`):
  loopback publishing, profile gating, pinned images, non-root runtime,
  healthcheck and the P7-02 hardening fields all pass.
- **Image build: PASS.** Source commit `85041af765920dcf07fde48d99bb8b380485c08d`.
  Exact command:
  `docker build --tag agentic-deep-research:main-85041af --label org.opencontainers.image.revision=85041af765920dcf07fde48d99bb8b380485c08d --label org.opencontainers.image.source=https://github.com/LeelaissakAttota/agentic-deep-research --label org.opencontainers.image.version=85041af --label org.opencontainers.image.title="Agentic Deep Research" --label org.opencontainers.image.description="Reproducible API image built from uv.lock" .`
  Exit code **0**. Image ID / manifest digest
  `sha256:5af5e12ffc1d96639d955b5cd56230606d51cfb3526f42af5cea53e3db3e5d77`;
  created `2026-11-22T09:40:38Z`; size **466,452,390 bytes**. Runtime user
  `appuser` (uid 10001), exposed port `8000/tcp`, source-commit label verified.
  Only build warning: pip-as-root during dependency installation (expected in a
  single build stage; the runtime user is non-root).
- **Runtime smoke: PASS.** Temporary container `adr-docker-smoke` published on
  `127.0.0.1:18080`; `GET /health` → `200 {"status":"ok"}`, `GET /ready` → `200
  {"status":"ready"}`, `GET /version` → `200`; Docker HEALTHCHECK reached
  `healthy`; `docker exec id` → `uid=10001(appuser)`; uvicorn logs showed clean
  startup with no errors. The temporary container was stopped and removed; the
  pre-existing `adr-test-postgres` container was untouched.

## 5. Known limitations (honest, not blockers)

- The image build requires package-index access; reproducibility comes from the
  digest-pinned base and `uv.lock`, not from an offline build. A mirror or wheel
  cache is required for air-gapped builds.
- Scans were executed (see §6). The Critical build-tool issue found in the first
  image was fixed by a rebuild, but High OS-package findings remain unresolved;
  the image is **not** claimed to be vulnerability-free.
- No physical-cluster PostgreSQL restore has been validated; the separately
  documented logical disposable-database round-trip is not a physical restore.
- Compose is a loopback/local-development topology. Fronting it with a reverse
  proxy, TLS and external secret management is an operator responsibility.
- PostgreSQL is single-writer; `docs/SCALE.md` records the tested two-worker
  topology and its constraints.
- `/ready` reports dependency configuration state without changing its public
  contract, so an operator cannot rely on it as a liveness-only signal.

## 6. Security scan evidence (executed 2026-11-22)

- `pip-audit` 2.10.1 scanned the 32 locked runtime dependencies exported from
  `uv.lock` (dev excluded, transitive included): **0 known vulnerabilities** in
  both the initial and final scans.
- The initial image `agentic-deep-research:main-85041af`
  (`sha256:5af5e12f…`) had one Critical finding: `uv 0.11.33`,
  `GHSA-hq85-5cpj-mr62` (fixed in 0.13.4). The Dockerfile pin was raised to
  `uv==0.13.4` with no lockfile change; `uv lock --check` passed.
- One controlled rebuild produced `agentic-deep-research:main-85041af-secfix1`,
  image ID / digest
  `sha256:cb83619c5562731e18db22446ce953fda4a9b54487b486d6e0b9f5d5cc9fa61e`
  (443,518,452 bytes, created `2026-11-22T10:12:41Z`). Health smoke on the
  rebuilt image returned `200 {"status":"ok"}` as uid 10001.
- Final scans (Trivy 0.76.2, Docker Scout CLI 1.25.0): **0 Critical** in both.
  Trivy still reports 56 High, 105 Medium, 88 Low and 7 Unknown; Docker Scout
  reports 109 total findings. The remaining High findings are overwhelmingly
  Debian OS packages without a fixed version in the pinned base; Trivy's
  Python-package findings for setuptools/msgpack/urllib3 2.7.0 are not present
  in the final runtime filesystem (the venv has urllib3 2.8.0, the fixed
  version). Full evidence and triage: `internal-docs/security-scans/README.md`.

## 7. Master-task rebuild and rescan (2026-11-22, commit `f3fa547`)

- Full `docker build ... .` (not merely `--check`) completed with exit 0. New image
  `agentic-deep-research:master-f3fa547`, image ID / manifest digest
  `sha256:b5f29934a1e4c3a7361d3941700bc49faa502df7422f09fb7c52e16f98e85d43`,
  443,513,536 bytes, created `2026-11-22T13:19:38Z`, runtime user `appuser`
  (uid 10001), CMD `/app/.venv/bin/uvicorn ... --host 0.0.0.0 --port 8000`.
  The base remains digest-pinned to the current upstream `python:3.13-slim`
  index digest. Image content inspection found no `.env`, database, log or
  local evidence files under `/app` (only `.venv`, `LICENSE`, `README.md`,
  `build`, `pyproject.toml`, `src`, `uv.lock`).
- Isolated runtime validation on `127.0.0.1:18082` in offline mode with a dummy
  token: container reached `healthy`; `/health` → 200 `{"status":"ok"}`,
  `/ready` → 200 `{"status":"ready"}`, `/version` → 200 with app name/version/
  environment; `docker stop` returned 0 and container exit code was 0. `/ready`
  still returns 200 when PostgreSQL is unconfigured (known limitation, logged).
- Fresh scans: pip-audit 2.10.1 over 32 locked runtime dependencies → **0 known
  vulnerabilities**. Trivy 0.76.2 with a freshly downloaded DB → **0 Critical,
  56 High, 105 Medium, 88 Low, 7 Unknown**. No finding was fixed in this pass:
  no application dependency, lockfile, Dockerfile or base-image change was made.
- Triage of all 56 High findings:
  - **51 Debian OS-package findings (22 packages) — NO FIX AVAILABLE.**
    `apt-cache policy` inside the image showed Candidate == Installed for all 22
    packages, and `docker buildx imagetools inspect python:3.13-slim` showed the
    pinned digest is still the current upstream digest. No official patched
    package is available.
  - **5 Python build-layer findings (setuptools 70.3.0; msgpack 1.1.2 ×2;
    urllib3 2.7.0 ×2) — NOT AFFECTED at runtime.** The application venv contains
    only urllib3 2.8.0 (the fixed version); no setuptools/msgpack dist-info
    exists in the final filesystem, and the older copies live only under pip's
    vendored `pip/_vendor` tree, which the application does not import.
  - No finding was suppressed to improve the score. The image is **not** claimed
    to be vulnerability-free.
