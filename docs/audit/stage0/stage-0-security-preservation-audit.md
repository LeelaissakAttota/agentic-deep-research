# Stage 0 — Security Preservation Audit (Workstream C)

**Scope label:** all findings are **[box copy, not laptop]**. READ-ONLY. No security code was changed, removed or weakened. **No test was executed**. Where a test result is quoted, it is a **RECORDED** result from a repo document, not something re-run here.
**Date:** 2026-12-04 (IST) · "main" = committed `ba974cf`; "wt" = uncommitted `adr-completion-integration`.

## 1. Executive summary
- Security controls are **preserved**: nothing was modified, and no removal is proposed. The controls themselves are **partially implemented**, and almost all tenant-isolation controls exist only in uncommitted wt code.
- P0 findings, re-checked against the current wt code:
  - **F-02** and **F-04** have code-level remediations in wt (P0-1, uncommitted, unreviewed).
  - **F-09** is remediated twice, in wt and in `adr-p0-3-f09`.
  - **F-01** is partially wired: repository and RAG now use `tenant_transaction`. Runtime isolation is **unproven**, because the only recorded runs used a SUPERUSER+BYPASSRLS role, and the default compose/CI DB user is the owner/superuser `adr`.
  - **F-03** (RBAC) and **F-05** (audit) still have **0 production callers**.
- Two observations go beyond the F-xx list. **S-07:** the `auto` RAG fallback drops `tenant_id` and uses an unscoped local index, so the D2 fail-closed rule is not implemented yet. **S-08:** the long-term memory vector store is shared across tenants (hydration is owner-checked).
- Committed `main` has **none** of the tenant controls and still maps `PermissionError` to 500 (no handler in `main:src/deep_research/api/error_handlers.py`).

## 2. Methodology
Static reading of `security/`, `api/`, `tenancy/`, `persistence/`, `rag/`, `memory/`, `control/` and migrations 0003–0006. Call-site counts by `rg`. Cross-check against `docs/project/FULL_CODEBASE_AUDIT_REPORT.md:431-448` (F-01…F-18, dated 2026-12-03) and `docs/project/P0-2_WORKING_NOTES.md`. Prior evidence C1/C2/C12 (`/workspace/adr-scope-plan/review/display/evidence.md`) was re-verified at file level.

