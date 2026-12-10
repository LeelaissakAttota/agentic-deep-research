# Technical Validation Report — Agentic Deep Research

**Document status:** historical consolidation of Phases 0–3 validation evidence.
Current counts and status are in the [README.md test results table](../README.md)
and in §16 below; earlier sections remain dated historical evidence.

**Prepared:** 2026-11-22 · **Current-status addendum:** 2026-11-28

**Repository:** `LeelaissakAttota/agentic-deep-research`

**Commit under validation:** `85041af765920dcf07fde48d99bb8b380485c08d` (`main`,
historical); current `main` is `4196373` (see §16).

**Scope:** evidence consolidation only. No test, build, scan or restore was repeated during this phase.

---

## 1. Executive Summary

The application has a strong, independently verified offline test baseline and a
reproducible container build with a successful runtime smoke test. A genuine
cross-instance PostgreSQL restore using real `pg_dump` and `pg_restore` has been
executed against two disposable PostgreSQL 16.15 instances. The one Critical
vulnerability found in the first image (a build-tool `uv` CVE) was remediated and
the image rebuilt; both final scanners report zero Critical findings.

Important limits remain and must be stated plainly:

- The final container image still has **High-severity Debian OS-package findings**
  with no complete safe remediation available; the image is **not** claimed to be
  vulnerability-free.
- Automated dependency-audit CI is opt-in and was skipped; Dependabot alerts and
  GitHub code scanning are not enabled.
- The full suite was **not** rerun during Phases 1–4; the cited 1,674/58 result is
  earlier baseline evidence against the same application commit tree. For the current
  verified count see the README.md test results table and §16.
- PostgreSQL validation proves **cross-instance logical restore** only. Physical
  WAL recovery, point-in-time recovery (PITR), production disaster recovery, and
  auxiliary/vector/object-storage recovery were **not validated**.
- All locally retained scan and restore artifacts are under locally Git-ignored
  directories. They are **not published to GitHub**.

Overall: **the project is interview/demo-ready with explicitly disclosed security
and disaster-recovery limitations; it is not production-DR-ready.**

---

## 2. Project Environment

Only verified values are listed.

| Component | Verified value |
|---|---|
| OS | Windows 11 Home Single Language, build `10.0.26300` |
| Python (local venv) | 3.12.10 |
| Git remote | `origin` → `https://github.com/LeelaissakAttota/agentic-deep-research.git` |
| Branch / HEAD | `main` / `85041af765920dcf07fde48d99bb8b380485c08d` |
| GitHub evidence | PR #19 MERGED into `main` at `2026-11-22T09:26:52Z` |
| Docker CLI | 29.8.2, build `7fc2dff` |
| Docker Compose | v5.5.1 |
| Container base | `python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90` (Python 3.13.18-slim-trixie) |
| PostgreSQL | 16.15 (`Debian 16.15-1.pgdg12+2`) in disposable `pgvector/pgvector:0.8.7-pg16` containers |
| Scanner — dependencies | `pip-audit` 2.10.1 via `uvx` (live PyPI/OSV advisory query) |
| Scanner — image | Trivy 0.76.2 (`aquasec/trivy:latest`); Docker Scout CLI 1.25.0 |
| Lock tool | `uv` 0.11.33 originally, pinned to 0.13.4 in the final image build |

---

## 3. Validation Roadmap

| Phase | Scope | Status | Evidence |
|---|---|---|---|
| Phase 0 | Baseline repository, Git delivery, full offline/PostgreSQL suite, earlier feature tasks | VERIFIED (earlier evidence, not rerun in Phase 4) | `internal-docs/PROJECT_STATUS.md`, `internal-docs/TASKS.md`, PR #19, full-suite result 1,674 passed / 58 skipped |
| Phase 1 | Docker image build and runtime smoke | VERIFIED | `docs/DEPLOYMENT.md` §4, image IDs/digests below |
| Phase 2 | Python dependency and container image vulnerability scans | PARTIAL — Critical fixed, High OS findings unresolved | `internal-docs/security-scans/README.md`, reports in that directory |
| Phase 3 | Cross-instance PostgreSQL logical backup/restore | VERIFIED WITH LIMITATIONS | `docs/DATABASE_BACKUP_RECOVERY.md`, `internal-docs/backup-restore-evidence/` |
| Phase 4 | Consolidation of prior evidence | COMPLETE | This document |

