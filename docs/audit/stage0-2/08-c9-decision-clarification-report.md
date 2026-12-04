# Stage 0.2 — Task 0.2-06: C9 Decision Clarification Report

**Scope label:** box copy, not laptop. Quoted text below is copied **verbatim** from the earlier box review package. It is not paraphrased, and no new meaning is added. "C9" is an identifier from that package (`/workspace/adr-scope-plan/review/`). **It is not a repo ID** (repo IDs: F1–F9, F-01…F-18, P0-x, A-xx, G-xx).

## 1. Where C9 is defined (verbatim)
### 1.1 `review/CONFLICTS.md:65-71`
```text
## C9 — F9 gating on F7 vs removal of F9 from Future Scope
- `docs/project/PHASE1_FINAL_VERIFICATION_REPORT.md:46` — “RLS alone is explicitly noted as insufficient; app-level authorization required. **F7 is the release gate for F9.**”
- `docs/project/PHASE1_FINDINGS_AND_GAPS.md:11` — “4. **F9 scheduled without F7 verification.** SaaS deployment cannot be validated without tenant isolation. Sequence correction required.”
- `docs/project/PHASE1_CORRECTION_CHECKLIST.md:11` — “- [ ] **F9 gating** — F9 cannot start until F7 tests pass. (NINE_FEATURE_IMPLEMENTATION_PLAN.md)”
- `docs/project/PHASE4_F5_IMPLEMENTATION_SPEC.md:5` — “**Primary dependency:** F7 Multi-Tenant Isolation & SSO (release gate for SaaS; tenant filter must be available for tenant-scoped HNSW).”
- `docs/project/A11_A07_INDEPENDENT_ACCEPTANCE_REVIEW.md:48` — “- F9 remains not started and blocked.”
- **Contradiction / proposed resolution:** New contradiction created by the scope change: these docs still schedule/gate F9. Drafts fix this only in the 14 in-scope docs (01, 02, 03, 07, 08, 10). The rest are historical or Phase 4 specs and are LEFT UNRESOLVED pending U-5 scope extension (see SCOPE_CHECK).
```
### 1.2 `review/display/evidence.md:102-104` (scan definition and the question it answers)
```text
## C9 — Documents outside the 14 that still reference F9 / SaaS / OIDC SSO / SAML / export-deletion / org-admin / multi-tenant

Scan: every `*.md` in the extract (main root, integration worktree, `adr-p0-4-f03`; Hermes/OpenCode/P0-3 worktrees hold byte-identical copies of root files and add nothing), excluding the 14. Regex: F9, Public SaaS, SaaS, SAML, OIDC, SSO, export/deletion, org-admin, org admin, admin console, Admin Dashboard, multi-tenant. 'SaaS profile', 'compliance export' and 'org-admin console' as phrases: **0 hits outside the 14** (only 'org admin' inside the two provider docs that ARE in the 14). Column 5 asks: does the reference create an ACTIVE roadmap dependency (gate/blocker/sequence) on a REMOVED capability?
```
### 1.3 `review/display/evidence.md:156-160` (row count, extra hits, verdict)
```text
Rows: 47. Also (no SaaS/OIDC terms but relevant): `docs/project/PHASE4_F8_IMPLEMENTATION_SPEC.md:5,157,164` depend on F7 tenant isolation only (retained).

Weak/incidental hits also reviewed (no dependency; not tabled above because the matched term is in the long tail of the line): `docs/DECISIONS.md:145` (each user *or organization* chooses providers/limits — policy statement, relates to org-level config that stays), `docs/FINAL_VALIDATION_REPORT.md:65` (deferred capabilities), `docs/architecture/FINAL_SYSTEM_ARCHITECTURE.md:147` (tenant/project isolation 'partially implemented'), `docs/architecture/MULTIMODAL_ARCHITECTURE.md:44,58` ('nullable until F7', 'pre-F7 safe' — keeps F7 retained), `internal-docs/PROJECT_STATUS.md:308` (historical audit narrative). Answer: none creates an active dependency on a removed capability.

**Verdict C9:** No reference outside the 14 creates an active dependency on a *removed* capability: where F9 appears it is as a *dependent* of F7 (gate on F9), not a prerequisite of any retained task. Residual risk = stale wording that still *describes* F9/SaaS as planned: PHASE4_F5/F6 specs (tracked on main), PHASE1_* (historical), the unchecked `PHASE1_CORRECTION_CHECKLIST.md:11` item. Until U-5 is approved and extended, the same wording also remains in docs 01/02/03/07/08/10 themselves. Not silently resolved — listed in unresolved.md.
```
### 1.4 The owner decision request as originally recorded: `review/display/unresolved.md:15` (item 9)
```text
| 9 | **C9** stale F9/SaaS wording outside the 14: PHASE4_F5/F6 specs (tracked on main), PHASE1_* reports, unchecked `PHASE1_CORRECTION_CHECKLIST.md:11`; none is an active dependency on a removed item | evidence.md C9 | Owner decides whether to extend U-5 to the PHASE4 specs and add a pointer to historical reports |
```
### 1.5 Related follow-up list: `review/SCOPE_CHECK.md:41-44`
```text
## 4. Recommended follow-up (only if owner extends U-5 scope)
- PHASE4_F5/F6/F8 specs: replace 'release gate for SaaS' with tenant-bound wording.
- CAPABILITY_MATRIX.md / A11_A07 acceptance review: reconcile F7 status wording (CONFLICTS C1).
- Historical Phase 1 reports: keep as dated evidence; add a one-line pointer to the scope revision rather than edit.
```