## 3. Control inventory
| Area | Existing control (evidence) | Status | Where |
|---|---|---|---|
| Authentication | Bearer tokens of ≥16 chars (`security/api_tokens.py:23`), `hmac.compare_digest` (`:184,189`), scopes `research:submit/read`, `control:admin` (`:30-33`); Control API admin token check (`control/api.py:110-118`) | IMPLEMENTED | main + wt |
| Tenant context | `DEEP_RESEARCH_API_TOKEN_TENANTS` server-side binding (`api_tokens.py:28,104-132`); `_establish_tenant_context` denies missing user/engine (`api/main.py:82-108`); header `X-Tenant-Id` honoured only if it matches the binding plus membership (`tenancy/api.py:30-37`) | IMPLEMENTED (wt only, uncommitted) | wt |
| PostgreSQL RLS | `adr_app` NOSUPERUSER/NOBYPASSRLS, ENABLE+FORCE RLS, `tenant_isolation` policy (`0005:55,85-94`); 0006 adds `adr_app` LOGIN, `adr_migrator`, admin-only `adr_tenants/adr_users`, quarantine of NULL rows (`0006:5-18,84-180`); transaction-local `set_config` (`tenancy/db.py:40-73`) | PARTIALLY IMPLEMENTED; **runtime NOT VERIFIED** | wt |
| RAG tenant isolation | `build_grounded_service(..., tenant_id=ctx.tenant_id)` at `api/research_service.py:508,555`; tenant predicate + `tenant_transaction` in `rag/pg_store.py:113-165` | PARTIAL: see S-07 (local fallback) and F-17 (dashboard `build_service()` at `dashboard/app.py:255`) | wt |
| Resume ownership | `_assert_resume_ownership` (`research_service.py:607-615`) + owner check inside the same SELECT (`sqlalchemy_repository.py:388-411`); fails closed when a repo lacks the hook (`:596-605`) | IMPLEMENTED (wt, unreviewed) | wt |
| RBAC enforcement | `has_permission`/`check_permission` (`tenancy/rbac.py:8,29`), **0 production callers** | MISSING in production paths (F-03) | wt |
| PermissionError → 403 | wt `api/error_handlers.py:178-188` (`PERMISSION_DENIED_DETAIL="permission denied"`, `:33`); p0-3 `error_handlers.py:136-146` (same body). Merged-app test `tests/unit/test_p0_2_merged_app_permission.py` (5 tests) | IMPLEMENTED twice (wt + p0-3); **absent on main** | wt, p0-3 |
| Audit logging | `record_audit` (`tenancy/audit.py:11`), **0 callers** (F-05); Control API JSONL audit of approvals/key changes, values never logged (`control/runtime.py:194`) | PARTIAL | main + wt |
| Authorization boundaries | research routes use `require_research_token` (`api/main.py:556-621`); control routes `control:admin`; clips loopback-only (`control/api.py:313-321`); share links token-gated (`:443-460`) | IMPLEMENTED | main + wt |
| HITL authorization | approve/reject/retry need `control:admin` (`control/api.py:237-245`). Operator identity is the self-asserted `X-Operator` header (`:94-96`, used at `:239-249`), so audit attribution is not authenticated | PARTIAL (S-09) | main + wt |
| API security | docs/openapi disabled on the control app (`control/api.py:141`); API concurrency limit (`api/main.py:136-146`); all compose ports on `127.0.0.1` (`docker-compose.yml:26-126`) | IMPLEMENTED | main + wt |
| Data isolation (files) | Artifact tenant path (`control/api.py:342-345`); long-term memory store is NOT tenant-partitioned (S-08) | PARTIAL | wt |
| Secret management | Local secrets file 0600 + 0700 dir (`control/secrets_store.py:1-7,102-106`); 18 `SecretStr` settings (`core/config.py`, `scale/config.py`); redaction (`observability/redaction.py:39-72`); DB URL never echoed (`tenancy/db.py:34`, `rag/pg_store.py` reason strings) | IMPLEMENTED | main + wt |
| Security regression tests | wt: `test_p0_cross_tenant_isolation.py` (18), `test_tenancy.py` (10), `test_rag_backend_policy.py` (9), `test_f7_pg_role_isolation.py` (6), `test_p0_2_merged_app_permission.py` (5), `test_f7_api_isolation.py` (4), `test_f7_security.py` (3), `test_tenant_isolation.py` (2); p0-3 `test_api_permission_error_status.py` (7); main+wt `test_api_scoped_tokens.py` (11) | PRESENT; **not run in this audit** | |

## 4. P0 findings: current state (F-01 … F-05, F-09)
| ID | Orig. sev. | Original claim (audit report) | State in wt now (evidence) | Status | Feature link |
|---|---|---|---|---|---|
| F-01 | HIGH | `app.current_tenant` set only by `tenancy/jobs.py` (`FULL_CODEBASE_AUDIT_REPORT.md:431`) | **Conflicting record:** wt now sets it in `sqlalchemy_repository.py` (6 sites) and `rag/pg_store.py` (4 sites). The report predates P0-1/P0-2. Runtime role is still unsafe: recorded baseline role `adr_test` SUPERUSER+BYPASSRLS; `adr_tenants` read in full by `adr_app` without context (`P0-2_WORKING_NOTES.md:26,49-50`); compose/CI connect as owner `adr` (`docker-compose.yml:41`, `quality.yml:34`) | PARTIAL, P0-2 required | Not 13/14/17. Required by the existing tenancy layer |
| F-02 | CRITICAL | prior-work RAG used `build_service()` | wt passes `tenant_id` (`research_service.py:146,508,555`). Remaining gap: S-07 | PARTIAL (code fixed on the PG path; fallback open) | Required now |
| F-03 | CRITICAL | RBAC 0 callers | still 0 callers (`rg check_permission|has_permission src` outside `tenancy/`) | OPEN, P0-4 (existing roles only) | Feature 14 removal does **not** remove this |
| F-04 | CRITICAL | resume lacks owner check | fixed in code (`research_service.py:607-623`; `sqlalchemy_repository.py:406-411`) | REMEDIATED IN CODE, unreviewed and uncommitted | Required now |
| F-05 | HIGH | `record_audit` 0 callers | still 0 callers | OPEN, P0-5 (security events only, U-3) | Feature 17 removal removes only the compliance part |
| F-09 | MEDIUM | PermissionError → 500 | 403 handler in wt and p0-3; **not on main** | REMEDIATED IN CODE ×2 (merge choice needed) | Required now |