---

## 4. Docker Build & Runtime Validation

### 4.1 Dockerfile improvements

| Improvement | Reason | Evidence |
|---|---|---|
| Digest-pinned `python:3.13-slim` base | Remove floating-tag build drift | `Dockerfile` |
| `uv==0.13.4` pinned; `uv sync --frozen --no-dev --no-editable` from `uv.lock` | Reproducible runtime dependencies instead of floating lower bounds | `Dockerfile`, build log |
| Non-root `appuser` (uid 10001) | Least-privilege runtime | `docker exec id` during smoke |
| `no-new-privileges`, `cap_drop: ALL`, `pids_limit: 256` on Compose `api` service | P7-02 runtime hardening | `docker-compose.yml`, `tests/unit/test_deployment_architecture.py` |
| `.dockerignore` excludes VCS, venv, caches, tests, docs, secrets, `data/`, `logs/`, `dashboard_runs/`, `*.log` | Reduce context and prevent local artifacts entering image | `.dockerignore` |
| Healthcheck against `/health`, uvicorn entry point on `0.0.0.0:8000` | Container liveness and host publish path | `Dockerfile`, smoke test |

### 4.2 Image identity

| Image | ID / digest | Created | Size |
|---|---|---|---|
| Initial | `sha256:5af5e12ffc1d96639d955b5cd56230606d51cfb3526f42af5cea53e3db3e5d77` | `2026-11-22T09:40:38Z` | 466,452,390 bytes |
| Final (security rebuild) | `sha256:cb83619c5562731e18db22446ce953fda4a9b54487b486d6e0b9f5d5cc9fa61e` | `2026-11-22T10:12:41Z` | 443,518,452 bytes |

Both images carried `org.opencontainers.image.revision=85041af765920dcf07fde48d99bb8b380485c08d`.
Only the initial build was used for `/health`, `/ready`, `/version` smoke; the
rebuilt image was smoke-tested on `/health` only.

### 4.3 Runtime smoke

- Temporary container published on `127.0.0.1:18080`.
- `GET /health` → `200 {"status":"ok"}`.
- `GET /ready` → `200 {"status":"ready"}`.
- `GET /version` → `200` with app metadata.
- Docker HEALTHCHECK reached `healthy`.
- `docker exec id` → `uid=10001(appuser)`.
- Uvicorn logs showed clean startup; no application errors.
- Temporary container removed; pre-existing `adr-test-postgres` untouched.

### 4.4 Docker checks and limitations

`docker compose config` exited 0 with locally generated placeholder passwords;
static deployment tests passed (9 passed, 3 skipped in the deployment-only run).
A full image build requires package-index access, so it is **not** an offline
validation. No Docker image build job exists in CI.

---

## 5. Security & Vulnerability Assessment

### 5.1 Scanners and freshness

| Scanner | Version | Advisory source / freshness |
|---|---|---|
| `pip-audit` | 2.10.1 | Live PyPI/OSV query, no local DB; initial `10:02:44Z`, final `10:13:13Z` |
| Trivy | 0.76.2 | `mirror.gcr.io/aquasec/trivy-db:2`, refreshed `10:04:15Z` and `10:15:27Z` |
| Docker Scout CLI | 1.25.0 | Backend DB timestamp not exposed by CLI |

### 5.2 Dependency scan

32 runtime dependencies exported from `uv.lock` (dev excluded, transitive
included). **Initial and final: 0 known vulnerabilities**, exit code 0. Evidence:
`internal-docs/security-scans/phase2_pip_audit.json` and
`phase2_pip_audit_final.json`.

### 5.3 Initial vs final image scans

| Severity | Initial Trivy | Final Trivy | Initial Scout | Final Scout |
|---|---:|---:|---:|---:|
| Critical | 1 | **0** | 1 | **0** |
| High | 56 | 56 | 16 | 14 |
| Medium | 107 | 105 | 25 | 22 |
| Low | 86 | 88 | 42 | 44 |
| Unknown / unspecified | 7 | 7 | 33 | 42 |
| Total | 257 | 256 | 117 | 109 |

Scout and Trivy use different advisory data and classification rules; their totals
are not directly comparable. Both agree that the Critical finding was removed.

### 5.4 Critical remediation

