# Implementation Authorization Readiness

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Date: 2026-12-01 · Branch: `adr-completion-integration` · Baseline: `e6d78cc`

## Verified findings
All 12 findings in `PHASE1_FINDINGS_AND_GAPS.md` verified against source. Two require additional specification (per-model capability discovery, async job contract).

## Unresolved blockers
- F7 security implementation (BLOCKER) — design specified but unimplemented; acceptable for Phase 1, must be resolved in Phase 3. (Status update: code now exists, uncommitted, pending independent review + owner acceptance.)
- (Resolved) Paid-usage policy decision — finalized as User/Organization-Controlled Provider Selection and Spending Policy.

## Required corrections
See `PHASE1_CORRECTION_CHECKLIST.md`. The two documentation corrections (per-model capability discovery, async job contract) are now complete. Paid-usage policy finalized.

## Feature-by-feature readiness

| Feature | Readiness | Notes |
|---|---|---|
| F1 OpenAI | Ready to plan | Needs paid-policy decision |
| F2 Anthropic | Ready to plan | Needs paid-policy decision |
| F3 Gemini | Ready to plan | Needs paid-policy decision |
| F4 Subscriptions | Ready to plan | Likely unsupported |
| F5 HNSW | Ready to plan | Needs benchmark evidence |
| F6 NAS | Ready to plan | Needs test strategy |
| F7 Multi-tenant | Ready to plan (gate) | Security-critical; existing code exists, uncommitted, pending independent review + owner acceptance; no expansion |
| F8 Multimodal | Ready to plan | Partially implemented |
| F9 SaaS | REMOVED (U-5, Feature 13) | — |

## F7 release-gating conditions
F7 cross-tenant isolation tests must pass (F9 removed, U-5) and remain release-blocking for any release. RLS + app-level auth + pool isolation must be verified.

## F9 prerequisites — REMOVED (U-5, Feature 13)

## Revised dependency order
Phase 2 (F1–F4) → Phase 3 (F7, preserve + remediate) → Phase 4 (F5/F6/F8) → Phase 6 (integration). Phase 5 (F9) removed (U-5).

## Final recommendation
**B. READY AFTER DOCUMENTATION CORRECTIONS.** The architecture is acceptable in principle. The two correction items (per-model capability discovery, async job contract) must be completed and reviewed before implementation begins. This document does not authorize implementation.
