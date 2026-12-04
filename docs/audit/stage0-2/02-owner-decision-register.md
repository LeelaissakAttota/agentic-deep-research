# Stage 0.2 — Owner Decision Register

**Scope label:** box copy, not laptop. Records decisions **as given by the owner**. "Source" says where each was recorded. Nothing here is new authority.

## 1. Stage 0.2 decisions (t301u, 2026-12-04)
| ID | Decision (as given) | Explicit limits | Status | Actions taken | Source |
|---|---|---|---|---|---|
| D-01 | Stage 0 = **APPROVED — CONDITIONAL** | does **not** authorize P0–P6 | RECORDED | closure report (01) | owner prompt t301u |
| D-02 | U-5 = **HOLD — NOT APPROVED** | apply nothing; prepare full diff package with evidence per change; identify exact OIDC conflict; Features 13/14/17/18 must not be removed from docs | RECORDED | package (04), no file applied | owner prompt t301u |
| D-03 | chromadb = **APPROVED FOR CONTROLLED REMOVAL PLANNING ONLY** | no implementation; preserve `data/chroma.sqlite3` (do not open/touch); do not assume all 29 removable | RECORDED | analysis (07); each of the 29 checked individually | owner prompt t301u |

## 2. Earlier scope decisions (owner, U-series)
| ID | Decision | Status |
|---|---|---|
| U-1 | Feature mapping: 13 = F9 SaaS + SaaS profile; 14 = OIDC SSO + RBAC expansion; 17 = Audit & Compliance expansion; 18 = org-admin console | RECORDED |
| U-2 | F7 code "exists, uncommitted, pending independent review + owner acceptance" | RECORDED |
| U-3 | P0-5 = security events only | RECORDED |
| U-4 | keep tenant-bound tokens | RECORDED |
| U-5 | remove Features 13/14/17/18 from Future Scope docs (14-doc package) | **HOLD (D-02)** |

## 3. P0-2 design decisions (approved earlier, not yet implemented)
| ID | Decision | Implementation status (box copy) |
|---|---|---|
| D1 | `adr_app` LOGIN NOSUPERUSER NOBYPASSRLS, owns no tables; `adr_migrator` runs migrations | designed in 0006; runtime still `adr` (F-01): NOT IMPLEMENTED |
| D2 | local RAG fails closed | NOT IMPLEMENTED (S-07) |
| D3 | NULL-tenant rows quarantined | in 0006 design; applied state NOT VERIFIED |
| D6 | Alembic only; a DB at 0004 rejected | code present; NOT VERIFIED on a DB |
| D7 | one generic 403 | two competing implementations (F-09) |
| D8 | P0-3 first | order recorded |
| D9 | `adr_tenants`/`adr_users` admin-only | in 0006 design; recorded defect on the current DB (REPORTED) |
| D10 | P0-4 after P0-2 | order recorded |
| — | D4, D5 | not restated in the box records read for this stage; NOT VERIFIED here |

## 4. Standing owner rules
PostgreSQL mandatory; SQLite not permitted. No chromadb. Keep `av>=12.0,<16`. No commit/push/PR/merge/deploy, no Alembic run, no live DB change, no destructive cleanup, no dependency/lock change, no secrets printed. Stop and ask when scope is unclear.

## 5. Decisions now requested (exact questions)
1. **U-5:** "Approve the 14-diff U-5 package as is, approve with changes (name them), or keep HOLD?"
2. **O-1:** "Add the OIDC wording fix O-1 to `docs/KNOWN_LIMITATIONS.md:21` in the U-5 package?"
3. **C9:** "Option 1, 2 (recommended), 3 or 4?" (see 08 §6)
4. **F-09:** "Which 403 handler is kept: integration-worktree `_permission_denied` (recommended) or p0-3 `_permission`?"
5. **RLS Phase B/C:** "Approve running the 06 Phase B/C checks on a new disposable PostgreSQL database (no live DB)?"
6. **chromadb:** "After the laptop backup is verified, approve implementing 07 §5 steps 2–3 and 5–8 (dependency removal + re-lock), with code deletion excluded?"
7. **S-12:** "Approve moving the SQLite-based test to PostgreSQL (separate task)?"
8. **S-11:** "Approve the CI dependency audit covering all extras?"
9. **BK-02:** "Run the laptop backup prompt (03 §6) and send back its verify output?"

## 6. Proposed Decision Register entries
See `proposed-docs/DECISION_REGISTER.md` (proposed `docs/DECISIONS.md` Decisions 026–028; not applied).