Critical finding: `uv 0.11.33`, `GHSA-hq85-5cpj-mr62` (improper certificate
validation, CVSS 9.1, fixed in `0.13.4`). The Dockerfile pin was raised to
`uv==0.13.4`; `uv lock --check` passed with that version; no application
dependency or `uv.lock` change was made; the image was rebuilt once.

### 5.5 Remaining findings and why no vulnerability-free claim is made

- Debian 13.7 OS findings remain (240 Trivy entries), including roughly 50 High
  findings without a fixed version. The pinned base digest is already the latest
  `python:3.13-slim` index digest; no newer base image was available.
- One High finding (`zlib1g`, CVE-2026-85091) has a fixed Debian version, but a
  single-package apt pin would not resolve the other unfixed High findings and
  would introduce a mutable apt dependency.
- Trivy reports `setuptools 70.3.0`, `msgpack 1.1.2` and `urllib3 2.7.0` from
  image layers. A full-rootfs search of the final image found no `setuptools` or
  `msgpack` dist-info and only `urllib3-2.8.0.dist-info` in `/app/.venv`; the
  runtime venv therefore contains the fixed urllib3 version. These are treated as
  non-applicable layer artifacts, not runtime vulnerabilities.
- Medium/Low rustls findings in the `uv` binary remain; no Critical/High runtime
  impact was established.
- GitGuardian passed on PR #19, but that is a secret check, **not** a container or
  dependency vulnerability scan.
- The optional `dependency-audit` CI job was skipped because
  `ADR_DEPENDENCY_AUDIT_ENABLED` is unset; Dependabot alerts and code scanning
  are not enabled on the repository.

---

## 6. PostgreSQL Cross-Instance Recovery Validation

### 6.1 Isolation architecture

| Item | Source | Destination |
|---|---|---|
| Container | `adr-restore-source-457b3adc` | `adr-restore-destination-457b3adc` |
| Container ID | `af6ec605a362…` | `debff4fcecb…` |
| PostgreSQL | 16.15 | 16.15 |
| Anonymous volume | `dd63d2d5c6ea…` | `53a0ec20f8f2…` |
| Loopback host port | 20333 | 31707 |
| Network | `adr-restore-net-457b3adc` (temporary private network) | same |

Separate container IDs, data volumes and ports prove instance separation.
Credentials were randomly generated for the task, passed only through
environment variables, and never printed or written to reports.

### 6.2 Executed workflow

1. Two `pgvector/pgvector:0.8.7-pg16` containers were created from the pinned
   digest, each with database `adr_phase3`.
2. Two representative `ResearchSessionSnapshot` records were seeded into the
   source via `ResearchSessionRepository`, including nested JSON
   `report_metadata` and typed agent messages.
3. `BackupPlan` + `run_dump` executed real
   `pg_dump --format=custom --no-owner --no-privileges` inside the source
   container via `docker exec -e PGPASSWORD <container> …`. Exit code **0**.
4. Backup artifact copied to the host and into the destination container:
   **3,977 bytes**, SHA-256
   `210f0a89c40c38745baef6d81620aa934f9a331793ddb7b0b6e6650b7dd996d4`.
5. `run_restore` executed real `pg_restore --clean --if-exists --no-owner
   --no-privileges` inside the destination container. Exit code **0**.

### 6.3 Integrity and validation

| Check | Result |
|---|---|
| `research_sessions` row counts | Source 2, destination 2 |
| `schema_metadata` version | 1 on both |
| Session IDs | Match exactly |
| Full serialized `ResearchSessionSnapshot` payloads | Match exactly via `model_dump(mode="json")` |
| Application model parsing | All restored payloads parsed via `ResearchSessionSnapshot` |
| Source unchanged after negative tests | Yes |
| Destination restored data unchanged after negative tests | Yes |

### 6.4 Negative tests

| Test | Result |
|---|---|
| Incompatible schema version 99 vs expected 1 | Rejected with `RestoreSchemaMismatch` |
| Corrupted archive restored into a third throwaway DB on destination | Rejected, exit 1: `pg_restore: error: input file does not appear to be a valid archive` |
| Credential scan of evidence files | No credentials found |

### 6.5 Cleanup and fix

