# Production Readiness Assessment — ADR-FV-16

**Baseline:** `2ae6cbdb8d5f03616cbd40e3df4bd8dc175e88d5` (the task worktree also
carries local ADR-FV implementation changes; see the final completion report).
**Assessment date:** 2026-12-06. **Method:** source/config inspection plus the
existing measured artifacts in `docs/benchmarks/` and `docs/`. No live deployment
or production credential was used.

## 1. Verified controls

| Area | Evidence | Status |
|---|---|---|
| Production image, non-root | `Dockerfile:43-45` (`USER appuser`, uid 10001); `Dockerfile.distroless:33,47-48` (65532, **archived, unsupported**) | VERIFIED in source |
| Container hardening | `docker-compose.yml:111-115,134-136,157-159,174-176` (`no-new-privileges`, `cap_drop: ALL`, `pids_limit: 256`) | VERIFIED in source |
| Secrets / env configuration | `render.yaml:41-45` (`sync: false` for token and DB URL); `docker-compose.yml:19-25,120-125,163-165,181-188` interpolate env, never stored | VERIFIED in source |
| Alembic migrations (no runtime DDL) | `Dockerfile:31-34`; compose one-shot `migrate` service `:150-167`; CI `quality.yml:95-98,233-236`; `persistence/migrations.py` `ensure_schema_at_head` | VERIFIED. `REQUIRED_ALEMBIC_HEAD` updated to `0007_hnsw_rag_embedding` by this work package |
| Health / readiness | `api/main.py:537-543` (`/health`), `:546-569` (`/ready` 503 on DB failure); `render.yaml:20`; `Dockerfile:49-50` | VERIFIED in source; image smoke was previously executed (uid 10001, 200s) |
| Graceful shutdown | `api/main.py:490-518` (engine disposed once in `finally`) | VERIFIED |
| Structured logs | `observability/logging.py:7,35-42,45-82` (structlog JSON, redaction before render) | VERIFIED |
| Operational metrics | `observability/metrics.py`; opt-in bearer+loopback `/metrics` at `api/main.py:588-611`; no HTTP scrape on the control API | VERIFIED |
| Backup / restore (disposable scope) | `docs/DATABASE_BACKUP_RECOVERY.md:46-86`; `docs/BACKUP_RESTORE_EVIDENCE.md:9-60` — real cross-instance logical `pg_dump`/`pg_restore` and WAL/PITR replay on disposable PG16 containers | VERIFIED at disposable scope only |
| Tenant context in control API | ADDR-FV-01/02/03 fix in this work package: ASGI middleware binds verified tenant context and run ownership is checked | IMPLEMENTED + unit-verified (not production-exercised) |
| Restricted DB role | `alembic/versions/0006_p0_2_tenant_context_rls.py:84-85` (NOBYPASSRLS); runtime guard `persistence/migrations.py:124-147`; compose demo runtime sets it | VERIFIED; **opt-in** (`ADR_DB_REQUIRE_RESTRICTED_ROLE` defaults false) — must be true in production |

## 2. Limitations and blockers (do not claim production-ready without owner action)

1. **Container vulnerability findings:** 53 High base-OS findings with no upstream fix
   (`docs/A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT.md`, `SECURITY_SCAN_SUMMARY.md`).
   The `release-audit` job in `.github/workflows/quality.yml:256-290` deliberately
   fails. The distroless alternative (archived, unsupported) was worse (2 Critical / 119 High) and was rejected.
2. **No CI image-scan gate:** Trivy evidence is manual/documented, not enforced in CI
   (`docs/A11_DEPENDENCY_AUDIT_RELEASE_GATING_PROPOSAL.md:65`).
3. **Restore scope:** full-cluster physical restore remains an operator procedure and was
   not executed (`DATABASE_BACKUP_RECOVERY.md:80-86,145-153`). Only disposable logical
   restore and PITR are verified.
4. **Load evidence is a loopback smoke test**, not a capacity test: concurrency 10 and 50
   only, GET-only, no sustained load (`docs/benchmarks/LOAD_SMOKE.md`).
5. **Failure recovery evidence** is unit/integration-level; no chaos test kills a live API
   or worker mid-request (`tests/integration/test_failure_recovery.py`).
6. **Dependency exception policy incomplete:** the A11 proposal requires owner/reviewer/
   compensating controls and expiry fields that the current exceptions schema lacks
   (`docs/A11_...:28`).

## 3. Verdict

**PASS WITH LIMITATIONS for self-hosted, single-tenant or tenant-bound deployment on a
trusted network.** The application, migrations, security controls and deployment
artifacts are coherent and hardened. Start-up, health, secrets, non-root execution,
RLS, graceful shutdown and disposable backup/restore are evidenced. The following
remain owner decisions before a public production launch: accept/triage the 53 High
base-image findings, add an exception-backed Trivy gate, make the restricted-role guard
mandatory in deployment, and execute a full-cluster restore drill.

No live deployment was performed by this work package.
