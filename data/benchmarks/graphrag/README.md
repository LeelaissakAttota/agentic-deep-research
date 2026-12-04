# GraphRAG offline benchmark dataset

Small, synthetic and fully fictional (company and place names are invented) so it can ship in the
repository and run offline in CI. 16 short documents, 10 queries: 5 `direct` (answer shares words
with the query) and 5 `multi_hop` (answer is one entity hop away from what the query names).
Run: `uv run --no-sync -- python scripts/benchmark_graphrag.py`.
It is a regression signal for the retrieval code, not evidence of real-world quality.
