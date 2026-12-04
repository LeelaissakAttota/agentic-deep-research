# Stage 0.2 — Stage 0 Closure Report

**Scope label:** box copy, not laptop. Source analysed: `/workspace/adr-scope-audit` (extracted from the laptop zip; read-only throughout). Date: 2026-12-04 (box clock is UTC; times below are labelled).
**Executive verdict: CONDITIONAL.** Stage 0 is closed as **APPROVED — CONDITIONAL** (D-01). **This does not authorize P0–P6.** Stage 0.2 deliverables are complete and wait for owner review.

## 1. Owner decisions recorded (detail in `02-owner-decision-register.md`)
| ID | Decision | Effect in this stage |
|---|---|---|
| D-01 | Stage 0 = APPROVED — CONDITIONAL | closure recorded. P0–P6 remain NOT STARTED |
| D-02 | U-5 = HOLD — NOT APPROVED | nothing applied. Full proposed diff package plus OIDC conflict prepared (04). Features 13/14/17/18 still referenced (14/14 diffs pass the term-preservation check) |
| D-03 | chromadb = controlled removal **planning only** | plan only (07). No dependency/lock/code change. `chroma.sqlite3` not opened or touched |

## 2. Conditions attached to the closure (all open)
| # | Condition | Status | Evidence |
|---|---|---|---|
| C-1 | Box copy vs laptop differences resolved (e.g. untracked count 77 box vs 86 laptop record) | **UNRESOLVED** | §3 |
| C-2 | Laptop integration worktree backed up and verified | **BLOCKED** (laptop offline). Prompt ready (03 §6) | BK-02 |
| C-3 | F-01/S-07 blockers handled in P0-2 with runtime evidence | OPEN, plan ready | 05, 06 |
| C-4 | U-5 decision (approve / adjust) | HOLD | 04 |
| C-5 | C9 scope decision | OPEN | 08 |
| C-6 | No test run claimed | Holds: **no tests were run** in Stage 0 or 0.2 | — |

## 3. Task 0.2-01 — Repository identity (box copy)
| Item | Value | Class |
|---|---|---|
| Root | `/workspace/adr-scope-audit` (box). Laptop origin path per worktree gitdir: `C:/Users/leela/Desktop/My Projects/agentic-deep-research` | VERIFIED (box) |
| Remote | `origin https://github.com/LeelaissakAttota/agentic-deep-research.git` | VERIFIED |
| main HEAD | `ba974cf8387a292926fb1290809ff26a2a6223f0` = `e6d78cc` + 4 PHASE4 docs | VERIFIED |
| Base commit | `e6d78cc` 2026-12-01 02:43:35 +0530 (02:43 IST) "fix: audit closeout — citation ids, control lifespan, pgvector CI (#37)" | VERIFIED |
| Worktrees (9), all branch tips `e6d78cc` | adr-completion-integration, adr-hermes-h1-media, adr-hermes-h2-citations, adr-hermes-h3-devops, adr-opencode-a03, adr-opencode-a05, adr-opencode-a06, adr-p0-3-f09, adr-p0-4-f03 | VERIFIED |
| Worktree `.git` files | point to Windows paths. `git status` cannot run on the box; state reconstructed with `hash-object` (no `-w`), `ls-tree`, `check-ignore --no-index` | VERIFIED |
| Integration worktree state | 40 modified + 77 untracked (box reconstruction) vs **86** untracked entries in the laptop record | **conflict UNRESOLVED** (not silently reconciled) |
| Laptop live state (uncommitted edits after the zip, stashes, DB) | unknown | BLOCKED |
| Audit tree unchanged | file-list + content checksum `d543856106127ddac096ee7efca42bafc818aecf8f590db395d8737c7cf34d47`, 5787 files, identical before Stage 0, after Stage 0, after the backup, and at the end of 0.2 | VERIFIED |

## 4. Stage 0.2 task results
| Task | Result | Deliverable | Class |
|---|---|---|---|
| 0.2-01 repo identity | done; box vs laptop UNRESOLVED | this doc §3 | VERIFIED / BLOCKED (laptop) |
| 0.2-02 backup | `/workspace/adr-backups-box/20261204T071636Z-integration-worktree/`, 597 files, `sha256sum -c` 597/597 OK (copy and tar) | 03 | VERIFIED |
| 0.2-03 finding evidence | F-01, S-07, F-03, F-04, F-05, F-09, S-08, S-09, S-11, S-12, plus new S-13 | 05 | per finding |
| 0.2-04 PG RLS plan | Phase A read-only SQL (A1–A11); Phase B/C need a disposable DB and approval | 06 | plan only; nothing run |
| 0.2-05 chromadb | 29/29 removable per lock graph; 57 stay; parity, rollback, preservation plans | 07 | VERIFIED (static) |
| 0.2-06 C9 | original question quoted; 4 options; recommend Option 2 | 08 | VERIFIED (quotes) |
| Docs governance | proposals only | `proposed-docs/` | not applied |
| Tracker | proposed | 09 | — |

## 5. Risks carried forward
| ID | Sev. | Risk | Affected | Resolution |
|---|---|---|---|---|
| BK-02 | HIGH | no verified laptop backup of the authoritative worktree | laptop `.worktrees/adr-completion-integration` | run 03 §6 prompt |
| F-01 | HIGH | runtime as superuser `adr` bypasses RLS | `docker-compose.yml:13,41`, CI | P0-2 per D1 |
| S-07 | HIGH (cond.) | tenant RAG `auto` falls back to an untenanted local index | `rag/pg_store.py:210,228` | P0-2 per D2 |
| F-03 | CRITICAL | RBAC has 0 production callers | `tenancy/rbac.py`, `api/main.py:582-586` | P0-4 |
| S-13 | MEDIUM | `adr_app` lacks SELECT on `alembic_version`/`schema_metadata` | `0006`, `persistence/migrations.py:89-120` | P0-2 verify (06 A7) |
| CH-01 | HIGH | chromadb 1.5.9 has 2 CRITICAL + 2 HIGH advisories, no fix | `pyproject.toml:60` | D-03 implementation after the gates |
| C-1 | MEDIUM | box/laptop divergence | all findings | laptop re-check |
