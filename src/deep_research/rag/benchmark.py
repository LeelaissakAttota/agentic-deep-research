"""Step 4: offline GraphRAG retrieval benchmark (BM25 vs vector vs hybrid vs hybrid+KG).

Deterministic and dependency-free: hashing embeddings, a local index in a
temporary directory, no network and no database. Metrics per mode and per
query type: recall@k, MRR@10 and nDCG@k.
"""

from __future__ import annotations

import json
import math
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from deep_research.memory.embeddings import HashingEmbedder
from deep_research.rag.chunking import Chunk
from deep_research.rag.config import RagSettings
from deep_research.rag.hybrid import bm25_scores, rank_by
from deep_research.rag.index import LocalIndex
from deep_research.rag.service import RagService, _terms

MODES = ("bm25", "vector", "hybrid", "hybrid_kg")
RUN_ID = "graphrag-bench"


def load_dataset(directory: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def rows(name: str) -> list[dict[str, Any]]:
        return [json.loads(line) for line in (directory / name).read_text(encoding="utf-8").splitlines() if line.strip()]

    return rows("corpus.jsonl"), rows("queries.jsonl")


def _metrics(ranked: Sequence[str], relevant: set[str], k: int) -> dict[str, float]:
    recall = len(set(ranked[:k]) & relevant) / len(relevant)
    mrr = next((1.0 / (i + 1) for i, d in enumerate(ranked[:10]) if d in relevant), 0.0)
    dcg = sum(1.0 / math.log2(i + 2) for i, d in enumerate(ranked[:k]) if d in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(k, len(relevant))))
    return {"recall": recall, "mrr": mrr, "ndcg": dcg / ideal if ideal else 0.0}


def run_benchmark(directory: Path, *, k: int = 3, dim: int = 256) -> dict[str, Any]:
    corpus, queries = load_dataset(directory)
    embedder = HashingEmbedder(dim)
    chunks = [
        Chunk(chunk_id=d["doc_id"], run_id=RUN_ID, kind="source", ord=i, text=d["text"], title=d["title"], citations=[i + 1])
        for i, d in enumerate(corpus)
    ]
    with tempfile.TemporaryDirectory(prefix="adr-graphrag-bench-") as tmp:
        index = LocalIndex(Path(tmp), embedder.name)
        index.replace_run(RUN_ID, chunks, embedder.embed([f"{c.title}. {c.text}" for c in chunks]), doc_hash="bench")
        base = dict(enabled=True, embeddings="hashing", hashing_dim=dim, index="local", top_k=len(chunks))
        services = {
            "hybrid": RagService(RagSettings(_env_file=None, kg=False, **base), embedder, index),  # type: ignore[call-arg, arg-type]
            "hybrid_kg": RagService(RagSettings(_env_file=None, kg=True, **base), embedder, index),  # type: ignore[call-arg, arg-type]
        }
        ids = [c.chunk_id for c in chunks]
        texts = [sorted(_terms(f"{c.title} {c.text}")) for c in chunks]
        per_query: list[dict[str, Any]] = []
        for q in queries:
            rankings = {
                "bm25": rank_by(ids, bm25_scores(_terms(q["query"]), texts)),
                "vector": [c.chunk_id for c, _ in index.vector_search(embedder.embed([q["query"]])[0], len(ids))],
                **{m: [h.chunk.chunk_id for h in svc.search(q["query"])] for m, svc in services.items()},
            }
            relevant = set(q["relevant"])
            per_query.append({"qid": q["qid"], "type": q["type"], **{m: _metrics(rankings[m], relevant, k) for m in MODES}})
    summary: dict[str, Any] = {}
    for group in ("all", "direct", "multi_hop"):
        rows = [r for r in per_query if group == "all" or r["type"] == group]
        summary[group] = (
            {m: {metric: round(sum(r[m][metric] for r in rows) / len(rows), 3) for metric in ("recall", "mrr", "ndcg")} for m in MODES}
            if rows
            else {}
        )
    return {
        "k": k,
        "embedder": embedder.name,
        "documents": len(corpus),
        "queries": len(queries),
        "summary": summary,
        "per_query": per_query,
    }


def to_markdown(result: dict[str, Any]) -> str:
    k = result["k"]
    lines = [
        f"Documents: {result['documents']} · queries: {result['queries']} · embedder: {result['embedder']} · k={k}",
        "",
        f"| Query type | Mode | recall@{k} | MRR@10 | nDCG@{k} |",
        "|---|---|---|---|---|",
    ]
    for group, modes in result["summary"].items():
        for mode, m in modes.items():
            lines.append(f"| {group} | {mode} | {m['recall']:.3f} | {m['mrr']:.3f} | {m['ndcg']:.3f} |")
    return "\n".join(lines)


__all__ = ["MODES", "load_dataset", "run_benchmark", "to_markdown"]