All task-created containers, anonymous volumes and the temporary network were
removed. `adr-test-postgres` remained healthy and untouched. A Windows-to-POSIX
path defect in the command builders was fixed with `.as_posix()`; the final
cross-instance validation ran without a harness workaround.

### 6.6 What this does not prove

This is **cross-instance logical recovery** of the `research_sessions` aggregate
and `schema_metadata`. It is not:

- physical PostgreSQL cluster recovery;
- WAL restore or point-in-time recovery (PITR);
- production disaster recovery;
- validation of auxiliary hashed schemas, RAG/vector data or MinIO artifacts.

---

## 7. Code Changes

| File | Change | Reason | Validation |
|---|---|---|---|
| `Dockerfile` | Digest-pinned base, `uv.lock` install via pinned `uv`, uv bumped to 0.13.4, non-root user, healthcheck, uvicorn CMD | Reproducible, minimal, non-root build | Build exit 0; image IDs; smoke test; Trivy/Scout |
| `.dockerignore` | Exclude VCS, venv, caches, tests, docs, secrets, runtime artifacts | Keep build context clean | Build context size; static tests |
| `docker-compose.yml` | `no-new-privileges`, `cap_drop: ALL`, `pids_limit: 256` on `api` | Runtime hardening | `docker compose config`; deployment tests |
| `README.md` | Loopback-only `docker run` publish; full-suite result row | Accuracy and exposure safety | README guard test |
| `docs/DEPLOYMENT.md` | Build, smoke and scan evidence | Truthful deployment record | Document review |
| `docs/DATABASE_BACKUP_RECOVERY.md` | Logical, cross-instance and untested levels | Truthful recovery record | Evidence cross-check |
| `docs/EXTERNAL_CONNECTOR_ASSESSMENT.md` | "No new connector justified" decision | Avoid speculative integrations | Source audit |
| `internal-docs/TASKS.md`, `ROADMAP.md`, `PROJECT_STATUS.md` | Evidence-based status addenda | Task reconciliation | Git/docs review |
| `src/deep_research/persistence/backup.py` | `.as_posix()` for container file paths | Windows host → Linux container path correctness | 6 unit tests; real cross-instance restore |
| `tests/unit/test_backup_recovery.py` | POSIX-path regression test | Prevent recurrence | 6 passed |
| `internal-docs/security-scans/*` | Scan reports and triage | Local evidence retention | Secret scan; doc cross-check |
| `internal-docs/backup-restore-evidence/*` | Dump, JSON evidence, log | Local evidence retention | Secret scan; doc cross-check |

Note: `docker-compose.yml`, `README.md`, `docs/EXTERNAL_CONNECTOR_ASSESSMENT.md`,
`internal-docs/TASKS.md` and `internal-docs/ROADMAP.md` are already committed in
`main` as part of delivery commit `8b12fd7`. The currently uncommitted tracked
changes are `.dockerignore`, `Dockerfile`, `docs/DATABASE_BACKUP_RECOVERY.md`,
`docs/DEPLOYMENT.md`, `internal-docs/PROJECT_STATUS.md`,
`src/deep_research/persistence/backup.py` and
`tests/unit/test_backup_recovery.py`; this report is an additional untracked file.
The `internal-docs/security-scans/` and `internal-docs/backup-restore-evidence/`
directories are ignored by local `.git/info/exclude` and are **not published**.

---

## 8. Test Evidence

| Evidence type | Result | When |
|---|---|---|
| Full suite (historical baseline, disposable PostgreSQL 16.15) | **1,674 passed, 58 skipped, 0 failed** | Final integrated run 2026-11-22; not rerun in Phases 1–4 — see README test results table for the current count |
| Full suite (current, real PostgreSQL, `ADR_REQUIRE_PG=1`) | See [README.md test results table](../README.md) (latest dated row) | Rerun on `main` at `aaaf0e3`, 2026-11-28; count deliberately not duplicated here |
| Focused consolidated delivery batch | **109 passed** | Before Phase 1 |
| Deployment/static targeted tests (Phase 1/2) | **9 passed, 3 skipped** | Phases 1/2 |
| Backup/recovery unit tests | **6 passed** | Phase 3 |
| Ruff | All checks passed | Phases 1–3 |
| MyPy strict `src` | No issues (173 source files earlier; 1 changed file in Phase 3) | Phases 1–3 |
| `git diff --check` | Exit 0 | Each phase |
| `docker compose config` | Exit 0 with placeholder passwords | Phase 1/2 |
| Docker image build | Exit 0 twice (initial and security rebuild) | Phase 1/2 |
| Docker smoke | `/health` 200; `/ready` 200; `/version` 200; healthcheck healthy | Phase 1 |
| pip-audit dependency scan | 0 vulnerabilities, exit 0 (twice) | Phase 2 |
| Trivy / Docker Scout | Critical 1 → 0; High unresolved | Phase 2 |
| Cross-instance restore | Dump exit 0; restore exit 0; data and schema match | Phase 3 |

