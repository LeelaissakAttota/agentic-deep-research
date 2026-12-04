# Stage 0 — Feature Scope Audit: Features 13, 14, 17, 18 (Workstream B)

**Scope label:** all findings are **[box copy, not laptop]**. READ-ONLY. Proposed report, not written into the repo.
**Date:** 2026-12-04 (IST)

## 1. Executive summary
- **The numbers "Feature 13 / 14 / 17 / 18" do not appear anywhere in the repository.** `rg` over main, all 9 worktrees and git-ignored files (excluding `uv.lock` and `callsites.json`) for `feature 13|14|17|18`, `F13/F14/F17/F18` and `C13–C18` returned **0 hits**. The repo's own feature IDs are **F1–F9** (`docs/project/NINE_FEATURE_*.md`). The mapping below is therefore the **owner-approved mapping U-1 (2026-12-04)**. It is not a fact found in the repo.
- Under U-1, the four features map onto: F9 Public SaaS + the SaaS profile (13); F7 OIDC SSO + RBAC expansion (14); F7 Audit & Compliance expansion (17); an org-admin console that exists only as two sentences in policy docs (18).
- **Existing code linked to 13/14/17 exists** (uncommitted, in the integration worktree only). Nothing exists for 18. **No code, test, migration, table or dependency is proposed for deletion.**
- **Roadmap removal is NOT done in the repo.** 14 documentation drafts exist outside the repo (`/workspace/adr-scope-plan/drafts/`, the doc 03 and doc 07 fixes included). They are **not applied**, because U-5 (apply docs) is not approved. Status: **BLOCKED on U-5**.

## 2. Methodology
`rg` searches of docs and code (main and worktrees), call-site searches, a review of `pyproject.toml` and `uv.lock`, and a re-check of the prior box package (`REVISED_PLAN.md`, `review/CONFLICTS.md`, `review/display/evidence.md`, `unresolved.md`). No changes were made.

## 3. Feature-by-feature inventory
### Feature 13 → F9 Public SaaS deployment + SaaS deployment profile
| Aspect | Evidence (wt unless noted) |
|---|---|
| Roadmap definition | `docs/project/NINE_FEATURE_IMPLEMENTATION_PLAN.md:20` "## Phase 5 — Public SaaS deployment (F9)", `:33` scope list; `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md:34`; `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:3,8,17,19,41` |
| Doc references | `F9`/`SaaS` appear in **18 .md files / 66 lines** across `docs/` and `internal-docs/` (`rg -c`) |
| Source code | **No F9/SaaS code** (`rg -i 'saas|\bF9\b' src` = 0). Related existing helpers that STAY: `tenancy/service.py:10` `provision_tenant`, `:26` `provision_organization`, `:48` `export_tenant`, `:85` `delete_tenant`; `tenancy/jobs.py` (9 tenant-transaction call sites). None of these is called from production code; only tests call them (`tests/integration/test_tenant_isolation.py:8`, `tests/unit/test_tenancy.py:122`) |
| Config / deps | none specific. Tenant-bound token map `DEEP_RESEARCH_API_TOKEN_TENANTS` (`security/api_tokens.py:28`) stays (U-4) |
| Tests | `test_tenant_isolation.py` (2), `test_tenancy.py` (10) |
| Security implication | Removing F9 removes no control. Keeping the provisioning/export/delete helpers unexposed is safe. Exposing them later needs RBAC (F-03) and audit (F-05) first |

### Feature 14 → F7 OIDC SSO + RBAC expansion
| Aspect | Evidence |
|---|---|
| Roadmap definition | `NINE_FEATURE_IMPLEMENTATION_PLAN.md:13` ("…RBAC; OIDC SSO…"), `:31` (F7 tests incl. OIDC); `KNOWN_LIMITATIONS.md:21` |
| Doc references | `OIDC`/`SSO` in **15 .md files / 33 lines** |
| Source code (STAYS) | `tenancy/oidc.py` (70 lines; `:1` "OIDC/SSO scaffolding (F7)", `:58-60` "protocol structure only"); `tenancy/rbac.py:8` `has_permission`, `:29` `check_permission` (**0 production callers**, F-03); `core/config.py:119-124` five `oidc_*` settings (`oidc_client_secret` is `SecretStr`); scopes `research:submit/read`, `control:admin` (`security/api_tokens.py:30-33`) |
| Deps | **No OIDC/JWT/SAML library** in `pyproject.toml` or `uv.lock` (PKCE uses the stdlib) |
| Tests | `tests/unit/test_tenancy.py:54,60,66,72` (4 local OIDC structure tests; `test_pkce` is weak) |
| Security implication | Feature 14 removal ≠ F-03 removal. **P0-4 (RBAC on existing roles) stays required.** OIDC remains *structure-only, unverified* (evidence C12) |

