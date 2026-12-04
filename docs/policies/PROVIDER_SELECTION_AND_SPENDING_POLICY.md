# User/Organization-Controlled Provider Selection and Spending Policy

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Status: finalized (documentation). Implementation pending (Phase 2).

## 1. Principle

The platform does NOT enforce a global preference for free or paid APIs. Each user or organization independently chooses which AI providers, models, credentials, and spending limits to use. Free, paid, local, and self-hosted providers are all supported through the provider-neutral `ModelGateway` architecture.

## 2. Provider selection

Supported: free API providers/free tiers, paid API providers/models, local OpenAI-compatible models, self-hosted inference endpoints, multiple providers simultaneously, different models per task. Pricing is provider/model-specific and changeable; never assume free from name or endpoint.

## 3. User-controlled credentials

Users/orgs may add/update/revoke API keys, configure per-provider credentials, select models independently, and choose personal vs org-managed credentials. Credentials stored encrypted where persisted, masked in UI, never in logs or API responses. No cross-tenant credential sharing.

## 4. Spending and usage controls

- Enable/disable individual providers.
- Optional per-provider spending limits; optional daily/monthly budgets.
- Usage alerts; usage and estimated-cost views.
- Disable paid providers entirely.
- Explicit fallback rules.

Free/local-only users can enforce that choice. Paid-provider users can use them within configured limits.

## 5. Routing and fallback

Routing respects: (1) user-selected provider preferences, (2) model capability requirements, (3) provider availability, (4) spending limits and permissions, (5) explicit fallback config. Never silently switch free/local → paid. Never make a paid request when paid usage is disabled or budget exceeded. Unavailable provider → clear error or explicitly authorized fallback only.

## 6. Capability discovery

Works without paid generation requests (static metadata or safe metadata endpoints). Respects credentials and permissions. Never triggers billable generation for discovery. Distinguishes verified/declared/unknown capabilities.

## 7. Multi-tenant

Per-tenant isolated provider config/credentials/budgets/usage (finding F-11: per-model allowlist remains required; per-tenant budget enforcement is future-only and carries no current commitment). Org admins can set org-level restrictions (through existing configuration only; no org-admin console is planned, Feature 18) that users cannot bypass. Preserve F7 multi-tenant security architecture.

## 8. Guard reframing

The existing free-only guard is reframed as a user/org-configurable policy, not a global free-only mandate. Default for unconfigured accounts remains deterministic/offline. Paid usage requires explicit opt-in + consent + budget.

## 9. Related

- `docs/architecture/AI_PROVIDER_ARCHITECTURE.md` §8
- F1–F4 in `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md`
- `docs/policies/COST_POLICY.md`
- `docs/policies/MODEL_POLICY.md`
