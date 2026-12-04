# Extra components (not in the t302u architecture): candidates to REMOVE, FREEZE or KEEP

Scope: box copy, not laptop (wt). These are **recommendations only**. Nothing removed. Any removal needs owner approval. U-5 is on HOLD and D-03 is planning only.

## A. Removal candidates (dead, orphaned or vulnerable)
| Item | Evidence | LOC | Recommendation | Class |
|---|---|---|---|---|
| chromadb + `ChromaVectorStore` | `memory/vector_store.py:117-147`; memory extra; 29 exclusive lock packages; 4 advisories | ~30 + 29 pkgs | REMOVE dependency (D-03 plan `/workspace/adr-stage0-2/07-…`); keep `LocalVectorStore` | VERIFIED |
| `rag/index.py` `PgVectorIndex` (retired, runtime DDL) | `:167-285` (F-13) | ~120 | REMOVE or restrict to tests | VERIFIED |
| `core/agents/deterministic_research_agent.py` | compat shim, 0 src importers | 22 | REMOVE after test import update | VERIFIED |
| `core/agents/coordination.py` (specialist delegation) | 0 src importers, 1 test | 168 | FREEZE or REMOVE (not wired) | VERIFIED |
| `models/routed_gateway.py` | 0 src importers, 4 tests | 166 | REMOVE or WIRE (it overlaps `provider_wiring` + `provider_recovery`) | VERIFIED |
| `evidence/citation.py` | 0 importers; duplicates the report-agent citation builder | 33 | REMOVE | VERIFIED |
| `domain/research/research_result.py`, `domain/research_objective.py` | 0 importers, 0 tests | 35 | REMOVE | VERIFIED |
| `persistence/pitr.py` | 0 importers, no entry point | 194 | FREEZE (P5 backup verification may use it) | VERIFIED |
| `performance/regression.py` | 0 src importers | 144 | FREEZE | VERIFIED |
| `tools/mcp_adapter.py` | 0 src importers | 49 | REMOVE or WIRE | VERIFIED |
| `persistence/migrations.py` legacy runtime DDL (`:24-54`, `migrate` `:128`) | duplicates Alembic | ~60 | FREEZE → remove after D6 is enforced | VERIFIED |

## B. SaaS / F9 / removed-feature items (U-5 HOLD: freeze, do not delete)
| Item | Feature | Evidence | Recommendation |
|---|---|---|---|
| `tenancy/oidc.py` | 14 (OIDC SSO) | 0 callers, structure-only | FREEZE (U-5 HOLD) |
| `tenancy/service.py` `export_tenant`/`delete_tenant` | 17 (compliance) | 0 callers | FREEZE |
| `tenancy/jobs.py` + `adr_jobs` table (0004) | 13 (SaaS jobs) | 0 callers | FREEZE |
| `adr_organizations`, `adr_invitations` tables (0003) | 18 (org admin) | defined only as table models (`tenancy/models.py:25,55`); used only by the orphaned `tenancy/service.py` (provision/export/delete, `:30,42-43,118-119`) | FREEZE |
| `render.yaml` public portfolio demo | 13-adjacent | offline demo blueprint | KEEP as demo or FREEZE (owner) |

## C. Product extras not in the architecture (KEEP / FREEZE: owner decision)
| Item | LOC | Wired? | Note |
|---|---|---|---|
| Control API + Streamlit dashboard as a second app | control 1,379 + dashboard 2,633 | YES | It *is* the Research UI and HITL surface today. KEEP, but it has no tenancy (A-02) |
| `assistant/` (chat, notes, reminders, kv, shares) | 652 | YES (dashboard) | personal-assistant features outside the architecture. FREEZE |
| `learning/` self-improvement (lessons, reflection, identity) | 567 | YES (opt-in) | not in the architecture. FREEZE (prompt-injection and tenancy surface) |
| Public share links `/share/{id}` | `control/api.py:409-443` | YES | KEEP with review |
| Clips (`control/clips.py`) | — | YES | FREEZE |
| A/B experiments `scale/experiments.py` | 103 | YES (opt-in) | FREEZE |
| Neo4j sync (`graph` extra) | in `scale/graphrag.py` | opt-in | FREEZE until GraphRAG shows measurable value (owner rule) |
| S3/MinIO artifact store, Redis/rq queue | `scale/storage.py`, `scale/queue.py` | opt-in | KEEP (P4/P6) |
| MCP server | 113 | entry point | KEEP or FREEZE |
| Social source tools (Reddit, HN, Bluesky, StackExchange, SEC) | in `tools/` (4,532 LOC total) | live mode | KEEP (API integrations) |

## D. Dependency weight (from Stage 0, re-read)
- `uv.lock`: 183 packages. **35 core closure**, 136 extras-only, 12 test.
- Exclusive per group: memory 29 (all chromadb), test 12, core 10, dashboard 8, export 6, ocr 5, media 4, s3 4, queue 2, graph 2, tracing 2, rag 1.
- Docker image = core only. Removing chromadb is the single largest weight reduction (29 packages).
