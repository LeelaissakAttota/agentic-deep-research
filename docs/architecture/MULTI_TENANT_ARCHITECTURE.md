# Multi-Tenant Architecture (F7)

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

## 1. Current state (Phase 3 — EXISTS, UNCOMMITTED; pending independent review + owner acceptance)

Exists in code (uncommitted; not accepted/complete): tenant/user/membership/role/audit models + migration 0003 (tenant tables, tenant_id columns, RLS policies); TenantContext (contextvars); RBAC (Owner/Admin/Researcher/Viewer roles; permissions research.create/read/delete, tenant.read, provider.configure); audit service; tenant provisioning; tenant-aware RAG retrieval + artifact storage paths; cross-tenant unit + integration tests. Remaining: app-role (non-superuser) RLS enforcement under pooled connections, full tenant wiring into all APIs, audit log integration into services (P0-5, security events only).

## 2. Required design

### Tenant context
- Derived from authenticated identity + authorized membership (never from untrusted request headers).
- Propagated to DB transactions, background jobs, cache keys, storage paths, RAG filters.

### Data model
- `tenants`, `users`, `memberships` (user ↔ tenant with role). Organizations and invitations were removed (U-5).
- Tenant FK on all tenant-scoped tables; composite constraints.

### Row-Level Security
- Non-superuser application DB role.
- RLS policies on tenant-scoped tables; `FORCE RLS` where appropriate.
- Pooled connections must not retain prior tenant context (reset on checkout).

### Authorization (RBAC)
- Roles: Owner, Admin, Researcher, Viewer. Permissions: tenant.read, research.create, research.read, research.delete, provider.configure. Member-management, tenant-admin, tenant-owner and audit-read permissions were removed (U-5).
- Application-level checks in addition to RLS (defense in depth).

### Tenant-aware subsystems
- Storage paths: `tenant/<id>/...`.
- RAG/vector search: tenant filter in queries and pgvector.
- Cache keys: tenant-prefixed.
- Background jobs: tenant context serialized.
- Reports: tenant-scoped.

### Identity
- SSO (OIDC/SAML): removed (Feature 14, U-5). Not planned; no code.

### Audit & lifecycle
- Audit logs (who/what/when) — existing; P0-5 scope = security events only (authentication failures, authorization denials, permission violations, tenant-isolation violations, security-sensitive admin actions).
- Tenant export/deletion removed (Feature 17; helpers deleted from code). Compliance reporting, regulatory exports and compliance retention are out of scope.

## 3. Security non-negotiables
- No cross-tenant access via any API, query, vector search, file, job, cache, or report path.
- Do not rely on RLS alone.
- No tenant ID from untrusted headers.

## 4. Migration risks
- Large schema migration adding tenant columns/FKs.
- Backfill of existing single-tenant data into a default tenant is **not** done: it contradicts the approved NULL-tenant policy (see next bullet).
- **Approved NULL-tenant policy (quarantine):** existing rows whose `tenant_id` is NULL stay quarantined: they are invisible to every tenant under strict RLS, are never auto-assigned, never backfilled, and never mapped to any tenant (default or otherwise) arbitrarily. Only row counts are reported. Any future mapping of quarantined rows to a tenant requires an explicit, owner-approved policy, documented separately, before any data is touched.
- RLS rollout must not break existing tests (default tenant context in tests; test fixtures only — never a production assignment of existing rows).
- Connection pool context reset must be verified under concurrency.

## 5. API and cache behaviour under tenant binding (P0-1)

- A request authenticated with a tenant-bound token is marked tenant-bound for its
  whole lifetime. If its `TenantContext` is lost, tenant-scoped operations fail
  closed with `PermissionError`; they never downgrade to unscoped/legacy access.
- Requests with no tenant binding (legacy single-tenant/self-hosted tokens) keep
  working unscoped.
- Session reads and resumes verify ownership on every cache hit and every
  repository load. A session owned by another tenant, a legacy `NULL`-owner row,
  or an unknown id returns the same generic `403 {"detail": "tenant authorization
  failed"}` for a tenant-bound caller. This is deliberate: distinguishing
  "unknown" from "belongs to someone else" would allow tenant/session enumeration.
- Legacy (unbound) callers keep the 404 contract for missing sessions.
- Session writes re-check the row owner under the same row lock used for the
  update, so a resume ownership check cannot be raced by an overwrite.

