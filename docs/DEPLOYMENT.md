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
| `neo4j` | `graph` | `127.0.0.1:${ADR_NEO4J_HTTP_PORT:-7474}:7474` | Optional GraphRAG | No |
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

## 8. Clean-environment rebuild validation (recorded digest as evidence)

The supported artifact is still the image built from the default `Dockerfile`.
Its recorded evidence anchor (unchanged by this pass) is:

| Field | Value |
| --- | --- |
| Tag | `agentic-deep-research:master-f3fa547` |
| Image ID / manifest digest | `sha256:b5f29934a1e4c3a7361d3941700bc49faa502df7422f09fb7c52e16f98e85d43` |
| Size / created | 443,513,536 bytes / `2026-11-22T13:19:38Z` |
| Source commit | `f3fa547` (see §7 for the full build/smoke/scan record) |

On 2026-11-22 the locally cached image was re-inspected and its ID **still
matched** the recorded digest above; `docker compose config -q` with locally
generated placeholder passwords exited **0**. No git write operation or clone
was performed in this pass.

Operator procedure to reproduce from a genuinely clean checkout (operator-run;
not executed here, so byte-for-byte equality is **not** claimed for a fresh
checkout):

```bash
# 1. Fresh checkout at the recorded revision, with no .venv, build/ or caches.
git clone <repo-url> adr-clean && cd adr-clean && git checkout f3fa547
# 2. Confirm the lockfile has not drifted.
uv lock --check
# 3. Rebuild with the same command, labels and base digest as §7.
docker build --tag agentic-deep-research:clean-rebuild \
  --label org.opencontainers.image.revision=f3fa547 .
# 4. Compare identity and re-smoke.
docker image inspect agentic-deep-research:clean-rebuild --format '{{.Id}}'
#    expected: sha256:b5f29934a1e4c3a7361d3941700bc49faa502df7422f09fb7c52e16f98e85d43
docker run --rm --publish 127.0.0.1:18084:8000 \
  --env DEEP_RESEARCH_CONTROL_TOKEN='<locally-generated>' \
  agentic-deep-research:clean-rebuild
curl http://127.0.0.1:18084/health   # 200 {"status":"ok"}
```

Acceptance for that operator run: `uv lock --check` passes, build exits 0, the
image ID equals the recorded digest, and `/health` returns 200 as uid 10001.
A differing digest must be investigated (base-image digest, lockfile or source
drift) rather than silently accepted.

## 9. Distroless alternative — archived, unsupported (built and smoked, NOT adopted)

`Dockerfile.distroless` was an **optional** alternative that must be selected
explicitly (`docker build --file Dockerfile.distroless ...`). It is now
**archived, unsupported** and moved to `docs/archive/Dockerfile.distroless`.
The default `Dockerfile` was left **unchanged**. This is a real, verified build,
not a proposal — but the verification result is that it is **worse** for CVEs,
so it is not recommended.

Deviation from the initially suggested recipe: `gcr.io/distroless/python3-debian12`
ships CPython **3.11.2** (verified by running `/usr/bin/python3 --version` in the
image). Copying a Python 3.13 venv would break its symlinks and compiled
wheels. The file therefore builds a flat, `uv.lock`-pinned dependency tree with
`python:3.11-slim-bookworm` and puts it on `PYTHONPATH` in the runtime stage.
Both stages are digest-pinned:

- build: `python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39`
- runtime: `gcr.io/distroless/python3-debian12:nonroot@sha256:7d1042ce588ab97019fe95c24ffca7bc5a82ccdac572511d5e09bda4435c89c5`

Executed 2026-11-22:

- **Build: PASS (exit 0).** Exact command:
  `docker build --file Dockerfile.distroless --tag agentic-deep-research:distroless-trial .`
  Image ID / manifest digest
  `sha256:8f4a3c05c64e7428852f448dbefda62cbbdd4e7577b8af9a2dccd23f2415961e`,
  179,459,102 bytes, created `2026-11-22T16:09:56Z`, `Config.User=65532:65532`,
  entrypoint `["/usr/bin/python3","-m","uvicorn"]`. No shell, apt or compiler
  in the runtime stage; healthcheck uses exec-form Python, not `curl`.