**Not rerun in Phase 4:** full suite, Docker build, vulnerability scans,
cross-instance restore. No claim is made that they were rerun during this phase.

---

## 9. Security Controls

### Verified

- Non-root runtime user `appuser` (uid 10001) in the image.
- Digest-pinned base image; runtime dependencies installed from `uv.lock`.
- Pinned `uv` build tool, upgraded from vulnerable 0.11.33 to 0.13.4.
- Credential-free `pg_dump`/`pg_restore` argv and results; password passed only
  through process environment.
- Loopback-only published ports for temporary containers and Compose `api`.
- Random temporary credentials and isolated private network for restore tests.
- `BackupPlan` production guard rejects non-loopback targets unless explicitly
  authorised.
- GitGuardian secret check passed on PR #19.
- Scan and restore evidence files contain no tokens, API keys or private data.

### Not verified

- Image is vulnerability-free (High OS findings remain).
- CI-based image build, image scanning, or dependency scanning.
- Dependabot alerts / GitHub code scanning.
- Production secret management, TLS termination, reverse-proxy admission control.
- WAF/rate limiting beyond the application's own API limits.
- Physical cluster recovery, WAL/PITR, production disaster recovery.
- Auxiliary hashed schemas, RAG/vector data and object storage recovery.

---

## 10. Limitations and Outstanding Risks

1. **High-severity OS vulnerabilities** remain in the final image; no complete
   safe fix was available from the pinned base image.
2. **Medium/Low/Unknown findings** remain in both scanners' reports; some are
   layer-history artifacts but are retained in the reports rather than suppressed.
3. **No automated CI security coverage**: `dependency-audit` is opt-in/skipped;
   Dependabot and code scanning are disabled; no image scan job exists.
4. **Full suite not rerun in Phase 4** — the 1,674/58 result is the earlier integrated run
   evidence (2026-11-22), although the application commit tree was unchanged at that time.
5. **Auxiliary storage recovery untested** — only `research_sessions` and
   `schema_metadata` were restored and compared.
6. **No physical backup / WAL / PITR validation** and no production DR evidence.
7. **Local evidence not published** — scan and restore artifacts are in
   locally ignored directories.
8. **Build requires package-index access**; air-gapped builds need a mirror or
   wheel cache.
9. **Compose is a loopback local-development topology**; external exposure, TLS
   and secret management are operator responsibilities.

---

## 11. Reproducibility

Commands below use placeholders and contain no credentials.

### Docker build and smoke
```bash
docker build --tag agentic-deep-research:main-85041af \
  --label org.opencontainers.image.revision=85041af765920dcf07fde48d99bb8b380485c08d \
  --label org.opencontainers.image.source=https://github.com/LeelaissakAttota/agentic-deep-research \
  --label org.opencontainers.image.version=85041af \
  .

docker run -d --name <temp-container> \
  --publish 127.0.0.1:18080:8000 \
  --env DEEP_RESEARCH_RESEARCH_MODE=offline \
  agentic-deep-research:main-85041af

curl http://127.0.0.1:18080/health
curl http://127.0.0.1:18080/ready
curl http://127.0.0.1:18080/version
docker exec <temp-container> id
docker stop <temp-container> && docker rm <temp-container>
```

### Dependency scan
```bash
uv export --frozen --no-dev --no-emit-project --no-hashes \
  --format requirements-txt -o <temp>/requirements.txt
uvx pip-audit -r <temp>/requirements.txt --format json \
  --output <temp>/pip_audit.json
```

### Image scan
```bash
docker save <image> -o <temp>/image.tar
docker run --rm --entrypoint sh -v <temp>:/out aquasec/trivy:latest \
  -c 'trivy image --input /out/image.tar --format json --output /out/trivy.json'
docker scout cves <image> --format markdown --output <temp>/scout.md
```