## 5. Additional observations (not in the F-xx list)
| ID | Severity | Observation | Evidence | Verified? |
|---|---|---|---|---|
| S-07 | HIGH (conditional: RAG enabled + tenant-bound tokens + PG/pgvector unavailable) | `open_grounded_index` in `auto` mode (the default) falls back to `LocalIndex(Path(settings.index_dir), model)`. `LocalIndex` has no tenant field, so `tenant_id` is silently dropped. This is exactly what approved decision **D2** ("local RAG fails closed, silent auto fallback removed") targets, and **D2 is not implemented yet** | `rag/config.py:27` default `auto`; `rag/pg_store.py:210-228`; `rag/index.py` (0 `tenant` hits); test `test_auto_mode_local_fallback_is_explicit` (`tests/unit/test_rag_backend_policy.py:134`) asserts the fallback | VERIFIED (code) / runtime NOT VERIFIED. Mitigation: `RagSettings.enabled=False` by default (`rag/config.py:20`) |
| S-08 | LOW | Long-term memory (`memory_dir`, Chroma or JSON) is one shared, process-cached store with no tenant partition. Retrieval re-loads each hit via `repository.load_session`, which owner-checks (`sqlalchemy_repository.py:406-411`), and swallows the error (`research_memory.py:212-215`). Foreign hits are therefore dropped, but tenant data is co-mingled at rest outside PostgreSQL | `research_service.py:964-968`; `memory/research_memory.py:196-227`; `memory/vector_store.py:117-160` | VERIFIED (code) |
| S-09 | LOW | HITL/audit attribution uses the self-asserted `X-Operator` header | `control/api.py:94-96`; used at `:163,239,243,249` | VERIFIED |
| S-10 | MEDIUM | `chromadb==1.5.9` (memory extra) has 4 published advisories (2 CRITICAL, 2 HIGH) with no fixed version. They target Chroma's **server** endpoints. ADR uses the embedded `PersistentClient` (`vector_store.py:125-128`), so exploitability is **ASSUMED low** | OSV.dev query 2026-12-04 (see the dependency audit report) | advisory VERIFIED / applicability ASSUMPTION |
| S-11 | MEDIUM | The A-11 CI dependency gate (wt `quality.yml`) audits only `uv export --no-dev` without extras. Optional extras (incl. chromadb) are **outside the gate** | wt `.github/workflows/quality.yml:126` (`uv export --frozen --no-dev …`), `:151` (pip-audit on that file only) | VERIFIED |
| S-12 | MEDIUM | `tests/unit/test_tenancy.py:124` uses `sqlite:///:memory:`. Tenancy model unit tests therefore do not exercise PostgreSQL/RLS | file | VERIFIED |

## 6. Relationship to Features 13/14/17/18
None of F-01, F-02, F-04 or F-09 depends on a removed feature. All four are required for **current** tenant-bound self-hosted operation (U-4 keeps tenant-bound tokens). F-03 and F-05 are narrowed in scope, not removed: P0-4 covers existing roles only, with no SSO, and P0-5 covers security events only, with no compliance features. OIDC scaffolding (F-14) stays as structure-only code.

## 7. Verified vs unverified
- VERIFIED (static): every file:line above and the call-site counts.
- RECORDED, not re-run: P0-2 baselines (92 passed / 3 skipped as superuser; 8 failed / 74 passed / 3 skipped / 6 errors as restricted role), `P0-2_WORKING_NOTES.md:39,45`.
- NOT VERIFIED: RLS behaviour under a real `adr_app` login, migration 0006 on any DB, the 403 path end-to-end, and every test count.
- **Conflicting record (not resolved):** `adr_tenants` row count is **204** at Step 1 start (`P0-2_WORKING_NOTES.md:28`) but **240** rows were read in Baseline B (`:49`).

## 8. Risks & recommendations (recommendations only; no change made)
1. P0-2 must deliver D1 (runtime `adr_app` login), D2 (no silent local fallback under a tenant), D3 (NULL-row quarantine) and D9 (admin-only `adr_tenants/adr_users`). It must also re-run the isolation tests **as a restricted role**.
2. P0-4: wire `check_permission` for existing roles. P0-5: call `record_audit` for security events only.
3. Choose one F-09 implementation at integration (D8: P0-3 first). Keep the generic body (D7).
4. Optional extras: either add them to the A-11 gate or remove chromadb (see impact analysis). Owner decision.
5. Do not weaken H5 fail-closed or any test. Replacing the SQLite unit test with a PG test needs separate approval.

## 9. Blockers
- B-C1: no restricted-role RLS evidence exists, so tenant isolation cannot be called verified.
- B-C2: all controls listed as wt are uncommitted and unreviewed (U-2).
- B-C3: the laptop is offline.
