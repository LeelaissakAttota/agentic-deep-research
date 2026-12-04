# GraphRAG retrieval benchmark (offline)

Command: `uv run --no-sync -- python scripts/benchmark_graphrag.py` (box run 2026-12-04, deterministic).
Dataset: `data/benchmarks/graphrag/` - 16 fictional documents, 5 direct + 5 multi-hop queries.
Modes: BM25 only, vector only (hashing-256), hybrid (BM25 + vector, RRF) and hybrid + KG
(entity-graph ranking added to the RRF fusion, `ADR_RAG_KG=true`).

Documents: 16 · queries: 10 · embedder: hashing-256 · k=3

| Query type | Mode | recall@3 | MRR@10 | nDCG@3 |
|---|---|---|---|---|
| all | bm25 | 0.700 | 0.517 | 0.563 |
| all | vector | 0.700 | 0.644 | 0.626 |
| all | hybrid | 0.700 | 0.618 | 0.600 |
| all | hybrid_kg | 0.800 | 0.585 | 0.613 |
| direct | bm25 | 1.000 | 0.900 | 0.926 |
| direct | vector | 1.000 | 1.000 | 1.000 |
| direct | hybrid | 1.000 | 1.000 | 1.000 |
| direct | hybrid_kg | 1.000 | 0.900 | 0.926 |
| multi_hop | bm25 | 0.400 | 0.133 | 0.200 |
| multi_hop | vector | 0.400 | 0.289 | 0.252 |
| multi_hop | hybrid | 0.400 | 0.237 | 0.200 |
| multi_hop | hybrid_kg | 0.600 | 0.270 | 0.300 |

Reading the numbers honestly:
- KG ranking lifts multi-hop recall@3 from 0.40 (hybrid) to 0.60: answers one entity hop away are found.
- On direct queries it costs a little precision (MRR 1.00 -> 0.90) because entity matches are fused
  with equal weight. This is a tiny synthetic set and hashing embeddings, so it is a regression guard
  for the retrieval code, not a claim about real-world quality. Real-corpus evaluation is future work.
- `scripts/benchmark_pgvector.py` (synthetic latency/throughput) is unchanged and separate.

## Using it in the research path
`ADR_RAG_ENABLED=true ADR_RAG_RESEARCH_CONTEXT=true ADR_RAG_KG=true ADR_RAG_EMBEDDINGS=hashing`
(the demo compose profile sets these). Retrieval runs on the tenant-scoped pgvector store; the
entity graph is built only from that pool, and hits are injected as *advisory prior work*, never as
evidence. The report records `rag_context = {retrieval, kg, advisory_hits}`.
