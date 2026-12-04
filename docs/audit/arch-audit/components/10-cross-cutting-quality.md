# Cross-cutting: code-quality hot spots, dead code, duplicates

Scope: box copy, not laptop (wt). Method: Python `ast` scan (`work/ast_scan.py`). LOC = non-blank, non-comment lines. CC = approximate cyclomatic complexity (branches + boolean ops; radon not installed). Importers = static `import`/`from` (incl. lazy imports), so string-based/dynamic loading is not counted. VERIFIED (static).

Totals: wt 206 modules / 32,138 LOC; main 191 modules / 29,904 LOC. wt-only modules: `tenancy/*` (10) and `models/capabilities.py` + 4 native provider gateways.

## Largest modules
| Module | LOC | Max CC | Worst function (line) |
|---|---|---|---|
| `src/deep_research/dashboard/app.py` | 1477 | 30 | `page_learning` (:470, 77 lines) |
| `src/deep_research/core/orchestration/master_research_orchestrator.py` | 1198 | 18 | `_source_row` (:1253, 31 lines) |
| `src/deep_research/dashboard/core.py` | 1155 | 33 | `verification_stats` (:1404, 51 lines) |
| `src/deep_research/api/research_service.py` | 942 | 30 | `submit` (:483, 111 lines) |
| `src/deep_research/tools/web_tools.py` | 638 | 17 | `_run_backend` (:479, 64 lines) |
| `src/deep_research/export/__init__.py` | 613 | 45 | `parse` (:166, 73 lines) |
| `src/deep_research/models/free_stt_router.py` | 595 | 11 | `_parse_stt_json` (:226, 68 lines) |
| `src/deep_research/api/main.py` | 526 | 17 | `_forwarded_client_ip` (:160, 48 lines) |
| `src/deep_research/control/runtime.py` | 508 | 13 | `gate` (:360, 37 lines) |
| `src/deep_research/core/agents/report_agent.py` | 504 | 45 | `generate_report` (:104, 285 lines) |
| `src/deep_research/core/agents/live_research_agent.py` | 448 | 34 | `execute_task` (:115, 75 lines) |
| `src/deep_research/runtime/harness.py` | 448 | 11 | `_execute` (:247, 121 lines) |

## Most complex functions (CC ≥ 30)
| CC | Lines | Function |
|---|---|---|
| 45 | 285 | `deep_research/core/agents/report_agent.py:104` `generate_report` |
| 45 | 73 | `deep_research/export/__init__.py:166` `parse` |
| 45 | 51 | `deep_research/rag/chunking.py:130` `chunk_report` |
| 41 | 94 | `deep_research/verification/quality_evaluation.py:69` `build_quality_evaluation` |
| 35 | 95 | `deep_research/verification/coverage.py:360` `coverage_markdown` |
| 34 | 75 | `deep_research/core/agents/live_research_agent.py:115` `execute_task` |
| 34 | 64 | `deep_research/export/__init__.py:637` `_pptx` |
| 33 | 51 | `deep_research/dashboard/core.py:1404` `verification_stats` |
| 33 | 34 | `deep_research/learning/reflection.py:93` `collect_signals` |
| 32 | 102 | `deep_research/export/__init__.py:292` `chart_png` |
| 30 | 111 | `deep_research/api/research_service.py:483` `submit` |
| 30 | 84 | `deep_research/dashboard/app.py:1563` `page_settings` |
| 30 | 77 | `deep_research/dashboard/app.py:470` `page_learning` |

## Dead / orphaned modules (0 production importers, not an entry point)
`core/agents/coordination.py`, `core/agents/deterministic_research_agent.py` (shim), `domain/research/research_result.py`, `domain/research_objective.py`, `evidence/citation.py`, `models/routed_gateway.py`, `persistence/pitr.py`, `performance/regression.py`, `tools/mcp_adapter.py`; public functions with 0 callers: `tenancy/rbac.py` (F-03), `tenancy/audit.py` (F-05), `tenancy/oidc.py`, `tenancy/service.py`, `tenancy/jobs.py` (F-14). Entry-point modules (`api/main`, `control/server`, `dashboard/app`, `mcp_server`, `scale/worker`) are excluded.

## Duplicate / parallel implementations
| Area | Implementations | Note |
|---|---|---|
| FastAPI apps | `api/main.py` (research) vs `control/api.py` (control) | two auth models, two error paths |
| Audit | `tenancy/audit.py` → `adr_audit_logs` (unused) vs `control/runtime.py:194` JSONL (used) | F-05 |
| Vector stores | `memory/vector_store.py` (Chroma/JSON) vs `rag/index.py` LocalIndex vs `rag/pg_store.py` PgVectorStore vs retired `PgVectorIndex` | 4 stores |
| Migrations | Alembic 0001–0006 vs `persistence/migrations.py` runtime DDL vs aux-store runtime DDL (A-01) | D6 |
| 403 handler | wt `_permission_denied` vs p0-3 `_permission` | F-09 |
| Deterministic research agent | `demo/agent.py` vs shim `core/agents/deterministic_research_agent.py` | shim |
| Provider routing | `core/provider_wiring.py` + `models/provider_recovery.py` vs orphan `models/routed_gateway.py` | — |
| Citation model | `evidence/citation.py` (orphan) vs `report_agent._CitationBuilder` | — |

## SQLite references
Only `tests/unit/test_tenancy.py:124` (S-12). `assistant.db`/`learning.db` are logical ids mapped to PostgreSQL schemas (`persistence/pg_store.py:1-8`), not SQLite files. VERIFIED.