### Cross-instance logical restore (high level)
```bash
# Create two disposable PG16 containers with separate volumes and random passwords.
# Seed sessions via ResearchSessionRepository using ADR_DATABASE_URL=<source URL>.
# Build BackupPlan(command_prefix=('docker','exec','-e','PGPASSWORD','<source-container>'))
#   and call run_dump(); copy the dump to the destination container.
# Build a destination BackupPlan and call run_restore(); compare counts, schema
# version and ResearchSessionSnapshot payloads with the application models.
# Remove only the containers, volumes and network created for this test.
```

Full implementation-level commands and results are in
`docs/DATABASE_BACKUP_RECOVERY.md` and `internal-docs/backup-restore-evidence/`.

### Targeted checks
```bash
.venv/Scripts/python.exe -m pytest -q tests/unit/test_backup_recovery.py
.venv/Scripts/python.exe -m ruff check src tests
.venv/Scripts/python.exe -m mypy src
git diff --check
```

---

## 12. Final Readiness Assessment

| Area | Assessment |
|---|---|
| Application validation | **Ready with earlier-evidence caveat (Phase 4 snapshot)** — full suite passed against that tree; focused tests passed. For the current rerun see §16 and the README test results table |
| Docker readiness | **Build/smoke verified, security-limited** — reproducible build and healthy runtime, but High OS findings unresolved |
| Security posture | **Partial** — no Critical findings, but High OS findings, no CI scanning, and Disabled Dependabot/code scanning |
| PostgreSQL logical recovery | **Verified** — real cross-instance `pg_dump`/`pg_restore` with exact data/schema comparison |
| Production deployment readiness | **Not ready** — OS vulnerabilities, loopback topology, no image build/scan CI, external secret/TLS controls unverified |
| Disaster recovery readiness | **Not ready** — no physical/PITR validation, auxiliary stores untested |
| Interview/demo readiness | **Ready with disclosed caveats** — strong reproducible evidence and honest limitation register |

These assessments are deliberately separate; none of them should be collapsed
into a single "all green" statement.

---

## 13. Evidence Index

| Claim | Supporting evidence | Location / status |
|---|---|---|
| Repository baseline and delivery | PR #19 MERGED, commit `8b12fd7`, merge `85041af`, CI jobs | GitHub; local Git history |
| Full suite 1,674 passed / 58 skipped (historical, 2026-11-22) | Final integrated run on disposable PostgreSQL 16.15; not rerun in Phases 1–4 | `internal-docs/PROJECT_STATUS.md`; current count in README test results table / §16 |
| Docker build, image IDs, smoke | Build/smoke record | `docs/DEPLOYMENT.md` §4 |
| Deployment topology tests | Static tests | `tests/unit/test_deployment_architecture.py`, `tests/unit/test_scale_ops.py` |
| Dependency scan 0 findings | pip-audit JSON reports | `internal-docs/security-scans/phase2_pip_audit*.json` (local-only) |
| Image scan initial/final, Critical fix | Trivy JSON, Docker Scout Markdown, triage | `internal-docs/security-scans/` (local-only) |
| Cross-instance restore | Evidence JSON, dump, validation log | `internal-docs/backup-restore-evidence/` (local-only) |
| Backup/restore implementation and fix | Source and regression test | `src/deep_research/persistence/backup.py`, `tests/unit/test_backup_recovery.py` |
| Recovery scope and limitations | Runbook | `docs/DATABASE_BACKUP_RECOVERY.md` |
| Consolidated task status | Status/tracker documents | `internal-docs/PROJECT_STATUS.md`, `TASKS.md`, `ROADMAP.md` |

Local-only evidence directories are ignored by local Git configuration and are
**not** represented as published GitHub artifacts.

## 14. Master-task verification addendum (2026-11-22, commit `f3fa547`)

