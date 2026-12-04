# Stage 0 — Final Governance Report: Scope & Dependency Governance

**Scope label:** all findings are **[box copy, not laptop]**. Source: `/workspace/adr-scope-audit`, a read-only extract of `C:\Users\leela\Desktop\My Projects\agentic-deep-research`. The laptop is offline; auditing this copy was approved by Leela. **READ-ONLY. No test, install, DB or alembic action. Nothing applied, staged or committed.**
**Date:** 2026-12-04 (IST) · Auditor: Grok Bot (independent) · Companion reports: architecture, feature scope, security, dependency, impact analysis, PostgreSQL (all in `/workspace/adr-stage0/`).

## 1. Executive verdict
**STAGE 0: CONDITIONAL — NOT READY to start P0–P6 implementation until the owner gates in §8 are cleared.**
- The audit found no hidden SaaS/SSO/compliance/admin-console code to remove, and **no dependency serves only the removed features**. The scope reduction is therefore **safe for code and dependencies**.
- **Future-Scope removal is not done in the repo:** the drafts exist, but U-5 is not approved.
- Security controls are **preserved**, but the tenant layer is **uncommitted, partially wired, and unverified at runtime**. F-03 and F-05 are still open. A new gap was found: the D2 local-RAG fallback drops the tenant (S-07).
- Production code is **PostgreSQL-only**, but SQLite survives in one test, in chromadb, and in local data files. **chromadb violates the owner rule and carries 2 CRITICAL + 2 HIGH unfixed advisories.**

## 2. Methodology
Root verification (`.git/HEAD`, refs, worktree metadata) → before/after file-list snapshot → per-file worktree reconstruction (no `git status`; the Windows gitdir prevents it) → static code reading with file:line evidence → `pyproject.toml` and `uv.lock` graph analysis → OSV.dev and PyPI free public reads → re-check of prior box work (`/workspace/adr-scope-plan/`). EVIDENCE (file:line, VERIFIED) is kept separate from RECORDED (quoted from repo docs, not re-run) and from ASSUMPTION.

## 3. Repository baseline
- `main` = `ba974cf` (= `e6d78cc` + 4 PHASE4 docs). 9 worktrees, all at `e6d78cc`.
- `adr-completion-integration`: 40 modified + 77 untracked files. These include `tenancy/` (10 files, 964 lines), migrations 0003–0006, native providers, the P0-1 fixes and P0-2 Steps 0–1. **Conflicting record:** the laptop records "86 entries". `git status` collapses directories, so the counts differ by method and are not resolved.
- `adr-p0-3-f09`: 1 modified + 3 untracked (F-09). `adr-p0-4-f03`: 2 docs only. OpenCode a03/a05/a06 and Hermes h1/h2 hold small overlapping edits. h3 is clean.

## 4. Four-feature scope audit (U-1 mapping; the numbers 13/14/17/18 appear nowhere in the repo)
| Feature | Maps to | Roadmap definition | Existing code (STAYS) | Deps | Removal state |
|---|---|---|---|---|---|
| 13 | F9 Public SaaS + SaaS profile | `NINE_FEATURE_IMPLEMENTATION_PLAN.md:20,33`; `DUAL_DEPLOYMENT_ARCHITECTURE.md:3,8,17,41` | `tenancy/service.py` provision/export/delete (test-only callers), `tenancy/jobs.py`, tenant-bound tokens (U-4) | none | drafted, not applied |
| 14 | F7 OIDC SSO + RBAC expansion | `NINE_FEATURE_IMPLEMENTATION_PLAN.md:13,31`; `KNOWN_LIMITATIONS.md:21` | `tenancy/oidc.py` (structure-only), `tenancy/rbac.py` (0 callers), `core/config.py:119-124` | none (no OIDC/JWT lib) | drafted, not applied. P0-4 stays |
| 17 | F7 Audit & Compliance expansion | `MULTI_TENANT_ARCHITECTURE.md:36-38` | `tenancy/audit.py:11` (0 callers), `adr_audit_logs` (0003:69), Control JSONL audit | none | drafted, not applied. P0-5 = security events only (U-3) |
| 18 | Org-admin console | none (only `PROVIDER_SELECTION_AND_SPENDING_POLICY.md:37`, `AI_PROVIDER_ARCHITECTURE.md:137`) | none. The Streamlit dashboard and Control API are existing features, preserved | streamlit kept | drafted annotation, not applied |