## 2. The exact question for the owner (restated from 1.4, wording unchanged in meaning)
> **"Owner decides whether to extend U-5 to the PHASE4 specs and add a pointer to historical reports."**

So C9 is **two yes/no decisions** about the **scope of the U-5 documentation change**:
- **C9-a:** Should U-5 also cover `docs/project/PHASE4_F5_IMPLEMENTATION_SPEC.md` and `PHASE4_F6_IMPLEMENTATION_SPEC.md` (tracked on `main`), replacing "release gate for SaaS" wording with tenant-bound wording?
- **C9-b:** Should the historical reports (`PHASE1_*`, `A11_A07_INDEPENDENT_ACCEPTANCE_REVIEW.md`, `FULL_CODEBASE_AUDIT_REPORT.md`, `PHASE1_CORRECTION_CHECKLIST.md:11`) receive a one-line pointer to the scope revision instead of being edited?

C9 is **not** a security finding, and **not** a code or dependency question.

## 3. Evidence re-check (box copy, 2026-12-04)
| Item | Result | Class |
|---|---|---|
| The 5 CONFLICTS C9 quotes still exist at the cited lines in the integration worktree | re-read via the package source tree (unchanged; checksum identical) | VERIFIED |
| Rows in the evidence C9 table | 47 rows across 12 files: FULL_CODEBASE_AUDIT_REPORT 13, PHASE1_INDEPENDENT_REVIEW_REPORT 11, PHASE1_FINAL_VERIFICATION_REPORT 9, PHASE1_FINDINGS_AND_GAPS 3, PHASE4_F5 2, PHASE4_F6 2, A11_A07_INDEPENDENT_ACCEPTANCE_REVIEW 2, ROADMAP 1 (+1 copy in p0-4), PHASE1_DOCUMENTATION_CORRECTIONS_REPORT 1, PHASE1_CORRECTION_CHECKLIST 1, CAPABILITY_MATRIX 1 | VERIFIED |
| Any active dependency on a removed capability | none (package verdict, §1.3) | REPORTED (earlier box analysis; re-read, not re-scanned) |
| Exact stale lines in the PHASE4 specs | F5 `:5` "(release gate for SaaS; …)", F5 `:160` "…for SaaS-grade tenant isolation.", F6 `:5` "…tenant path scoping in SaaS…", F6 `:148` "- F7 tenant context for SaaS.". F8 (`:5,157,164`) has **no** SaaS wording; it depends on F7 only, so it is not needed even though `SCOPE_CHECK.md:42` lists it | VERIFIED (rg on box copy) |
| PHASE4 specs tracked on `main` | yes (`git diff --stat e6d78cc ba974cf`: 4 PHASE4 files) | VERIFIED |

## 4. Implications
- U-5 is **HOLD** (D-02). Whatever is chosen for C9, **nothing is applied now**. The answer only changes the size of the future U-5 package.
- PHASE4 specs are **tracked on main**. Editing them means a change to committed files (a future commit), unlike 13 of the 14 drafts, which edit untracked worktree files.
- Historical reports are dated evidence. Editing them rewrites the record. A pointer line keeps the record but still modifies the file.
- Leaving everything (Option 1) keeps stale "release gate for SaaS" wording that **describes** F9 as planned. Per the package verdict it creates **no active dependency**. Risk = reader confusion only.

## 5. Options
| Option | C9-a PHASE4 specs | C9-b historical reports | Files touched later | Pros | Cons |
|---|---|---|---|---|---|
| 1 — Keep U-5 at 14 docs | no | no | 0 extra | smallest change; history untouched | stale SaaS wording stays in 2 active specs |
| **2 — Extend to PHASE4 specs only (recommended)** | yes (F5 :5,:160; F6 :5,:148) | no; record the historical-report decision only in a new Decision Register entry | 2 tracked specs (4 lines) | active specs become consistent; history untouched | touches main-tracked files (needs commit approval later) |
| 3 — Specs + pointer lines | yes | one-line pointer in each historical report | 2 specs + ~8 reports | most consistent | modifies dated evidence; larger review |
| 4 — Defer C9 | — | — | 0 | no work now | question stays open |

**Recommendation: Option 2.** Draft the PHASE4 spec wording as **additional U-5 proposals** (not applied) and keep historical reports unedited, referenced from the Decision Register. This follows the earlier package's own split (`SCOPE_CHECK.md:42-44`).

## 6. Owner question (exact)
**"C9: Do you approve extending the U-5 proposal package (still on HOLD, nothing applied) to `PHASE4_F5_IMPLEMENTATION_SPEC.md` and `PHASE4_F6_IMPLEMENTATION_SPEC.md` (4 lines; F8 not needed), while leaving historical reports unedited — Option 1, 2, 3 or 4?"**
