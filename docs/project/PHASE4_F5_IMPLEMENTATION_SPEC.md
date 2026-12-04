# Phase 4 — F5 Implementation Specification: Advanced HNSW Vector Retrieval

**Status:** Preparation only. No implementation authorized or performed.  
**Branch snapshot:** `adr-completion-integration` at `e6d78cc` (2026-12-01).  
**Primary dependency:** F7 tenant isolation (tenant filter must be available for tenant-scoped HNSW in tenant-bound deployments).  
**Readiness conclusion:** PASS WITH LIMITATIONS.

## 1. Objective

Add an optional, benchmark-gated approximate-nearest-neighbor (ANN) retrieval path using pgvector HNSW while preserving exact cosine search as the default and fallback. HNSW must not become default without measured recall@k >= 0.95 and measurable latency improvement on a representative evaluation dataset.

## 2. Current capability assessment

### 2.1 Exact vector search evidence

| Component | File | Evidence |
|---|---|---|
| Local in-memory vector store | `src/deep_research/memory/vector_store.py` | `LocalVectorStore.search()` computes exact cosine similarity over all stored vectors; cached norms; `heapq.nsmallest` top-k. |
| Chroma local store | `src/deep_research/memory/vector_store.py` | `ChromaVectorStore` uses Chroma HNSW with `{"hnsw:space": "cosine"}`. This is a separate long-term-memory subsystem, not the report RAG path. |
| RAG local index | `src/deep_research/rag/index.py` | `LocalIndex.vector_search()` uses exact dot product; FAISS `IndexFlatIP` when installed, otherwise NumPy/pure Python. |
| RAG pgvector (legacy) | `src/deep_research/rag/index.py` | `PgVectorIndex.vector_search()` uses exact `<=>` ordering. |
| RAG pgvector (migration-backed) | `src/deep_research/rag/pg_store.py` | `PgVectorStore.vector_search()` uses exact `<=>` with dimension guard and tenant/session filters. |
| Benchmark harness | `src/deep_research/performance/benchmark.py` | Deterministic offline harness; median/p95; 25 reps baseline. |
| PG benchmark script | `scripts/benchmark_pgvector.py` | Exact cosine benchmark on PostgreSQL + pgvector; reports median/p95 and states recall@k = 1.0 for exact search. |
| RAG migration | `alembic/versions/0002_grounded_rag_chunks.py` | Creates `adr_rag_doc_chunks` with pgvector embedding and no ANN index. |
| RAG schema | `src/deep_research/persistence/schema.py` | `rag_doc_chunks` table and session index; no HNSW/IVFFLAT index. |

### 2.2 What is missing

- No HNSW or IVFFLAT index DDL/migration.
- No ANN query mode or operator configuration (`hnsw.ef_search`, `m`, `ef_construction`).
- No recall@k measurement harness or labeled evaluation dataset for RAG retrieval.
- No HNSW-specific latency comparison against exact search.
- No configuration switch to enable HNSW safely.
- No tenant-scoped HNSW filter integration (depends on F7).
- No migration/rollback plan for adding an ANN index to an existing table.

## 3. Recommended implementation order

1. Lock F7 tenant context and tenant filter semantics.
2. Add recall@k evaluation tooling and a representative dataset (offline, deterministic where possible).
3. Add exact-search baseline evidence using `scripts/benchmark_pgvector.py` and `performance/benchmark.py`.
4. Implement an opt-in HNSW mode behind configuration, default off.
5. Add a forward-only migration creating the HNSW index (possibly `CONCURRENTLY` outside transaction).
6. Run recall and latency benchmarks; compare against exact search.
7. Enable HNSW only if recall@k >= 0.95 and latency improves.
8. Keep exact search as fallback for low-recall or filtered queries.

## 4. Technical architecture

### 4.1 Retrieval modes

- `exact` (default): current `<=>` ordering.
- `hnsw` (opt-in): pgvector HNSW index with `ef_search` tuning.
- `auto` (future, only after evidence): choose HNSW for unfiltered/global queries and exact for tenant-filtered or small candidate sets.

