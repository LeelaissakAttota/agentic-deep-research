# Security Model

Self-hosted, single-process deployment. Authentication is bearer tokens; tenant
binding is server-side configuration, never a client-supplied header. This file
describes the model and the code that enforces it. Paths below were checked to
exist on this branch. **EVIDENCE** = read from the cited path; **ASSUMPTION** =
not independently exercised in this environment.

## 1. Authentication (bearer tokens)

- `DEEP_RESEARCH_CONTROL_TOKEN` is the legacy single admin token. It is compared
  in constant time and grants all scopes with **no tenant binding**
  (`tenant_id=None`) when permitted
  (`src/deep_research/security/api_tokens.py:31,277-285`).
- SEC-03: `DEEP_RESEARCH_ALLOW_LEGACY_CONTROL_TOKEN` (alias
  `ADR_ALLOW_LEGACY_CONTROL_TOKEN`; Settings field
  `allow_legacy_control_token` in `src/deep_research/core/config.py:54`,
  default `true`) disables that token when set to `false` (401). The default
  keeps single-user/self-hosted behaviour, but when tenant/scoped tokens are
  configured the legacy token is **refused fail-closed** unless it is
  explicitly allowed in the deployment environment; a redacted startup
  warning (never logging a token) reports the enabled/refused state
  (`src/deep_research/security/api_tokens.py:38-41,184-250`;
  `tests/unit/test_legacy_control_token.py`).
- `DEEP_RESEARCH_API_TOKENS` (optional) maps a token to scopes
  (`research:submit`, `research:read`, `control:admin`)
  (`src/deep_research/security/api_tokens.py:32,82-105,286-291`).
- `DEEP_RESEARCH_API_TOKEN_TENANTS` (optional) maps a 16+ character token to a
  server-side tenant/user binding:

      {"<TOKEN>": {"tenant_id": "<TENANT_ID>", "user_id": "<USER_ID>"}}

  A plain tenant string is also accepted (`{"<TOKEN>": "<TENANT_ID>"}`). Malformed
  entries are ignored; a token shorter than 16 characters is dropped. A token
  bound to a tenant but without `user_id` is kept and denied explicitly, not
  silently treated as legacy (`src/deep_research/security/api_tokens.py:35,116-149`).
  The format is also printed by `scripts/seed_demo_tenant.py:121-123`.

Tokens are never logged or echoed, and the tenant binding is never inferred from
a request header.

## 2. Tenant context

- `TenantContext`, `bind_tenant_context` and `require_tenant_id` in
  `src/deep_research/tenancy/context.py:24-35,82-104`: a tenant-bound execution
  with no context raises `PermissionError` (fail closed) instead of falling back
  to unscoped mode.
- `tenant_transaction(engine, tenant_id)` in
  `src/deep_research/tenancy/db.py:40-58` sets
  `set_config('app.current_tenant', :tid, true)` for the transaction (the
  parameter-safe equivalent of `SET LOCAL`), so RLS predicates see the tenant.

## 3. PostgreSQL RLS and provisioning

- Migrations 0005 and 0006 create `adr_app` as
  `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS`; `adr_migrator`
  is a separate login/owner role for DDL. `adr_migrator` owns the tenant tables
  and `adr_app` does not
  (`alembic/versions/0005_app_role_and_rls.py:49-57,86-92`;
  `alembic/versions/0006_p0_2_tenant_context_rls.py:84-91,151-198`).
- `FORCE ROW LEVEL SECURITY` plus a `tenant_isolation` policy on tenant-owned
  tables; an `admin_only` policy (`USING (false) WITH CHECK (false)`) on identity
  tables (`0006...:151-198`). Migrations 0003/0004 also enforce RLS on their tables.
- `adr_app` owns no table and has no privilege on the admin-only
  `adr_tenants`/`adr_users` (`scripts/check_app_role.py:24-48`).
- When tenant-bound tokens are configured, startup requires
  `ADR_DB_REQUIRE_RESTRICTED_ROLE=1`; the local-development override is
  `ADR_ALLOW_PRIVILEGED_DB_ROLE=1`. Privileged connections (database/table owner,
  superuser, or `BYPASSRLS`) produce a redacted warning. With the restricted-role
  guard enabled, database/table owners, superusers, and `BYPASSRLS` connections are refused.
