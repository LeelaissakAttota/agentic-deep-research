# Stage 0.2 — Updated Phase / Task Tracker (PROPOSED)

Proposed tracker. It is not written into the repo. Box copy, not laptop. Status as of 2026-12-04.

## 1. Stage tracker
| Phase | Status | Evidence | Next action |
|---|---|---|---|
| Stage 0 — Governance audit | **APPROVED — CONDITIONAL** (D-01) | `/workspace/adr-stage0/` 7 reports; tree checksum unchanged | close conditions C-1…C-5 (01 §2) |
| Stage 0.2 — Closure & decision execution | **COMPLETE — AWAITING OWNER REVIEW** | `/workspace/adr-stage0-2/` 9 deliverables + `proposed-docs/` | owner answers 02 §5 |
| P0 — Security blockers | NOT STARTED | — | needs owner approval after the laptop backup |
| P1 | NOT STARTED | — | — |
| P2 | NOT STARTED | — | — |
| P3 | NOT STARTED | — | — |
| P4 | NOT STARTED | — | — |
| P5 | NOT STARTED | — | — |
| P6 | NOT STARTED | — | — |

## 2. Stage 0.2 tasks
| Task | Status | Deliverable |
|---|---|---|
| 0.2-01 Repo identity | DONE (box/laptop diff UNRESOLVED) | 01 §3 |
| 0.2-02 Worktree backup (box) | DONE, VERIFIED 597/597 | 03 |
| 0.2-02b Laptop backup | BLOCKED (laptop) | 03 §6 prompt |
| 0.2-03 Finding evidence | DONE | 05 |
| 0.2-04 PG RLS plan | DONE (plan; not run) | 06 |
| 0.2-05 chromadb plan | DONE (planning only) | 07 |
| 0.2-06 C9 clarification | DONE, owner choice pending | 08 |
| Docs governance | PROPOSED, not applied | proposed-docs/ |
| U-5 package | PREPARED, HOLD | 04 |

## 3. P0 task queue (owner order; all NOT STARTED, each needs approval)
| Order | Task | Findings | Pre-requisite |
|---|---|---|---|
| 1 | P0-1 independent review of resume ownership | F-04 | laptop backup |
| 2 | P0-3 single generic 403 | F-09 | owner picks handler |
| 3 | P0-2 tenant context + RLS runtime | F-01, S-07, S-13, D1–D3, D6, D9 | 06 Phase A, then B/C on a disposable DB |
| 4 | P0-4 RBAC enforcement | F-03 | after P0-2 (D10) |
| 5 | P0-5 security-event audit | F-05, S-09, `record_audit` tenant transaction | U-3 |
| 6 | P0-6 | as defined in the existing plan (not restated here) | — |
| side | chromadb removal (D-03 implementation) | CH-01…CH-05 | laptop backup + approval |
| side | S-11 CI extras audit; S-12 SQLite test → PostgreSQL | S-11, S-12 | approval |

Effort for P0 (ASSUMPTION, from earlier estimate): about 12–18 working days.