## 5. Security preservation: top findings
| ID | Sev | State |
|---|---|---|
| F-01 RLS wiring | HIGH | PARTIAL. wt wires `tenant_transaction` into the repo and RAG, but the runtime role is owner/superuser in compose/CI. `adr_tenants` was readable without context (recorded) |
| F-02 RAG leakage | CRITICAL→PARTIAL | the tenant is passed on the PG path (`research_service.py:146,508,555`). **S-07:** the `auto` fallback to an untenanted `LocalIndex` (`rag/pg_store.py:228`) drops the tenant. D2 is not implemented |
| F-03 RBAC | CRITICAL | OPEN, 0 callers |
| F-04 Resume ownership | CRITICAL | remediated in code (wt), unreviewed |
| F-05 Audit | HIGH | OPEN, 0 callers |
| F-09 403 | MEDIUM | remediated twice (wt `error_handlers.py:178`, p0-3 `:136`); absent on main |
| S-08 / S-09 / S-12 | LOW–MEDIUM | shared memory vector store; self-asserted `X-Operator`; SQLite in the tenancy unit test |

## 6. Dependency inventory and removal recommendations
- 183 locked packages (39 direct / 144 transitive). Direct by primary class: REQUIRED 19 (+2 build tools), OPTIONAL 20, UNUSED — CANDIDATE 0. Secondary labels: VULNERABLE 1, POTENTIALLY REMOVABLE 1, OUTDATED 17 (minor/patch; `av` capped on purpose), NEEDS FURTHER INVESTIGATION 2.
- OSV: only `chromadb 1.5.9` is flagged (GHSA-f4j7-r4q5-qw2c CRITICAL, GHSA-36p7-vc44-83pf CRITICAL, GHSA-2wm9-hf6c-p5cr HIGH, GHSA-xph7-9rjv-w5fr HIGH; no fix).
- **Removal recommendation (approval required): drop `chromadb` from the `memory` extra.** This removes 29 lock packages, with no API or security coupling. `LocalVectorStore` is an existing fallback. One test mapping (`test_optional_features.py:18`) and the docs need a matching approved edit. `av>=12.0,<16` is kept. Nothing else is proposed.
- The CI A-11 gate (wt `quality.yml:126,151`) does not audit extras.

## 7. PostgreSQL verification
Production `src/` has 0 SQLite references and a fail-closed PG factory: **VERIFIED**. Main still runs runtime DDL; wt is Alembic-only (D6) but uncommitted. SQLite remains in `test_tenancy.py:124`, in chromadb, and in five git-ignored `data/*.sqlite|*.db|chroma.sqlite3` files (chroma modified 2026-12-02 18:14). RLS runtime is NOT VERIFIED, and the default DB user bypasses RLS.

## 8. Critical blockers
1. **U-5 not approved.** The 14 doc drafts are not applied, so Features 13/14/17/18 are still in the repo roadmap.
2. **All F7 and P0 code is uncommitted** in one worktree and has no independent review or owner acceptance (U-2). It is at risk of loss.
3. **No restricted-role RLS evidence.** Migration 0006 has never been recorded as applied.
4. **Owner decisions pending:** chromadb removal; the SQLite test; the `chroma.sqlite3` data; extending U-5 to the PHASE4 specs (C9).
5. **Laptop offline.** Everything is proven for the box copy only.

## 9. Recommended P0 execution sequence (owner-approved constraints D8, D10; Leela's order P0-1 → P0-3 → P0-2)
| Step | Work | Depends on | Effort (ASSUMPTION, 1 developer + free-model agent) |
|---|---|---|---|
| P0-1 | Finish and review F-02/F-04 in `adr-completion-integration` (incl. S-07 tenant-safe fallback hand-off to P0-2) | — | 1–2 days |
| P0-3 | Integrate the F-09 handler first (D8). Pick one implementation; keep the generic 403 body (D7) | P0-1 | 0.5 day |
| P0-2 | F-01 per D1–D10: finalise/apply 0006 on a disposable DB, `adr_app` runtime login + `adr_migrator`, D2 local-RAG fail-closed, D3 NULL quarantine, D9 admin-only tables, isolation tests **as a restricted role** | P0-3 | 4–6 days |
| P0-4 | F-03 RBAC for existing roles only (no SSO). Starts after P0-2 (D10) | P0-2 | 2–3 days |
| P0-5 | F-05 audit, security events only (U-3) | P0-4 | 2–3 days |
| P0-6 | E2E verification + consolidated report + owner acceptance gate | P0-1…P0-5 | 2–3 days |
| **Total** | | | **≈ 12–18 working days**, plus independent review. Later phases (M2 delivery → M3 release blockers → M4 Phase-2 completion → M5 Phase-4 F5/F6/F8 → M6 acceptance, per `REVISED_PLAN.md`) are not estimated here |
Pre-step (0.5 day): owner approves Stage 0, U-5 docs, the chromadb decision, and a backup of the uncommitted worktree.

