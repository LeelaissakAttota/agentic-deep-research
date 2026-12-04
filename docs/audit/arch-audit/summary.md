# ADR code-level architecture audit — summary (t304u)

Scope: **box copy, not laptop** (`/workspace/adr-scope-audit`). Integration worktree = primary, uncommitted; main = `ba974cf`. Read-only static analysis: rg, wc and a Python `ast` scan. No installs, tests or network. Stage 0/0.2 findings were reused and re-checked against code. Date 2026-12-04.

## Verdict
The codebase (wt: 206 modules, 32,138 LOC; main: 191 / 29,904) **already implements most of the target architecture**: UI/API/CLI, the 5-agent orchestrator, BM25+vector hybrid RAG, optional GraphRAG, a 16-module evidence/verification pipeline, PostgreSQL + Alembic, HITL gates and multi-format export. The gaps are about **wiring, tenancy and reliability**, not missing modules:
1. RBAC is never enforced (F-03).
2. The DB role bypasses RLS (F-01).
3. RAG is advisory, not the evidence path.
4. HITL state is in memory.
5. Several subsystems are untenanted (A-02).
6. Scheduled automation and NAS are missing.

## Top 10 gaps by severity
| # | Sev. | Gap | Evidence |
|---|---|---|---|
| 1 | CRITICAL | Authorization not enforced (RBAC 0 callers) | `tenancy/rbac.py:8-33` (F-03) |
| 2 | CRITICAL | F-04 resume ownership fixed only in uncommitted wt code, unreviewed; main still open | `research_service.py:595-623` |
| 3 | HIGH | Runtime/CI as superuser → RLS bypass | `docker-compose.yml:13,41` (F-01) |
| 4 | HIGH | Tenant RAG `auto` falls back to untenanted local index | `rag/pg_store.py:210,228` (S-07) |
| 5 | HIGH | Security audit logging unwired | `tenancy/audit.py` 0 callers (F-05) |
| 6 | HIGH | HITL approvals/runs in memory only; lost on restart; no tenant | `control/runtime.py:525` |
| 7 | HIGH | Hybrid RAG is advisory prior-work only (off by default); no ANN | `research_service.py:507-518`; F-06 |
| 8 | MEDIUM-HIGH | 10 runtime-created aux tables outside Alembic, no RLS; break under a no-CREATE `adr_app` | `persistence/pg_store.py:76` (A-01) |
| 9 | MEDIUM | Control API, dashboard, export, KG, memory, learning untenanted | A-02, S-08, F-17 |
| 10 | HIGH (P6) | Scheduled research / continuous monitoring missing; NAS missing | no scheduler code; F6 spec only |

## Effort per architecture phase (rough, ASSUMPTION, 1 engineer-day units, excludes review wait)
| Phase | Main work driven by this audit | Effort |
|---|---|---|
| P0 Security | P0-1 review 1–2, P0-3 0.5–1, P0-2 (role switch, S-07, S-13, A-01 grants, apply 0006) 4–6, P0-4 2–3, P0-5 2–3, P0-6 2–3 | 12–18 (Stage 0 estimate holds; A-01 adds risk to P0-2) |
| P1 Core Platform Foundation | tenancy for control/dashboard/export (A-02), Alembic-only aux stores, dead-code removal, chromadb removal | 8–12 |
| P2 Core Research Engine | HITL persistence in PG, relational evidence/traceability, F-10 provider wiring, workflow/state recovery | 10–15 |
| P3 Advanced Intelligence | RAG into the evidence path, retrieval benchmark corpus, ANN, tenant-aware KG, GraphRAG value test | 10–15 |
| P4 Performance & Reliability | BM25 full-pool, engine-per-build (F-18), S3 fallback (F-15), retry/timeout review, hot-spot refactors | 8–12 |
| P5 Testing & Production Readiness | PG-backed E2E as restricted role, move SQLite test, CI extras audit (S-11), load tests, backup/PITR verification | 8–12 |
| P6 Automation | scheduler + continuous monitoring (new), worker reliability | 6–10 |

## Files
`architecture-gap-matrix.md`, `security-status.md`, `extra-components.md`, `summary.md`, `components/01…10-*.md`, `work/` (ast scan script + JSON, test map, tree snapshots).
