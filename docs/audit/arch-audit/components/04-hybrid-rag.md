# Component 4 — Hybrid RAG (BM25 + Vector + optional GraphRAG)

Scope: box copy, not laptop (wt primary).

| Part | Modules | Behaviour traced | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| BM25 | `rag/hybrid.py:21` `bm25_scores` (Okapi), `:41` `rrf` | pure Python over the whole candidate pool | EXISTS-COMPLETE | YES (via `rag/service.py:15,111`) | `test_rag*.py` (6) | VERIFIED |
| Vector | `rag/embedders.py` (sentence-transformers or fallback), `rag/index.py` `LocalIndex`, `rag/pg_store.py` `PgVectorStore` (pgvector, exact cosine, migration 0002) | `open_grounded_index` (`pg_store.py:196-228`): `pgvector` fail-closed, `auto` falls back to `LocalIndex` (S-07) | EXISTS | YES | `test_rag_backend_policy.py`, integration `test_rag_grounding_migration.py` | VERIFIED |
| Fusion | `RagService.search` `rag/service.py:101-121`: BM25 over `index.chunks(run_id)` (loads **all** chunks), vector top `VECTOR_POOL`=50 (`service.py:19`), RRF, optional reranker | — | EXISTS-COMPLETE | YES | `test_rag_reranking.py` | VERIFIED |
| GraphRAG / KG | `scale/graph.py` (local KG of report claims, sources, entities; deterministic entity extraction), `scale/graphrag.py` (neighbour expansion, Neo4j sync) | off by default (`ADR_GRAPH_RAG`); used only by the follow-up chat (`assistant/followup.py:162`), dashboard KB, CLI `graph-sync` | EXISTS (optional) | PARTIAL (chat/KB only) | `test_graphrag.py`, `test_scale_graph.py`, `test_graphrag_spanstore_edge_cases.py` | VERIFIED |
| Retired index | `rag/index.py:167` `PgVectorIndex` with runtime DDL (`:202-208`) still selectable via `open_index` (`:285`) | — | DEAD/FOOTGUN (F-13) | selectable | — | VERIFIED |

## Where RAG is used in the research path
`research_service.py:507-518`: if `rag.enabled and research_context`, hits are injected as `prior_work` labelled **"advisory, not evidence"**. `:554-557`: optional `auto_index` of the finished report. **RAG is off by default** (`rag/config.py:20`). It is **not** the evidence retrieval path of the research agents. Evidence comes from live tools or demo tools.

## Gaps vs architecture
1. Hybrid RAG is wired as **advisory prior-work + follow-up chat**, not as the core retrieval for research (architecture shows it between Orchestration and the Evidence Engine). HIGH design gap.
2. **S-07 (HIGH, conditional):** `auto` mode falls back to an untenanted local index under a tenant context.
3. **F-17:** dashboard/CLI use `build_service()` without a tenant (`dashboard/app.py:252-255`, `cli.py:139,168,190`).
4. **F-06/F-07:** no ANN (HNSW) for pgvector; benchmark uses synthetic vectors (recall "1.0 by construction"). REPORTED in the audit report; ANN absence VERIFIED (no HNSW in `rag/`).
5. **Scale hot spot:** BM25 loads every chunk for each query (`service.py:106`). Fine for small corpora.
6. GraphRAG and the KG have 0 tenant references (`rg -i tenant scale/graph*.py` = 0), and Neo4j sync is global.
7. **F-18:** `rag/pg_store.py:184` creates a new SQLAlchemy engine per service build (pool growth).
8. Retrieval quality evaluation exists only as an advisory CLI `rag-eval` and `evaluation/offline_eval.py`. No benchmark corpus.
