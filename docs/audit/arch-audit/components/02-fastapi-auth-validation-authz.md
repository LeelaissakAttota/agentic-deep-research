# Component 2 — FastAPI Application Layer: Authentication · Request Validation · Authorization

Scope: box copy, not laptop (wt primary).

| Function | Implementing modules | Behaviour traced | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Authentication | `security/api_tokens.py:30-33` scopes `research:submit`/`research:read`/`control:admin`; `authorize` `:161`; `api/main.py:65-127` (`research_auth_failure`, `require_research_token`); `ResearchGuardMiddleware` `api/main.py:388` | bearer token → scope check (401 unknown, 403 wrong scope, 503 unconfigured = fail closed); legacy `DEEP_RESEARCH_CONTROL_TOKEN` has admin scope; tokens may carry a server-side tenant binding | EXISTS-COMPLETE (static tokens, no user login) | YES | `test_research_api_auth.py`, `test_api_scoped_tokens.py` | VERIFIED (code) |
| Tenant context | `api/main.py:82-111` `_establish_tenant_context` → `tenancy/api.py:30` `build_tenant_context` (membership check, rejects `X-Tenant-Id` switching) → `tenancy/context.py` `bind_tenant_context` | tenant identity only from token config; denial = `PermissionError` | EXISTS (wt only) | YES (wt) | `test_f7_api_isolation.py`, `test_p0_cross_tenant_isolation.py` | VERIFIED (code) / results NOT VERIFIED |
| Request validation | `api/research_service.py:332-345` `ResearchSubmission` (objective 1..10,000 chars, metadata ≤50, attachments ≤5); `domain/research_request.py:25-28`; body cap `api/main.py:441` (413); 429 concurrency (`:595-596`) | Pydantic + middleware limits; sensitive-data path check `research_service.py:363` | EXISTS-COMPLETE | YES | `test_api.py`, `test_domain_normalization.py` | VERIFIED |
| Error mapping | `api/error_handlers.py:134` validation, `:147` HTTP, `:163` PersistenceError, `:178` PermissionError → generic 403 (wt), `:191` catch-all | F-09 fixed in wt (`PERMISSION_DENIED_DETAIL` `:33`); main has no PermissionError handler (500); p0-3 worktree has a second version | PARTIAL (two competing implementations) | YES (wt) | wt `test_p0_2_merged_app_permission.py`; p0-3 `test_api_permission_error_status.py` | VERIFIED |
| Authorization (RBAC) | `tenancy/rbac.py:8-33` (`has_permission`, `check_permission`) | **0 production callers** (name search over `src/` excluding `__init__`) | STUB / ORPHANED (F-03) | NO | `test_tenancy.py` (unit only) | VERIFIED |
| SSO / OIDC | `tenancy/oidc.py` (8 public functions) | structure-only checks, no callback route, no JWKS | STUB / ORPHANED (F-14; Feature 14, U-5 HOLD) | NO (0 callers) | `test_tenancy.py:54-72` | VERIFIED |

## Gaps
- **AuthZ missing in production (F-03, CRITICAL)**: membership is the only check; role is resolved but never enforced.
- No user authentication (no login/session/OIDC). Static bearer tokens only. Acceptable for the architecture if tokens are the chosen AuthN (owner decision).
- Control API auth is a separate token model (`control:admin`) with self-asserted operator identity (S-09).