### Feature 17 → F7 Audit & Compliance expansion
| Aspect | Evidence |
|---|---|
| Roadmap definition | `docs/architecture/MULTI_TENANT_ARCHITECTURE.md:36-38` "Audit & lifecycle: audit logs; tenant data export and deletion"; `NINE_FEATURE_IMPLEMENTATION_PLAN.md:13` |
| Doc references | "compliance" appears in 1 .md line. Audit/export/deletion text is spread across the F7 docs |
| Source code (STAYS) | `tenancy/audit.py:11` `record_audit` (**0 production callers**, F-05); table `adr_audit_logs` (`alembic/versions/0003_tenants_and_rls.py:69`); Control API append-only JSONL audit (`control/runtime.py:194`), `GET /control/audit` (`control/api.py:283`); `export_tenant`/`delete_tenant` (above) |
| Deps | none |
| Tests | `test_tenancy.py` (export/delete), `test_f7_security.py` (3) |
| Security implication | Per **U-3**, P0-5 = **security events only** (auth failures, authorization denials, permission violations, tenant-isolation violations, security-sensitive admin actions). Compliance reporting, retention and export/deletion APIs are removed from Future Scope |

### Feature 18 → Org-admin console
| Aspect | Evidence |
|---|---|
| Roadmap definition | **None.** No planned item exists. Nearest text: `docs/policies/PROVIDER_SELECTION_AND_SPENDING_POLICY.md:37` and `docs/architecture/AI_PROVIDER_ARCHITECTURE.md:137` ("Org admins can set org-level restrictions…"), 2 lines in total |
| Source code | none (`rg -i 'org[_ -]?admin|admin console' src` = 0) |
| Must NOT be confused with | the existing **Streamlit dashboard** (`dashboard/app.py`) and the **Control API admin routes** (`control/api.py`, `control:admin`). Both are existing features and are **preserved** |
| Deps | `streamlit` serves the existing dashboard, not Feature 18. Keep it |

## 4. Findings
| ID | Severity | Finding | Verified? |
|---|---|---|---|
| FS-01 | HIGH (governance) | Feature numbering 13/14/17/18 exists only in owner prompts, and the repo has no Feature Registry. The U-1 mapping is recorded only in box drafts | VERIFIED |
| FS-02 | MEDIUM | Future-Scope removal is drafted (14 docs) but **not applied**. U-5 is pending, so the repo roadmap still lists F9/OIDC/audit-lifecycle | VERIFIED |
| FS-03 | MEDIUM | Stale F9/SaaS wording also lives in docs outside the 14 drafts (`PHASE4_F5/F6` specs tracked on main, `PHASE1_*` reports, `PHASE1_CORRECTION_CHECKLIST.md:11`). Evidence C9 | VERIFIED |
| FS-04 | INFO | No dependency is used only by the removed features | VERIFIED (pyproject + lock + imports) |
| FS-05 | INFO | Code linked to 13/14/17 is uncommitted and unreviewed (U-2 wording) | VERIFIED |

## 5. Verified vs unverified
VERIFIED: absence of 13/14/17/18 numbering; location of definitions; code presence and call-site counts. NOT VERIFIED: runtime behaviour of the OIDC/audit/export code; whether the laptop docs differ from this copy.

## 6. Recommendations (recommendations only)
1. Approve or adjust U-5 so the 14 drafts can be applied in a separately authorised step.
2. Decide whether to create a small Feature Registry doc that records the 13/14/17/18 → F-ID mapping (currently UNAVAILABLE).
3. Keep all existing code. Do not expose provisioning/export/delete until P0-4 and P0-5 are complete.

## 7. Blockers
- B-B1: U-5 is not approved, so the roadmap is still unchanged in the repo.
- B-B2: the owner must decide on extending U-5 to the PHASE4 specs and historical reports (C9).