| Check | Verified result |
|---|---|
| Full Docker build | PASS — image `sha256:b5f29934a1e4c3a7361d3941700bc49faa502df7422f09fb7c52e16f98e85d43`, 443,513,536 bytes; base digest unchanged and still current upstream |
| Container runtime | PASS — healthy; `/health`, `/ready`, `/version` all HTTP 200; graceful stop exit code 0 |
| pip-audit 2.10.1 (32 locked runtime dependencies) | 0 vulnerabilities |
| Trivy 0.76.2 (fresh DB) | 0 Critical / 56 High / 105 Medium / 88 Low / 7 Unknown |
| 56 High triage | 51 NO FIX AVAILABLE (22 Debian packages, apt Candidate == Installed, base digest current); 5 NOT AFFECTED (Python build-layer artifacts absent from the runtime venv) |
| Authoritative test run (disposable PostgreSQL 16.15, 2026-11-22) | 1674 passed, 58 skipped (1732 collected) — historical |
| README test counts (2026-11-22) | Corrected then to 1732/1674/58; prior runs retained as labelled historical rows. Current counts: README test results table |
| GitHub visibility | PUBLIC (`gh repo view`); repository is publicly browsable |
| Local-only files | 5,659 ignored files preserved; no deletion, move or upload |

Raw Trivy/pip-audit reports and personal-path-bearing evidence remain local-only
under `internal-docs/security-scans/` and `internal-docs/backup-restore-evidence/`.
No commit or push was performed for this addendum.

## 15. Final implementation closeout addendum (2026-11-22)

| Check | Verified result |
|---|---|
| Full test suite (all P5–P8 tasks implemented, 2026-11-22) | **1732 collected, 1674 passed, 58 skipped, 0 failed** on a disposable PostgreSQL 16.15 container — historical; current count in README table |
| Ruff | All checks passed |
| MyPy strict `src` | Success — 178 source files, both default and `--platform win32` |
| `git diff --check` | Clean |
| P5–P8 task register | All 28 authoritative IDs IMPLEMENTED AND TESTED (see `internal-docs/TASKS.md`) |
| Container alternatives | Optional distroless image (archived, unsupported) evaluated: 2 Critical / 119 High vs default slim 0 Critical / 56 High — **not adopted**; default image unchanged |
| PITR | Opt-in WAL/PITR helper + mock-only tests; live WAL replay remains an operator procedure, not a validated claim |
| Security additions | Scoped API tokens, cooperative run cancellation, opt-in hard cost cap, search reliability and provider fallback/isolation layers — all opt-in and covered by focused offline tests |

No live provider, paid API, credential or external network call was used in mandatory validation. Residual limitations are documented rather than claimed as closed: 56 High container findings have no upstream fix on the pinned current base image, live WAL replay is operator-only, and the new safety/quality layers are opt-in.

---

## 16. Current-status addendum (2026-11-28, `main` at `4196373`)

This addendum supersedes the counts and status labels in the dated sections above;
those sections remain historical evidence for Phases 0–3.

| Item | Current status |
|---|---|
| Authoritative test result | Latest dated row of the [README.md test results table](../README.md) — full suite rerun on `main` with real PostgreSQL and `ADR_REQUIRE_PG=1`. Exact counts are intentionally not duplicated here. |
| Quality gates | `ruff check .`, `mypy src` and the full PG-gated pytest suite were run on 2026-11-28 at `aaaf0e3`; the merge to `4196373` passed the same CI gates. Result recorded in the README table (counts not duplicated here). |
| Merged since `85041af` | #20/#21 (file-DB trace and DB resilience clean-up), **#22** Tavily-first search with auditable provider provenance, **#23** H1 honest offline demo labelling + demo/live profile + M10 `agent_mode`, **#24** persistence error mapping/typed DB statuses + DB URL authority split, **#25** Alembic baseline migrations + grouped Dependabot updates, **#26** H5 fail-closed claim verification + engine disposal + 23505 confirmation, **#27** README/dashboard count pointers, **#30** M11 grounded RAG. |
| RAG (M11) | **Merged/done (PR #30)** on PostgreSQL + pgvector: Alembic revision `0002`, citation-preserving chunks and grounded context. `ADR_RAG_ENABLED` defaults to `false`; claims backed by retrieved chunks are still verified by the H5 claim verifier, never auto-marked verified. Configuration and recovery steps are in [docs/RAG.md](RAG.md). |
| Unchanged limitations | No production/PITR disaster-recovery claim, High OS findings remain in the image, CI image/dependency scanning is still opt-in, and the offline demo is synthetic. |

Do not quote a historical 1,674/58 or 1,732/1,674/58 figure as the current state.