- **Runtime smoke: PASS.** Temporary container `adr-distroless-smoke` published
  on `127.0.0.1:18083`; Docker HEALTHCHECK reached `healthy`; `/health` → 200
  `{"status":"ok"}`, `/ready` → 200 `{"status":"ready"}`, `/version` → 200.
  Uvicorn logs showed clean startup. The container was stopped and removed;
  `adr-test-postgres` remained untouched and healthy.
- **Trivy scan (same cached Trivy image/DB, same session, same command for both
  images: `--severity CRITICAL,HIGH --scanners vuln`):**
  - default slim `agentic-deep-research:master-f3fa547`: **0 Critical, 56 High**
    (51 Debian OS + 5 build-layer Python findings; see §7).
  - distroless trial: **2 Critical, 119 High**. Criticals:
    `CVE-2025-7458` in Debian 12 package 3.40.1-2+deb12u2 (affected, no fixed
    version) and `CVE-2023-45853` in `zlib1g` 1:1.2.13.dfsg-1
    (`will_not_fix`). The High set is dominated by the older Debian 12 CPython
    3.11.2 runtime.

**Decision:** keep the default slim image as the supported build. Distroless is **archived, unsupported** (moved to `docs/archive/Dockerfile.distroless`); it remains only as a historical, documented experiment for operators who need a shell-free runtime, but it is **not** a security improvement here and must not be described as vulnerability-free. No finding was suppressed in either scan.

## 10. Risk acceptance for remaining findings (compensating controls)

The 56 High findings in the default image are **accepted with controls**, not
remediated: 51 Debian OS-package findings have no upstream fixed version in the
pinned base, and the 5 Python build-layer findings are not present in the final
runtime filesystem (§6–§7). Compensating controls actually in place:

- **Non-root runtime:** `appuser` uid 10001 (`Dockerfile`), 65532:65532 in the
  optional distroless file. No password/secret is baked into either image.
- **Least privilege:** Compose `api` sets `cap_drop: [ALL]` and
  `no-new-privileges:true`; `pids_limit: 256`; uvicorn binds an unprivileged
  container port.
- **Exposure:** all published ports bind `127.0.0.1`; no service is published on
  a public interface. Do not change that without a reverse proxy, TLS and
  external secret management.
- **Read-only rootfs where possible:** operators may add
  `read_only: true` plus a `tmpfs` for `/tmp` to the `api` service in
  `docker-compose.yml` for deployments that do not write under `/app`
  (verified by the runtime smoke tests, which wrote no application files).
  This is a documented option, not a claimed change to the tested topology.
- **Egress restriction:** the app runs `DEEP_RESEARCH_RESEARCH_MODE=offline` by
  default; live mode is opt-in. Restrict container egress to the required
  backends and the specific public APIs actually used; apply Docker network
  policies/firewall rules at the host.
- **Monitoring/review:** re-scan on every base-image or lockfile change
  (`pip-audit`, Trivy, Docker Scout) and review the recorded digests in §4/§7
  before promoting an image. This acceptance is time-bounded by the next base
  image or dependency refresh, not permanent.

This is a risk-acceptance entry, **not** a claim of zero vulnerabilities.

## 11. 2026-11-25 — base-image change and re-scan (new evidence)

Owner direction: change the base image and scan again. The supported `Dockerfile`
now uses digest-pinned `python:3.13-slim-trixie`
(`sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50`)
and removes build-time `pip`/`setuptools`/`wheel` after `uv sync --frozen --no-dev`,
so pip's vendored `urllib3`/`msgpack`/`setuptools` copies are not shipped.

- Build: `docker build --tag agentic-deep-research:trixie-scan2 .` — exit 0.
- Trivy 0.76.2 (fresh DB), `--scanners vuln --severity CRITICAL,HIGH`:
  **0 Critical, 53 High**. The remaining High findings are Debian OS packages
  without an upstream fix on the pinned trixie base; the earlier bookworm
  result was 0 Critical / 56 High and the rejected distroless trial was
  2 Critical / 119 High. No finding was suppressed.
- Smoke: a temporary container answered `/health` 200, `/ready` 200 and
  `/version` 200; `id -u` was `10001`; the container was removed afterwards.
- `docs/SECURITY_SCAN_SUMMARY.md` and the dashboard's honest status line now
  report **53 High**; the earlier 56 figure stays as labelled history in §10.

Risk acceptance above still applies to the 53 remaining High findings; the image
is not claimed to be vulnerability-free.