- Provisioning (placeholders only):
  - psql "<DATABASE_URL>" -v app_password='<APP_PASSWORD>' -f `scripts/provision_app_role.sql`
    — idempotent; the password is the only secret, supplied through the psql
    variable and never written into the file, git, or output
    (`scripts/provision_app_role.sql:1-12,22-34,67-75`).
  - `export ADR_DATABASE_URL='postgresql://<user>:***@<host>:<port>/<dbname>'` then
    uv run python `scripts/seed_demo_tenant.py` — creates the `demo` tenant and one
    user per role (owner/admin/researcher/viewer), idempotent, and prints only
    non-secret ids and the token-binding format
    (`scripts/seed_demo_tenant.py:35-44,99-124`).
  - uv run python `scripts/check_app_role.py` — read-only check that `adr_app` is
    NOSUPERUSER/NOBYPASSRLS, owns no table, has no admin-only grants, and that
    tenant tables have ENABLE+FORCE RLS (`scripts/check_app_role.py:24-61,90`).

## 4. 403 mapping (fixed body, no id echo)

- `PermissionError` maps to HTTP 403 with the fixed detail `permission denied`;
  OS paths, tenant ids, session ids and driver text are never echoed
  (`src/deep_research/api/error_handlers.py:31-33,132-140,210-222`).
- Other authorization denials use the same fixed 403 body. The detail is one
  constant; no resource or tenant id is included.

## 5. Security audit events (F-05 DONE, PR #42)

- `src/deep_research/tenancy/audit.py` exposes `record_audit` and `record_security_event`; the
  latter is best-effort (never raises, never leaks ids) and writes an
  `adr_audit_logs` row inside a tenant transaction
  (`src/deep_research/tenancy/audit.py:15-53,56-88`).
- Denials recorded:
  - `permission_denied` — `src/deep_research/api/error_handlers.py:95-117,211-222`;
  - `cross_tenant_denied` — tenant-bound token whose established tenant context
    failed (`src/deep_research/api/main.py:442-447`);
  - `tenant_auth_rejected` — membership/DB lookup failure (`main.py:449-453`).
- Best-effort and tenant-scoped; no read API. An audit failure only logs a
  warning and does not change the 403 status/body
  (`src/deep_research/tenancy/audit.py:66-88`; `src/deep_research/api/error_handlers.py:95-117`; `src/deep_research/api/main.py:115-141`).

## 6. RBAC (F-03 DONE, PR #46)

- Permissions are in `src/deep_research/tenancy/rbac.py:15-21`;
  `PERMISSIONS` maps `research.create` to RESEARCHER and `provider.configure` to
  ADMIN (plus read permissions). `check_permission` / `require_permission`
  (`src/deep_research/tenancy/rbac.py:24-28`; `src/deep_research/tenancy/authz.py`) enforce them.
- `src/deep_research/control/api.py` guards 18 routes:
  - **RESEARCHER (8)** via `run_mutation`/`research.create`: run create, pause,
    resume, stop, cancel, and step approve/reject/retry
    (`src/deep_research/control/api.py:188-269`).
  - **ADMIN (10)** via `admin_guard`/`provider.configure`: run logs, log stream,
    approvals, audit, artifact save/list/get, and share create/list/revoke
    (`src/deep_research/control/api.py:283-334,399-488`).
- Deny by default for a tenant-bound token lacking the role: 403 with the fixed
  body (no id echo). The legacy admin token (subject to the SEC-03 policy in
  section 1) and untenanted scoped tokens keep the bearer-scope path unchanged.
- Unchanged by design: `/control/health`, GET run reads, and the public
  token-based `/share/{id}`. `/control/clips` is loopback-only **and** now uses
  the same ADMIN `provider.configure` role check as the artifact/share routes;
  the legacy admin token keeps the bearer-only path.
- Tests: `tests/unit/test_step2_rbac_routes.py` — route matrix (viewer 403,
  researcher/admin/owner/legacy allowed, legacy token unchanged, no id echo),
  mutation-checked.
- `/control/clips` is loopback-only; a tenant-bound token now also needs the
  ADMIN role (`docs/KNOWN_LIMITATIONS.md:52-54` predates this hardening).
- Control-plane hardening (SEC-04 / SEC-07): `ADR_HITL_REQUIRED` is a
  process-wide floor that a run cannot lower (auto-approval of low-risk steps is
  disabled too); explicitly high-risk steps always require a human, and under the
  floor every classifier-HIGH step does. Share creation resolves run ownership
  via `_resolve_run_or_404` and uses only the stored report (a client body is
  ignored); run details expose attachment `name`/`size`/`type`/`id` metadata
  only, never base64 bytes or file paths.
  These controls are effective for tenant-bound tokens and keep the legacy
  single-operator bearer path unchanged.

## 7. Known gaps / out of scope

- The demo connects as the owner/superuser role `adr` by default, which bypasses
  RLS; the restricted `adr_app` path is proven in tests under `SET ROLE`
  (`docs/KNOWN_LIMITATIONS.md:11-20`).
- OIDC/SSO and org admin/invitations are out of scope (U-5, approved
  2026-12-04).
- `/control/clips` is loopback-only with no role/tenant check
  (`docs/KNOWN_LIMITATIONS.md:52-54`).