## 10. Final governance matrix
| Requirement | Status | Evidence | Risk |
|---|---|---|---|
| Feature 13 removed from Future Scope | **BLOCKED** | U-1 approved; drafts 01–14 at `/workspace/adr-scope-plan/drafts/` not applied (U-5 pending); repo still has `NINE_FEATURE_IMPLEMENTATION_PLAN.md:20` "Phase 5 — Public SaaS deployment (F9)" | Roadmap still promises SaaS |
| Feature 14 removed from Future Scope | **BLOCKED** | same; `NINE_FEATURE_IMPLEMENTATION_PLAN.md:13,31` still list OIDC SSO | OIDC "tested" wording vs structure-only (C12) |
| Feature 17 removed from Future Scope | **BLOCKED** | same; `MULTI_TENANT_ARCHITECTURE.md:36-38` still lists export/deletion | P0-5 scope creep if not applied |
| Feature 18 removed from Future Scope | **BLOCKED** | no roadmap item exists; the annotation drafts for policy docs (`…SPENDING_POLICY.md:37`, `AI_PROVIDER_ARCHITECTURE.md:137`) are not applied | Low |
| Existing source code preserved | **PASS** | file-list checksum identical before and after the audit (box copy); no deletion proposed | Uncommitted code at risk outside this audit (ARCH-01) |
| Security controls preserved | **PASS** | no control modified or removed; inventory in the security report §3 | The controls themselves are PARTIAL (F-01/F-03/F-05 open, S-07) |
| Dependency audit complete | **PARTIAL** | pyproject + lock + usage + OSV + PyPI done; no installed env, no pip-audit, licences not reviewed | Laptop-installed versions unknown |
| Removal impact analysis complete | **PARTIAL** | full analysis for the single candidate (chromadb) on static evidence; runtime/test impact not executed | Fallback behaviour is an ASSUMPTION |
| PostgreSQL-only verified | **PARTIAL** | `src/` PG-only VERIFIED; SQLite in `test_tenancy.py:124`, chromadb, `data/*.sqlite|.db`; RLS runtime NOT VERIFIED | Superuser default bypasses RLS |
| Grok independent review complete | **PARTIAL** | static review of the box copy complete; no tests or DB; laptop not verified | Findings may lag the laptop |

## 11. Conflicting records reported (not resolved)
1. Worktree entry count: 86 (laptop record) vs 40 M + 77 untracked files (box, per-file).
2. F-01: "set only by `tenancy/jobs.py`" (`FULL_CODEBASE_AUDIT_REPORT.md:431`, 2026-12-03) vs current wt code (repo + RAG call `tenant_transaction`).
3. `adr_tenants` rows 204 (`P0-2_WORKING_NOTES.md:28`) vs 240 read (`:49`).
4. F-09: two implementations (wt vs p0-3).
5. `docs/ASSISTANT.md:5` (file) vs `docs/SCALE.md:142` (PostgreSQL-backed).
6. Carried over from the prior package: F7 status (C1), "restricted role" wording (C2), F1–F3 status (C5), test counts 2075 vs 2139 (C6/F-08), "Phase 3" naming (C8), OIDC tested vs structure-only (C12).

## 12. Final Stage 0 governance verdict
**CONDITIONAL / WAITING FOR OWNER APPROVAL.**
- Scope decision: **SAFE**. No code or dependency removal is needed for Features 13/14/17/18.
- Documentation removal: **BLOCKED on U-5**.
- Dependency governance: **one approval request** (chromadb).
- PostgreSQL-only: **PARTIAL** (test + optional dependency + local data).
- Security: **preserved, not yet sufficient**. P0-1 → P0-3 → P0-2 → P0-4 → P0-5 → P0-6 remains mandatory.
- **No P0–P6 implementation was started. No documentation change was applied. Stopping here for Leela's explicit approval.**
