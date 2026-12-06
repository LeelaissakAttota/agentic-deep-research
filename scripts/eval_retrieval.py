"""Measured, offline retrieval-quality evaluation: BM25 vs vector vs hybrid (RRF) vs GraphRAG.

Usage: uv run --no-sync -- python scripts/eval_retrieval.py [--fixture DIR] [--out FILE.json]

Everything runs in memory on the deterministic HashingEmbedder: no network, no model
downloads, no pgvector and no database. The GraphRAG mode is the kg.py offline entity
ranking added as a third RRF ranking; it is reported as "skipped: reason" if that path
cannot be built.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deep_research.memory.embeddings import HashingEmbedder  # noqa: E402
from deep_research.rag.chunking import Chunk  # noqa: E402
from deep_research.rag.config import RagSettings  # noqa: E402
from deep_research.rag.hybrid import bm25_scores, rank_by  # noqa: E402
from deep_research.rag.index import LocalIndex  # noqa: E402
from deep_research.rag.service import RagService, _terms  # noqa: E402

DEFAULT_FIXTURE = ROOT / "tests" / "fixtures" / "retrieval_eval"
MODES = ("bm25", "vector", "hybrid", "graphrag")
METRICS = ("recall@5", "recall@10", "precision@5", "precision@10", "mrr@10", "ndcg@10")
K_VALUES = (5, 10)
SEED = 0
RUN_ID = "retrieval-eval"


def load_fixture(directory: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, int]]]:
    """Read the fixture and fail loudly if a qrel points at an unknown query or document."""

    def rows(name: str) -> list[dict[str, Any]]:
        raw = json.loads((directory / name).read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(f"{name} must be a list")
        return [row for row in raw if isinstance(row, dict)]

    corpus = rows("corpus.json")
    queries = rows("queries.json")
    raw_qrels = json.loads((directory / "qrels.json").read_text(encoding="utf-8"))
    qrels = {str(qid): {str(doc): int(grade) for doc, grade in grades.items()} for qid, grades in raw_qrels.items()}
    if not corpus or not queries:
        raise ValueError("fixture needs a non-empty corpus and query set")
    doc_ids = [str(row["doc_id"]) for row in corpus]
    if len(doc_ids) != len(set(doc_ids)):
        raise ValueError("duplicate doc_id in corpus")
    query_ids = {str(row["qid"]) for row in queries}
    for qid, grades in qrels.items():
        if qid not in query_ids:
            raise ValueError(f"qrels reference unknown query {qid!r}")
        for doc_id in grades:
            if doc_id not in doc_ids:
                raise ValueError(f"qrels for {qid!r} reference unknown document {doc_id!r}")
    return corpus, queries, qrels


def relevant_docs(grades: Mapping[str, int]) -> set[str]:
    """Grade >= 1 counts as relevant; grade 0 is an explicit near-miss."""
    return {doc_id for doc_id, grade in grades.items() if grade >= 1}


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant) if relevant else 0.0


def precision_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    """Fraction of the top-k results that are relevant (0.0 for an empty cut-off)."""
    top = list(ranked[:k])
    return sum(1 for doc_id in top if doc_id in relevant) / len(top) if top else 0.0


def reciprocal_rank(ranked: Sequence[str], relevant: set[str], k: int = 10) -> float:
    for rank, doc_id in enumerate(ranked[:k], start=1):
        if doc_id in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: Sequence[str], grades: Mapping[str, int], k: int = 10) -> float:
    """nDCG with exponential gains 2**grade - 1 and a grade-aware ideal ranking."""

    def gain(grade: int) -> float:
        return float(2 ** max(0, grade) - 1)

    dcg = sum(gain(grades.get(doc_id, 0)) / math.log2(rank + 2) for rank, doc_id in enumerate(ranked[:k]))
    ideal = sorted((gain(g) for g in grades.values() if g > 0), reverse=True)[:k]
    idcg = sum(value / math.log2(rank + 2) for rank, value in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def score_ranking(ranked: Sequence[str], grades: Mapping[str, int]) -> dict[str, float]:
    relevant = relevant_docs(grades)
    raw = {
        "recall@5": recall_at_k(ranked, relevant, 5),
        "recall@10": recall_at_k(ranked, relevant, 10),
        "precision@5": precision_at_k(ranked, relevant, 5),
        "precision@10": precision_at_k(ranked, relevant, 10),
        "mrr@10": reciprocal_rank(ranked, relevant, 10),
        "ndcg@10": ndcg_at_k(ranked, grades, 10),
    }
    return {name: round(value, 4) for name, value in raw.items()}


def _service(embedder: HashingEmbedder, index: LocalIndex, count: int, *, kg: bool) -> RagService:
    settings = RagSettings(
        _env_file=None,
        enabled=True,
        embeddings="hashing",
        hashing_dim=embedder.dimension,
        index="local",
        top_k=min(50, max(max(K_VALUES), count)),
        kg=kg,
    )  # type: ignore[call-arg]
    return RagService(settings, embedder, index)


def evaluate(directory: Path, *, dim: int = 256, measure_latency: bool = False) -> dict[str, Any]:
    """Run all four modes over the fixture and return deterministic scores.

    Wall-clock latency is an observation, not a gate. It is opt-in so repeated
    calls used as a determinism check stay byte-identical.
    """
    random.seed(SEED)  # no RNG is used, but pin it so future additions stay reproducible
    corpus, queries, qrels = load_fixture(directory)
    embedder = HashingEmbedder(dim)
    chunks = [
        Chunk(
            chunk_id=str(row["doc_id"]),
            run_id=RUN_ID,
            kind="source",
            ord=i,
            text=str(row["text"]),
            title=str(row["title"]),
            doc_hash="fixture",
        )
        for i, row in enumerate(corpus)
    ]
    ids = [c.chunk_id for c in chunks]
    doc_texts = [sorted(_terms(f"{c.title} {c.text}")) for c in chunks]
    skipped: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="adr-retrieval-eval-") as tmp:
        index = LocalIndex(Path(tmp), embedder.name)
        indexed_text = [f"{c.title}. {c.text}" for c in chunks]
        index.replace_run(RUN_ID, chunks, embedder.embed(indexed_text), doc_hash="fixture")
        hybrid = _service(embedder, index, len(ids), kg=False)
        graph: RagService | None = None
        try:
            graph = _service(embedder, index, len(ids), kg=True)
        except Exception as exc:  # noqa: BLE001 - GraphRAG is strictly opt-in
            skipped["graphrag"] = f"{type(exc).__name__}: {exc}"

        per_query: list[dict[str, Any]] = []
        totals = {mode: {name: 0.0 for name in METRICS} for mode in MODES}
        latency_ms = {mode: 0.0 for mode in MODES}

        def timed(mode: str, fn: Any) -> Any:
            """Wall-clock retrieval time; observation only, never a pass/fail gate."""
            if not measure_latency:
                return fn()
            started = time.perf_counter()
            value = fn()
            latency_ms[mode] += (time.perf_counter() - started) * 1000.0
            return value

        for row in queries:
            qid, query, grades = str(row["qid"]), str(row["query"]), qrels[str(row["qid"])]
            rankings: dict[str, list[str]] = {
                "bm25": timed("bm25", lambda: rank_by(ids, bm25_scores(_terms(query), doc_texts))),
                "vector": timed(
                    "vector",
                    lambda: [chunk.chunk_id for chunk, _ in index.vector_search(embedder.embed([query])[0], len(ids))],
                ),
                "hybrid": timed("hybrid", lambda: [h.chunk.chunk_id for h in hybrid.search(query, k=len(ids))]),
            }
            if graph is not None:
                try:
                    rankings["graphrag"] = timed(
                        "graphrag", lambda: [h.chunk.chunk_id for h in graph.search(query, k=len(ids))]
                    )
                except Exception as exc:  # noqa: BLE001 - keep the other modes measurable
                    skipped["graphrag"] = f"{type(exc).__name__}: {exc}"
                    graph = None
            scores = {mode: score_ranking(rankings[mode], grades) for mode in rankings}
            per_query.append({"qid": qid, "type": str(row.get("type", "")), "relevant": len(relevant_docs(grades)), "metrics": scores})
            for mode, metrics in scores.items():
                for name, value in metrics.items():
                    totals[mode][name] += value

    available = [mode for mode in MODES if mode not in skipped]
    count = len(queries)  # guard: an empty query set averages to 0.0, never ZeroDivisionError

    def _avg(total: float) -> float:
        return round(total / count, 4) if count else 0.0

    summary = {mode: {name: _avg(totals[mode][name]) for name in METRICS} for mode in available}
    return {
        "fixture": str(directory),
        "embedder": embedder.name,
        "seed": SEED,
        "documents": len(corpus),
        "queries": len(queries),
        "k_values": list(K_VALUES),
        "modes": available,
        "metrics": summary,
        "latency_ms_per_query": (
            {mode: _avg(latency_ms[mode]) for mode in available} if measure_latency else {}
        ),
        "skipped": skipped,
        "per_query": per_query,
    }


def to_markdown(result: dict[str, Any]) -> str:
    latency = result.get("latency_ms_per_query", {})
    lines = [
        f"documents={result['documents']} queries={result['queries']} embedder={result['embedder']} seed={result['seed']}",
        "",
        "| Mode | recall@5 | recall@10 | precision@5 | precision@10 | MRR@10 | nDCG@10 | ms/query |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode in MODES:
        if mode in result["skipped"]:
            reason = str(result["skipped"][mode]).replace("|", "\\|")
            lines.append(f"| {mode} | skipped: {reason} | - | - | - | - | - | - |")
        elif mode in result["metrics"]:
            m = result["metrics"][mode]
            ms = f"{latency[mode]:.4f}" if mode in latency else "-"
            lines.append(
                f"| {mode} | {m['recall@5']:.4f} | {m['recall@10']:.4f} | {m['precision@5']:.4f} | "
                f"{m['precision@10']:.4f} | {m['mrr@10']:.4f} | {m['ndcg@10']:.4f} | {ms} |"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--out", type=Path, default=None, help="write the full JSON result here (default: stdout table only)")
    args = parser.parse_args(argv)
    result = evaluate(args.fixture, measure_latency=True)
    print(to_markdown(result))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
