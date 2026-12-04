# Stage 0.2 — Task 0.2-03: Security Blocker Evidence (one section per finding)

**Scope label:** box copy, not laptop. Paths are relative to `.worktrees/adr-completion-integration/` (wt, uncommitted) unless marked `main:` or `p0-3:`.
**No runtime claims.** Nothing was executed against a database or a test runner. Classifications:
- **VERIFIED:** confirmed by reading the cited file:line in the box copy.
- **REPORTED:** stated in a repo document (an earlier run's record); not re-checked at runtime here.
- **NOT VERIFIED:** needs runtime evidence that does not exist.
- **BLOCKED:** cannot be checked in this stage (laptop offline, or a DB/approval is required).

---
## F-01 — PostgreSQL superuser / RLS bypass (HIGH)
**Claim under review:** tenant isolation depends on RLS, but the runtime connects as a role that bypasses RLS.
| # | Evidence | Class |
|---|---|---|
| 1 | `docker-compose.yml:13` app URL `postgresql+psycopg://adr:${ADR_PG_PASSWORD}@postgres:5432/adr_demo`; `:41` `POSTGRES_USER: adr`. The official postgres image makes `POSTGRES_USER` the superuser (upstream image behaviour: ASSUMPTION, not checked here) | VERIFIED (config) / owner-superuser status ASSUMPTION |
| 2 | CI uses the same user: wt `.github/workflows/quality.yml:47,59` (validate) and `:181,192` (optional-features); `main:.github/workflows/quality.yml:34` | VERIFIED |
| 3 | Restricted role design: `alembic/versions/0005_app_role_and_rls.py:55` `CREATE ROLE adr_app NOLOGIN NOSUPERUSER … NOBYPASSRLS`; `0006_p0_2_tenant_context_rls.py:84-85` `adr_app` and `adr_migrator` LOGIN, NOSUPERUSER, NOBYPASSRLS | VERIFIED (code) |
| 4 | RLS ENABLE+FORCE and the `tenant_isolation` policy: `0005:85-94`; 0006 strict policy over 7 tenant tables (`0006:41-49,152-170`) and admin-only `adr_tenants`/`adr_users` (`0006:51,140-148,174-180`) | VERIFIED (code) |
| 5 | Tenant GUC wiring: `tenancy/db.py:40-73` (`set_config('app.current_tenant', :tid, true)`). Callers: `persistence/sqlalchemy_repository.py` (6), `rag/pg_store.py` (4), `tenancy/api.py` (1), `tenancy/jobs.py` (9) | VERIFIED |
| 6 | Earlier claim "set only by tenancy/jobs.py" (`docs/project/FULL_CODEBASE_AUDIT_REPORT.md:431`, dated 2026-12-03) is **out of date against current wt code** (item 5) | VERIFIED (conflicting record, reported not resolved) |
| 7 | Recorded DB state: `alembic_version = 0005`; `adr_test` SUPERUSER+BYPASSRLS; `adr_app` NOLOGIN (`docs/project/P0-2_WORKING_NOTES.md:25-26`) | REPORTED |
| 8 | Recorded defect: `adr_tenants` fully readable by `adr_app` with no tenant context (`P0-2_WORKING_NOTES.md:49-50`). Row count conflict: 204 (`:28`) vs 240 (`:49`) | REPORTED |
| 9 | 0006 applied to any database: **no record exists** | NOT VERIFIED |
| 10 | **New observation (S-13):** 0005/0006 grant `adr_app` DML on tenant tables only. **No grant on `alembic_version` or `schema_metadata` was found**. Yet the runtime check `persistence/migrations.py:89-120` (`ensure_schema_at_head`) SELECTs both. Under D1 (runtime login as `adr_app`) startup may fail closed with "permission denied" | VERIFIED (code) / effect NOT VERIFIED |
| 11 | `record_audit` (`tenancy/audit.py:23-38`) uses `engine.connect()` without `tenant_transaction`. Under 0006 strict `WITH CHECK` on `adr_audit_logs` as `adr_app`, a tenant-scoped insert would be rejected (relevant to P0-5) | VERIFIED (code) / effect NOT VERIFIED |
**Recommended resolution (P0-2, needs approval):** apply 0006 only on a disposable DB; run the app as `adr_app` (D1) and migrations as `adr_migrator`; add the missing read grants if confirmed; run the isolation suite as the restricted role; record the evidence (plan in `06-postgresql-rls-verification-plan.md`).

## S-07 — RAG fallback drops tenant isolation (HIGH, conditional)
| # | Evidence | Class |
|---|---|---|
| 1 | Default index mode is `auto`: `rag/config.py:27` `index: Literal["auto","local","pgvector"] = Field(default="auto"…)` | VERIFIED |
| 2 | `open_grounded_index(..., tenant_id=…)`: the PG path keeps the tenant, `return PgVectorStore(engine, model, session_id, tenant_id=tenant_id)` (`rag/pg_store.py:222`) | VERIFIED |
| 3 | Fallback: `return local, f"ADR_RAG_INDEX=auto: {reason}; using local index"` (`rag/pg_store.py:228`), where `local = LocalIndex(Path(settings.index_dir), model)` (`:210`). **`tenant_id` is not passed**, and `rag/index.py` has 0 occurrences of `tenant` | VERIFIED |
| 4 | Tenant-bound callers reach this path: `api/research_service.py:508,555` `build_grounded_service(rag_settings, tenant_id=ctx.tenant_id)` → `rag/service.py:163-166` → `open_grounded_index` | VERIFIED |
| 5 | Test codifies the fallback without a tenant: `tests/unit/test_rag_backend_policy.py:134-140` `test_auto_mode_local_fallback_is_explicit` | VERIFIED |
| 6 | Mitigation: RAG is off by default, `RagSettings.enabled = False` (`rag/config.py:20`) | VERIFIED |
| 7 | Approved decision D2 ("local RAG fails closed; silent auto fallback removed") is **not implemented** in the current code | VERIFIED |
| 8 | Actual cross-tenant read through a local index | NOT VERIFIED |
**Recommended resolution (P0-2 / D2):** when a tenant context is bound (`tenant_id is not None`), `auto` must raise `RagStorageUnavailable` instead of returning `LocalIndex`. Keep the explicit `local` mode for single-tenant/legacy only. Add a test asserting fail-closed under a tenant. Do not weaken `test_auto_mode_local_fallback_is_explicit`; scope it to the no-tenant case.

## F-03 — RBAC not enforced (CRITICAL)
| # | Evidence | Class |
|---|---|---|
| 1 | `tenancy/rbac.py:8-11` `has_permission`, `:15-26` permission map (`research.create` = RESEARCHER, `research.read` = VIEWER, `audit.read`/`export.request` = ADMIN), `:29-33` `check_permission` | VERIFIED |
| 2 | Production callers: **0** (`rg 'check_permission|has_permission' src` outside `tenancy/rbac.py` and `tenancy/__init__.py`) | VERIFIED |
| 3 | API resolves the role (`tenancy/api.py:12-37` → `TenantContext.role`) but no route checks it; `POST /research` depends only on `require_research_token` (`api/main.py:582-586`) | VERIFIED |
| 4 | Impact "a VIEWER can submit research" | NOT VERIFIED (inferred from code; no test) |
**Recommended resolution (P0-4, after P0-2 per D10):** call `check_permission(ctx.role, "research.create")` / `"research.read"` on tenant-bound routes, map denial to the single generic 403 (D7), and add role-matrix tests. Existing roles only; no SSO (Feature 14 removal).

## F-04 — Resume ownership: needs independent implementation review (CRITICAL → remediated in code)
| # | Evidence | Class |
|---|---|---|
| 1 | `api/research_service.py:607-615` `_assert_resume_ownership` (fails closed for foreign or NULL owner); called at `:623` before `orchestrator.resume_research` (`:625`) | VERIFIED |
| 2 | Ownership + payload are read in one statement: `persistence/sqlalchemy_repository.py:388-411` (`_assert_tenant_owner(row[1], …)`) | VERIFIED |
| 3 | A repo without the hook is denied: `research_service.py:596-605` | VERIFIED |
| 4 | Tests exist: `tests/unit/test_p0_cross_tenant_isolation.py` (18 tests) | VERIFIED (presence) / results NOT VERIFIED |
| 5 | Independent review and owner acceptance (U-2) | BLOCKED (not performed) |
**Recommended resolution:** an independent code review of the P0-1 diff (`research_service.py`, `sqlalchemy_repository.py`) plus a test run on PostgreSQL as the restricted role. No code change proposed now.

## F-05 — Audit logging not wired (HIGH)
| # | Evidence | Class |
|---|---|---|
| 1 | `tenancy/audit.py:11-41` `record_audit`; production callers **0** (only re-exported in `tenancy/__init__.py:4,49`) | VERIFIED |
| 2 | Table `adr_audit_logs` (`alembic/versions/0003_tenants_and_rls.py:69`), RLS-covered in 0006 (`0006:47`) | VERIFIED |
| 3 | Separate Control API JSONL audit exists for approvals and key changes (`control/runtime.py:194`; records at `control/api.py:163,239-249`) | VERIFIED |
| 4 | `record_audit` does not use `tenant_transaction` (see F-01 #11) | VERIFIED |
**Recommended resolution (P0-5, U-3):** security events only (authentication failures, authorization denials, permission violations, tenant-isolation violations, security-sensitive admin actions), written inside `tenant_transaction`. No compliance reports, retention or export/deletion APIs (Feature 17 removed from Future Scope, U-5 HOLD).

## F-09 — Duplicate 403 handler (MEDIUM)
| # | Evidence | Class |
|---|---|---|
| 1 | wt: `api/error_handlers.py:33` `PERMISSION_DENIED_DETAIL = "permission denied"`, `:178-188` handler `_permission_denied`, log key `permission_denied` | VERIFIED |
| 2 | p0-3: `p0-3:src/deep_research/api/error_handlers.py:136-146` handler `_permission`, literal `{"detail": "permission denied"}`, log key `permission_error` | VERIFIED |
| 3 | Same response body, different function names, constants and log keys. Both edit the same file region relative to `e6d78cc`, so a merge conflict is certain | VERIFIED |
| 4 | main has no `PermissionError` handler (500 path) | VERIFIED |
| 5 | Tests: wt `tests/unit/test_p0_2_merged_app_permission.py` (5); p0-3 `tests/unit/test_api_permission_error_status.py` (7) | VERIFIED (presence) |
**Recommended resolution (D8: P0-3 first):** owner chooses one implementation. Recommended: keep the wt version (named constant reused by the merged-app tests), and carry over the p0-3 tests if they assert the same contract. Keep both test files; weaken neither.

## S-08 — Shared long-term memory store (LOW)
| # | Evidence | Class |
|---|---|---|
| 1 | One process-cached memory per application: `api/research_service.py:964-968`; store dir `<memory_dir>/vector_store` (`memory/factory.py:144`, default `data`, `core/config.py:205` (wt; `:173` on main)) | VERIFIED |
| 2 | Index metadata holds only `session_id`/`evidence_id` (`memory/research_memory.py:186`); no tenant field; `rg -i tenant src/deep_research/memory` = 0 | VERIFIED |
| 3 | Hits are hydrated through `repository.load_session` (owner-checked, `sqlalchemy_repository.py:406-411`); errors swallowed and the hit skipped (`research_memory.py:212-215`) | VERIFIED |
| 4 | Embedded hit text never reaching a foreign tenant at runtime | NOT VERIFIED |
**Recommended resolution:** document as a known limitation now. Longer term, partition the memory dir per tenant or move memory to PostgreSQL (new design, separate approval). It interacts with the chromadb plan (07).

## S-09 — Self-asserted X-Operator header (LOW)
| # | Evidence | Class |
|---|---|---|
| 1 | `control/api.py:94-96` `_operator(x_operator)` returns the client-supplied header (default "dashboard"), trimmed to 64 chars | VERIFIED |
| 2 | Used as the audit "by" field for settings changes, approve/reject/retry: `control/api.py:163,239,243,249` | VERIFIED |
| 3 | Routes still require `control:admin` (`control/api.py:113-118`), so only token holders can set it | VERIFIED |
**Recommended resolution:** record the token identity (scoped-token label) next to the self-asserted name. Treat it as attribution, not authentication, in docs. P0-5 scope (security-sensitive admin actions).

## S-11 — CI dependency gate ignores extras (MEDIUM)
| # | Evidence | Class |
|---|---|---|
| 1 | wt `quality.yml:126` `uv export --frozen --no-dev --no-emit-project …` (no `--all-extras`) → `requirements-prod.txt`; `:151` pip-audit on that file only | VERIFIED |
| 2 | wt `quality.yml:206` the optional-features job installs every extra incl. `--extra memory` (chromadb) | VERIFIED |
| 3 | main `quality.yml:95-114` the dependency audit is opt-in and `continue-on-error` | VERIFIED |
| 4 | chromadb 1.5.9: 4 OSV advisories (2 CRITICAL, 2 HIGH) outside the gate (Stage 0 OSV query 2026-12-04) | VERIFIED (public advisory data) |
**Recommended resolution:** add a second, non-production audit over `--all-extras` (report-only or blocking, owner decision), or remove chromadb (D-03 plan). No CI change made.

## S-12 — SQLite in a test (MEDIUM, owner rule)
| # | Evidence | Class |
|---|---|---|
| 1 | `tests/unit/test_tenancy.py:118-125` `test_provision_tenant_and_export_delete` uses `sa.create_engine("sqlite:///:memory:")` + `tenancy_metadata.create_all(engine)` | VERIFIED |
| 2 | Earlier review noted it: `docs/project/A11_A07_INDEPENDENT_ACCEPTANCE_REVIEW.md:50` | REPORTED |
| 3 | No other SQLite use in `src/`, `tests/` or `alembic/` (`rg -i sqlite`) | VERIFIED |
**Recommended resolution:** move the test to the PostgreSQL integration lane (`tests/pg_gate.py`, `ADR_REQUIRE_PG`), with assertions kept or stronger. Separate approval needed (test change; must not weaken).

---
## Summary
| ID | Severity | Class (overall) | Owner of fix |
|---|---|---|---|
| F-01 | HIGH | VERIFIED (config + code) / runtime NOT VERIFIED | P0-2 |
| S-07 | HIGH (conditional) | VERIFIED (code) | P0-2 (D2) |
| F-03 | CRITICAL | VERIFIED | P0-4 |
| F-04 | CRITICAL → remediated in code | VERIFIED code / review BLOCKED | P0-1 review |
| F-05 | HIGH | VERIFIED | P0-5 |
| F-09 | MEDIUM | VERIFIED | P0-3 |
| S-08 | LOW | VERIFIED / runtime NOT VERIFIED | doc now; design later |
| S-09 | LOW | VERIFIED | P0-5 |
| S-11 | MEDIUM | VERIFIED | CI decision / D-03 |
| S-12 | MEDIUM | VERIFIED | separate test task |
| S-13 (new) | MEDIUM | VERIFIED code / effect NOT VERIFIED | P0-2 |
