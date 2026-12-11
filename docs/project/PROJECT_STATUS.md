# Project Status

Scope revision — U-5 APPROVED 2026-12-04. Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. OIDC, public SaaS, and the extra permissions `member.manage`, `tenant.admin`, `tenant.owner`, and `audit.read` are out of scope. Retained self-hosted controls include tenant context and isolation, PostgreSQL RLS with a restricted application role, supported RBAC roles, security-event audit logging, tenant-bound tokens, run ownership, and their tests. The old organizations, invitations, and tenant job tables remain in historical migrations; dropping those unused tables is deferred indefinitely by owner decision (2026-12-11), is not planned, and is not needed for the demo. PostgreSQL remains the only supported database.

Base: `6babe18` (`origin/main`, verified 2026-12-11; includes PR #83).
Updated: 2026-12-11.

## Summary

- Core research workflow, PostgreSQL/pgvector persistence (exact retrieval), RAG grounding/citations, media security, auth/secrets, Docker, and tests are implemented and verified.
- PR #38 (`adr-interview-demo`, merged 2026-12-04) delivered the U-5 scope removal, security hardening (F-01/F-02/F-04/F-09), the core engine, RAG+KG, cost tracking, the demo stack, migrations 0003–0006c, and CI security evidence.
- Native OpenAI/Anthropic/Gemini adapters (F1–F3) are implemented with mocked tests; live provider calls remain opt-in and unverified.
- F4 consumer subscriptions remain documented as unsupported (no official path; no session scraping).
- Tenant-scoped control routes, RBAC, security-event audit logging, and auxiliary-store RLS are implemented on main (PR #83 / #80). Evidence: `tests/unit/test_step2_rbac_routes.py`, `tests/unit/test_p05_audit_events.py`, `tests/unit/test_p2_sec05_control_tenant.py`, and `tests/unit/test_aux_store_no_runtime_ddl.py`.
- HNSW is implemented as the partial 256-dimension index in `alembic/versions/0007_hnsw_rag_embedding.py`; see `tests/integration/test_hnsw_index.py` and FV-04 below. Revision 0007 is not an enterprise-table drop.
- Migration `0008_aux_tenant_scope`: **APPLIED to the self-hosted database on 2026-12-11** (single attempt, exit 0). Upgrade procedure for existing installs with legacy schemas: `docs/MIGRATIONS.md`.
- A-08 fresh Trivy baseline (2026-12-02): 0 Critical / 53 High (13 unique advisories, no available fix) — unresolved High findings block release; no blanket suppression authorized.
- No delivery actions (commit/push/PR/merge/deploy/release) performed.

## A-11 + A-07 Final Acceptance

Reference: `docs/project/A11_A07_FINAL_INDEPENDENT_REREVIEW.md`

### A-11 — ACCEPTED

- A-11 Security Gate: **ACCEPTED**.
- A11-F1: PASS · A11-F2: PASS · A11-F3: PASS · A11-F4: PASS · A11-F6: PASS.
- A11-F5 Automatic Release Enforcement: **NEEDS MORE EVIDENCE**. A manual release pre-flight exists; **automatic release enforcement is NOT IMPLEMENTED** (no release workflow exists). Do not describe the project as having automatic release enforcement.
- Security acceptance: PASS. Release-enforcement acceptance: NEEDS MORE EVIDENCE.

### A-07 — ACCEPTED

- A-07 Implementation: **ACCEPTED**.
- A-07 CI Coverage: **ACCEPTED WITH LIMITATIONS**.
- Twelve optional extras are covered; required package assertions fail when dependencies are missing; `ADR_REQUIRE_PG=1` PostgreSQL enforcement preserved; no SQLite permitted (no SQLite in `src/`).
- Python 3.11, 3.12 and 3.13 are CI-verified (quality run `47402917665` on `main`);
  native-wheel compatibility for optional extras is separate and not claimed.

### Combined

**A-11 + A-07: ACCEPTED WITH LIMITATIONS.**

Preserved limitations:
1. Automatic release enforcement remains pending (no release workflow).
2. Python 3.13 native-wheel compatibility for optional extras is separate from the
   CI matrix and is not claimed.
3. The full test suite was **not** rerun during the final independent review. The
   2139 passed / 9 skipped result is **historical evidence**, not a newly executed
   result. Current counts: see `README.md` (dated rows) and the GitHub Actions
   `quality` workflow on `main`; this document does not hardcode a number.
4. PR #38 landed after the review; it has not been re-accepted by that review.
5. The final review independently verified **45 targeted tests** and source-level
   security probes (exit 0).

## Key metrics (historical / dated)

- Full suite (reported 2026-12-02, not re-executed in final review): 2139 passed,
  9 skipped (historical). Current count: see `README.md` / CI.
- Final independent review: 45 targeted tests passed; source probes confirmed F1–F4/F6.
- Ruff: clean. MyPy: 205 source files, no issues.
- pgvector: exact cosine, recall@k 1.0 (200×32 benchmark); partial HNSW is implemented (FV-04).

## Deferred / blocked

F6 NAS adapter, F8 real-engine media completion, live paid-LLM verification, and
automatic release enforcement remain deferred or unverified. Dropping unused
enterprise tables is deferred indefinitely by owner decision (2026-12-11) and is
not planned; it is not required for the demo. Public SaaS and OIDC remain removed
from scope under U-5.

See `CAPABILITY_MATRIX.md`, `NINE_FEATURE_CAPABILITY_MATRIX.md`, `IMPLEMENTATION_GAP_PLAN.md`, `KNOWN_LIMITATIONS.md`, `FINAL_VALIDATION_REPORT.md`, and the three A-11/A-07 review and remediation reports.

## FV18 portfolio acceptance — ACCEPTED (2026-12-11)

End-to-end demo on a clean Linux host at commit 61a43bd: PostgreSQL 16 + pgvector, roles provisioned as in CI (adr_migrator owner, restricted adr_app runtime), migrations to 0008, offline mock provider only. All 6 steps passed: precheck, API health/ready, dashboard, research run as tenant B, tenant isolation (tenant A cannot see tenant B data), clean stop. Demo report text was synthetic (offline). Recording kept privately, not in the repo.

Scheduled research merged 2026-12-11 (PR #92 backend + migration 0009; PR #91 dashboard). Migration 0009 on the self-hosted DB: pending.

## Next step

None required. Optional items (live provider, real OCR/media tests, enterprise profile, release workflow) remain DEFERRED by owner decision; no production/SaaS release is claimed.
