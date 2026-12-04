# Future Scope (proposed new file, NOT APPLIED)

> Status 2026-12-04: U-5 (removal of the features below from Future Scope) is **HOLD — NOT APPROVED** (Decision 027). Until the owner decides, all four features **remain in Future Scope**. Nothing here schedules or authorizes work.

| Feature | Meaning (owner mapping U-1) | Current scope status | Proposed (U-5, HOLD) | Notes |
|---|---|---|---|---|
| 13 | F9 public SaaS deployment + SaaS profile | Future Scope | remove (HOLD) | F9 gated on F7 in historical docs, see C9 |
| 14 | OIDC SSO + RBAC expansion | Future Scope | remove (HOLD) | Existing local RBAC (F-03 wiring) and OIDC structure checks are **not** removed. OIDC wording conflict, see U-5 package §2 |
| 17 | Audit & compliance expansion | Future Scope | remove (HOLD) | P0-5 security-event audit stays in P0 (U-3) |
| 18 | Organization-admin console | Future Scope | remove (HOLD) | `adr_tenants`/`adr_users` admin-only (D9) unchanged |

Kept regardless of U-5: tenant isolation (RLS, non-superuser role), tenant-bound tokens (U-4), RBAC enforcement on existing roles, security-event audit logging, cross-tenant isolation tests.
