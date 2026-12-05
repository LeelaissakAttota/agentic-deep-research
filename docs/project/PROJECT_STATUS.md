# Project Status

Scope revision — U-5 APPROVED 2026-12-04. Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate
migration (0007) that needs its own approval and is not applied. PostgreSQL remains
the only supported database.

Base: `6107502b6a4d7ccceb14663c90e7517bceb4a66c` (main, PR #38, merged 2026-12-04).
Updated: 2026-12-05.

## Summary

- Core research workflow, PostgreSQL/pgvector persistence (exact retrieval), RAG grounding/citations, media security, auth/secrets, Docker, and tests are implemented and verified.
- PR #38 (`adr-interview-demo`, merged 2026-12-04) delivered the U-5 scope removal, security hardening (F-01/F-02/F-04/F-09), the core engine, RAG+KG, cost tracking, the demo stack, migrations 0003–0006c, and CI security evidence.
- Native OpenAI/Anthropic/Gemini adapters (F1–F3) are implemented with mocked tests; live provider calls remain opt-in and unverified.
- F4 consumer subscriptions remain documented as unsupported (no official path; no session scraping).
- F7 core tenant-security code is committed on main: tenant models, RLS with a
  restricted application role (F-01/F-02), and the F-04/F-09 fixes. F-03 route-level
  RBAC wiring and F-05 security-event audit logging are PARTIAL — in progress
  (WP-B / WP-A), not yet on `main`. Features 13/14/17/18 are removed (U-5);
  enterprise-only code is removed; core tenant-security code is kept.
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
- pgvector: exact cosine, recall@k 1.0 (200×32 benchmark; no HNSW).

## Deferred / blocked

F5 HNSW, F6 NAS adapter, F8 real-engine media completion, live paid-LLM verification,
automatic release enforcement, migration 0007 (drop unused enterprise tables; backup +
owner approval required). (F9 public SaaS deployment and live OIDC verification are
removed: U-5, Features 13 and 14.)

See `CAPABILITY_MATRIX.md`, `NINE_FEATURE_CAPABILITY_MATRIX.md`, `IMPLEMENTATION_GAP_PLAN.md`, `KNOWN_LIMITATIONS.md`, `FINAL_VALIDATION_REPORT.md`, and the three A-11/A-07 review and remediation reports.
