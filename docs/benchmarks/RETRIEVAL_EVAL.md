# Offline retrieval-quality evaluation (BM25 / vector / hybrid / GraphRAG)

Command (deterministic, offline; run 2026-12-05 from the repository root):

```bash
uv run --no-sync -- python scripts/eval_retrieval.py
```

Add `--out path/to/result.json` to also write the full JSON (per-query scores included); the default
prints only the Markdown table. The fixture is `tests/fixtures/retrieval_eval/corpus.json`,
`queries.json`, `qrels.json`.

## Method

- 30 short, hand-written documents on four topics (urban gardening, battery storage, bird migration,
  sourdough baking) and 15 queries: exact-term queries plus paraphrase queries whose wording avoids
  the judged documents' terms. Graded qrels use 3 (best), 2, 1 and 0 (explicit near-miss).
- Everything runs in memory using the same deterministic path the unit tests use:
  `HashingEmbedder(256)` (blake2b feature hashing of unigrams + bigrams), `LocalIndex`, and
  `RagService`. No network, model download, pgvector, database or Neo4j is involved.
- Modes: `bm25` = `bm25_scores` + `rank_by`; `vector` = exact local dot-product search on the
  normalized hashing vectors; `hybrid` = `RagService` RRF fusion of the two rankings (k=60);
  `graphrag` = the same fusion with `rag/kg.py`'s local entity-graph ranking as a third ranking.
  If that offline path cannot be built, the mode is reported as `skipped: reason` instead of failing.
- Fixed seed (`random.seed(0)`; no RNG is actually consumed). Two runs produce byte-identical JSON.
- Metrics, macro-averaged over all 15 queries: grade >= 1 counts as relevant for `recall@k`,
  `precision@k` and `mrr@10`; `ndcg@10` uses exponential gains `2**grade - 1` and a grade-aware
  ideal ranking. `ms/query` is mean wall-clock time of the ranking call (`time.perf_counter`,
  observation only — no pass/fail threshold, Decision 023). Latency is opt-in via
  `evaluate(..., measure_latency=True)` (set by the CLI) so repeated default calls remain
  byte-identical. Values are rounded to four decimals.

## Measured table

documents=30 queries=15 embedder=hashing-256 seed=0

| Mode | recall@5 | recall@10 | precision@5 | precision@10 | MRR@10 | nDCG@10 | ms/query |
|---|---:|---:|---:|---:|---:|---:|---:|
| bm25 | 0.7889 | 0.7889 | 0.5811 | 0.5713 | 0.9333 | 0.8898 | 0.1161 |
| vector | 0.6556 | 0.7222 | 0.1867 | 0.1067 | 0.7041 | 0.7076 | 13.8024 |
| hybrid | 0.7556 | 0.8444 | 0.2133 | 0.1267 | 0.8667 | 0.8627 | 0.9468 |
| graphrag | 0.7556 | 0.8444 | 0.2133 | 0.1267 | 0.8667 | 0.8627 | 1.9465 |

Re-run 2026-12-06 at the ADR-FV-04/07 baseline with precision and latency columns added; quality
values differ from the 2026-12-05 table only in the 3rd–4th decimal (dependency updates merged in
#55; not investigated further). `ms/query` is machine-specific and is a measurement, not a target.

## Honest caveats

- This is a tiny synthetic fixture with hand-assigned qrels, not a real search workload. The
  ranking differences reflect short documents and one person's relevance judgements.
- `HashingEmbedder` is deterministic and dependency-free but **not** a semantic embedder: it shares
  almost nothing with the production `all-MiniLM-L6-v2` or an API embedding model. Paraphrases are
  hard for both BM25 and hashing vectors here; a real embedder would change the vector/hybrid rows
  substantially.
- BM25's lead on recall@5/MRR/nDCG comes from exact terms being duplicated in short documents; it
  is not a claim that lexical retrieval beats hybrid in production.
- The local index is exact dot-product search (pure Python in the test environment; FAISS/numpy are
  optional and not installed with the `test` extra). No pgvector path is included here. The new
  `ms/query` column measures only this in-memory ranking call on one Windows 11 laptop — it is not
  end-to-end latency, not a production capacity claim, and not comparable across machines. Real
  pgvector HNSW recall and `EXPLAIN (ANALYZE, BUFFERS)` evidence is in
  `tests/integration/test_hnsw_index.py` and the deployment readiness report.
- These are retrieval-quality numbers only: no answering, citation gating or reranking is measured.

## GraphRAG verdict

The offline entity-graph path ran successfully (not skipped) but **tied hybrid exactly** on all four
metrics on this fixture: no measurable benefit. Keep GraphRAG **opt-in** (`ADR_RAG_KG` defaults to
false). Revisit only when a larger, production-like corpus with the real embedder shows it
measurably beating hybrid; this fixture is a regression guard, not that evidence.