### 4.2 Query behavior

- Preserve cosine score semantics (`1 - distance`).
- Preserve dimension guard (`vector_dims(embedding) = :d`).
- Preserve session/tenant filters.
- Preserve run_id filter.
- Preserve tie/ordering expectations where practical; ANN may reorder near-ties, so tests should allow bounded deviation only in HNSW mode.

### 4.3 Fallback behavior

Exact search must remain available:
- when HNSW is disabled;
- when HNSW index is absent;
- when query filters reduce candidate set below a threshold;
- when recall benchmark fails;
- when an ANN query errors or times out.

Fallback must be logged as an advisory event, not a silent rewrite.

## 5. Database and migration requirements

- PostgreSQL + pgvector only.
- New migration after F7 tenant migration (`0003_tenants_and_rls`).
- Add nullable tenant column to `adr_rag_doc_chunks` (already planned in F7 migration).
- Add HNSW index, for example:
  - `CREATE INDEX CONCURRENTLY ... ON adr_rag_doc_chunks USING hnsw (embedding vector_cosine_ops) WITH (m = ..., ef_construction = ...)`.
- Migration must be additive and non-destructive.
- Downgrade remains no-op by project policy.
- Index creation must not block production writes; use concurrent creation where supported.
- Tenant-filtered HNSW may require composite/partial index strategy; validate before implementation.

## 6. Configuration requirements

Proposed environment variables (names subject to owner approval):
- `ADR_RAG_HNSW_ENABLED` (default false)
- `ADR_RAG_HNSW_M` (default TBD, e.g. 16)
- `ADR_RAG_HNSW_EF_CONSTRUCTION` (default TBD, e.g. 64)
- `ADR_RAG_HNSW_EF_SEARCH` (default TBD, e.g. 40)
- `ADR_RAG_HNSW_MIN_ROWS` (optional threshold for index use)
- `ADR_RAG_SEARCH_MODE` (`exact` default, `hnsw`, future `auto`)

## 7. Recall and latency evaluation

### 7.1 Dataset

- Representative RAG chunks from saved reports or deterministic synthetic vectors.
- Include multiple embedding dimensions and models.
- Include tenant/session/run filters if F7 is available.

### 7.2 Ground truth

- Exact top-k from current exact search.

### 7.3 Metrics

- Recall@k for k in configured values.
- Median and p95 latency.
- Index build time and size.
- Memory usage.

### 7.4 Acceptance

- Recall@k >= 0.95 on representative dataset.
- Measurable latency improvement for HNSW.
- Exact search remains available.
- HNSW not default without benchmark evidence.

## 8. Security considerations

- Tenant isolation must be preserved in every ANN query.
- No cross-tenant vector leakage.
- Index parameters must not expose tenant data.
- Migration must not weaken RLS policies.
- Benchmark datasets must not contain secrets or private tenant data unless explicitly approved.

## 9. Test strategy

- Unit tests for configuration parsing and fallback selection.
- Parity tests: HNSW result IDs/scores within accepted recall threshold vs exact.
- Migration tests on a disposable PostgreSQL with pgvector.
- Tenant isolation tests for filtered ANN queries (F7 dependency).
- Benchmark tests remain environment-gated and do not assert machine-specific timing thresholds.
- Full quality gates after implementation.

## 10. Risks and blockers

- HNSW recall may fall below 0.95 on this dataset; exact remains default.
- Tenant-filtered ANN can be slower than exact search on small candidate sets.
- Migration/index creation may be expensive on large tables.
- F7 not complete; tenant-scoped HNSW cannot be fully validated.
- Optional pgvector version differences may affect parameters.
- Benchmark environment variability.

## 11. Dependencies

- F7 tenant context and tenant filters.
- pgvector availability and migration 0002.
- Embedding model stability.
- Existing exact search implementation.

## 12. Estimated complexity

- Medium to large (M-L): requires migration, benchmarking, tuning, and tenant-aware validation.
- Not implementable safely without F7 tenant isolation for tenant-bound deployments.
- Self-hosted exact-only path can proceed earlier if owner approves.
