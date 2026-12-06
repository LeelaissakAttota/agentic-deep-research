#!/usr/bin/env python
"""Offline retrieval benchmark on a PUBLIC, human-labelled IR subset (BEIR SciFact).

This is deliberately separate from ``scripts/bench_retrieval.py`` (synthetic fixture)
and never rewrites the historical ``docs/benchmarks/results/retrieval.json``.

What runs here:

* the same four modes as ``scripts/eval_retrieval.py`` -- BM25 (``bm25_scores`` +
  ``rank_by``), vector (exact search over ``HashingEmbedder`` vectors in
  ``LocalIndex``), hybrid (``RagService`` RRF), GraphRAG (the same service with the
  ``rag/kg.py`` entity ranking as a third ranking, skipped with a reason if it
  cannot be built);
* the metric functions IMPORTED from ``scripts/eval_retrieval.py`` so the quality
  numbers are directly comparable with the historical synthetic baseline;
* extra real-IR metrics: P@5, P@10, R@5, R@10, MRR@10, nDCG@10, evidence coverage
  and per-query latency p50/p95 (an observation, never a gate).

OFFLINE LIMITATION (honest): the `test` extra installs no semantic embedding model,
so ``vector``/``hybrid``/``graphrag`` use ``HashingEmbedder`` (blake2b feature
hashing), NOT all-MiniLM-L6-v2 or an API embedder. The vector rows therefore
measure lexical hashing, not semantic retrieval.

DATA LICENSE / ATTRIBUTION (verified by the owner from the official source
https://github.com/allenai/scifact/blob/master/LICENSE.md): SciFact claims and
evidence/relevance annotations are CC BY 4.0; the abstracts (corpus.jsonl, from
S2ORC) are ODC-By 1.0; SciFact code is Apache 2.0; BEIR packaging code is Apache 2.0.
Attribution: Wadden et al., "Fact or Fiction: Verifying Scientific Claims"
(EMNLP 2020), arXiv:2004.14974. The committed v1 subset is a modified derivative
(sampled deterministically with seed 20261206), not the original release.

Usage:
    uv run --no-sync -- python scripts/bench_retrieval_real.py
    uv run --no-sync -- python scripts/bench_retrieval_real.py --output /tmp/retrieval_real.json
    uv run --no-sync -- python scripts/bench_retrieval_real.py --build-subset
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import platform
import random
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

FIXTURE = ROOT / "tests" / "fixtures" / "real_retrieval" / "v1"
RAW_CACHE = ROOT / "tests" / "fixtures" / "real_retrieval" / "raw_cache"
DEFAULT_OUTPUT = ROOT / "docs" / "benchmarks" / "results" / "retrieval_real.json"

SEED = 20261206
N_QUERIES = 60
N_DOCS = 200
DIM = 256
RUN_ID = "retrieval-real"
MODES = ("bm25", "vector", "hybrid", "graphrag")
QUALITY_METRICS = ("p@5", "p@10", "r@5", "r@10", "mrr@10", "ndcg@10", "evidence_coverage@10")
LATENCY_METRICS = ("latency_p50_ms", "latency_p95_ms")

LICENSE_SOURCE = "https://github.com/allenai/scifact/blob/master/LICENSE.md"
LICENSE_ANNOTATIONS = "CC BY 4.0"  # claims + evidence/relevance annotations (queries, qrels)
LICENSE_ABSTRACTS = "ODC-By 1.0"  # corpus.jsonl abstracts, sourced from S2ORC
ATTRIBUTION = (
    "Wadden et al., \"Fact or Fiction: Verifying Scientific Claims\" (EMNLP 2020), "
    "arXiv:2004.14974; modified derivative (sampled, seed 20261206)"
)
LICENSE_NOTE = (
    f"licenses: {LICENSE_ANNOTATIONS} annotations + {LICENSE_ABSTRACTS} abstracts ({LICENSE_SOURCE}); "
    "Wadden et al., EMNLP 2020, arXiv:2004.14974; modified derivative seed 20261206"
)

from deep_research.memory.embeddings import HashingEmbedder  # noqa: E402
from deep_research.rag.chunking import Chunk  # noqa: E402
from deep_research.rag.config import RagSettings  # noqa: E402
from deep_research.rag.hybrid import bm25_scores, rank_by  # noqa: E402
from deep_research.rag.index import LocalIndex  # noqa: E402
from deep_research.rag.service import RagService, _terms  # noqa: E402


def _reference_eval() -> Any:
    """Load the existing synthetic evaluator to reuse its metric implementations."""
    path = ROOT / "scripts" / "eval_retrieval.py"
    spec = importlib.util.spec_from_file_location("retrieval_real_metric_reference", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EV = _reference_eval()
relevant_docs = EV.relevant_docs
precision_at_k = EV.precision_at_k
recall_at_k = EV.recall_at_k
reciprocal_rank = EV.reciprocal_rank
ndcg_at_k = EV.ndcg_at_k


CORPUS_FIELDS = ("doc_id", "title", "url", "doi", "doc_type", "publication", "text", "provenance", "license")
QUERY_FIELDS = ("qid", "query", "provenance", "license")
LABEL_SOURCES = ("human", "agent-proposed")


def _read_json(directory: Path, name: str) -> Any:
    path = directory / name
    if not path.is_file():
        raise ValueError(f"missing {name} in fixture {directory}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read {name}: {type(exc).__name__}") from exc


def _require(row: dict[str, Any], field: str, where: str) -> None:
    if field not in row:
        raise ValueError(f"{where} missing metadata: {field}")


def _nonempty_string(row: dict[str, Any], field: str, where: str) -> None:
    if not isinstance(row[field], str) or not row[field].strip():
        raise ValueError(f"{where}.{field} must be a non-empty string")


def _validate_corpus_row(row: Any, index: int) -> None:
    where = f"corpus[{index}]"
    if not isinstance(row, dict):
        raise ValueError(f"{where} must be an object")
    for field in CORPUS_FIELDS:
        _require(row, field, where)
    for field in ("doc_id", "title", "text", "license"):
        _nonempty_string(row, field, where)
    for field in ("url", "doi"):
        if row[field] is not None and not isinstance(row[field], str):
            raise ValueError(f"{where}.{field} must be a string or null")
    for field in ("publication", "provenance"):
        if not isinstance(row[field], dict) or not row[field]:
            raise ValueError(f"{where}.{field} must be a non-empty object")


def _validate_corpus(corpus: Any) -> list[str]:
    if not isinstance(corpus, list) or not corpus:
        raise ValueError("corpus.json must be a non-empty list")
    for index, row in enumerate(corpus):
        _validate_corpus_row(row, index)
    doc_ids = [row["doc_id"] for row in corpus]
    if len(doc_ids) != len(set(doc_ids)):
        raise ValueError("duplicate doc_id in corpus")
    return doc_ids


def _validate_query_row(row: Any, index: int) -> None:
    where = f"queries[{index}]"
    if not isinstance(row, dict):
        raise ValueError(f"{where} must be an object")
    for field in QUERY_FIELDS:
        _require(row, field, where)
    for field in ("qid", "query", "license"):
        _nonempty_string(row, field, where)
    if not isinstance(row["provenance"], dict) or not row["provenance"]:
        raise ValueError(f"{where}.provenance must be a non-empty object")


def _validate_queries(queries: Any) -> list[str]:
    if not isinstance(queries, list) or not queries:
        raise ValueError("queries.json must be a non-empty list")
    for index, row in enumerate(queries):
        _validate_query_row(row, index)
    query_ids = [row["qid"] for row in queries]
    if len(query_ids) != len(set(query_ids)):
        raise ValueError("duplicate qid in queries")
    return query_ids


def _validate_label(label: Any, qid: str, doc_id: str) -> tuple[str, int]:
    where = f"qrel {qid!r}/{doc_id!r}"
    if not isinstance(label, dict):
        raise ValueError(f"{where} must be an object")
    for field in ("grade", "label_source"):
        if field not in label:
            raise ValueError(f"{where} missing labels: {field}")
    source = label["label_source"]
    if source not in LABEL_SOURCES:
        raise ValueError(f"{where} has invalid label_source {source!r}")
    grade = label["grade"]
    if isinstance(grade, bool) or not isinstance(grade, int) or not 0 <= grade <= 3:
        raise ValueError(f"{where} grade must be an int in 0..3")
    return str(source), grade


def _validate_qrels(
    raw: Any, known_queries: set[str], known_docs: set[str]
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, dict[str, Any]]]]:
    if not isinstance(raw, dict) or not raw:
        raise ValueError("qrels.json must be a non-empty object (missing labels)")
    qrels: dict[str, dict[str, int]] = {}
    agent_proposed: dict[str, dict[str, dict[str, Any]]] = {}
    for qid, grades in raw.items():
        if str(qid) not in known_queries:
            raise ValueError(f"qrels reference unknown query {qid!r}")
        if not isinstance(grades, dict) or not grades:
            raise ValueError(f"missing labels for query {qid!r}")
        qrels[str(qid)] = {}
        for doc_id, label in grades.items():
            if str(doc_id) not in known_docs:
                raise ValueError(f"qrels for {qid!r} reference unknown document {doc_id!r}")
            source, grade = _validate_label(label, str(qid), str(doc_id))
            if source == "human":
                qrels[str(qid)][str(doc_id)] = grade
            else:
                agent_proposed.setdefault(str(qid), {})[str(doc_id)] = dict(label)
    missing = known_queries - set(qrels)
    if missing:
        raise ValueError(f"queries without human labels: {', '.join(sorted(missing)[:5])}")
    return qrels, agent_proposed


def load_fixture(directory: Path = FIXTURE) -> dict[str, Any]:
    """Load and strictly validate the versioned fixture; fail loudly on bad labels."""
    corpus = _read_json(directory, "corpus.json")
    queries = _read_json(directory, "queries.json")
    doc_ids = _validate_corpus(corpus)
    query_ids = _validate_queries(queries)
    qrels, agent_proposed = _validate_qrels(_read_json(directory, "qrels.json"), set(query_ids), set(doc_ids))
    return {"corpus": corpus, "queries": queries, "qrels": qrels, "agent_proposed": agent_proposed}


def percentile(values: list[float], fraction: float) -> float:
    """Linear-interpolated percentile (same convention as bench_performance.percentile)."""
    if not values:
        raise ValueError("percentile needs at least one sample")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be in 0..1")
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def _service(embedder: HashingEmbedder, index: LocalIndex, count: int, *, kg: bool) -> RagService:
    settings = RagSettings(
        _env_file=None,
        enabled=True,
        embeddings="hashing",
        hashing_dim=embedder.dimension,
        index="local",
        top_k=min(50, max(10, count)),
        kg=kg,
    )  # type: ignore[call-arg]
    return RagService(settings, embedder, index)


def evaluate(directory: Path = FIXTURE, *, dim: int = DIM, measure_latency: bool = True) -> dict[str, Any]:
    """Run all four modes over the real fixture and return deterministic quality scores.

    Latency is opt-in; when measured it is reported as p50/p95 observations only.
    """
    random.seed(SEED)  # pin RNG even though no RNG is consumed during ranking
    fixture = load_fixture(directory)
    corpus, queries, qrels = fixture["corpus"], fixture["queries"], fixture["qrels"]
    embedder = HashingEmbedder(dim)
    chunks = [
        Chunk(
            chunk_id=str(row["doc_id"]),
            run_id=RUN_ID,
            kind="source",
            ord=index,
            text=str(row["text"]),
            title=str(row["title"]),
            doc_hash="real-fixture",
        )
        for index, row in enumerate(corpus)
    ]
    ids = [chunk.chunk_id for chunk in chunks]
    doc_terms = [sorted(_terms(f"{chunk.title} {chunk.text}")) for chunk in chunks]
    indexed_text = [f"{chunk.title}. {chunk.text}" for chunk in chunks]
    skipped: dict[str, str] = {}

    with tempfile.TemporaryDirectory(prefix="adr-real-retrieval-") as tmp:
        index = LocalIndex(Path(tmp), embedder.name)
        index.replace_run(RUN_ID, chunks, embedder.embed(indexed_text), doc_hash="real-fixture")
        hybrid = _service(embedder, index, len(ids), kg=False)
        graph: RagService | None = None
        try:
            graph = _service(embedder, index, len(ids), kg=True)
        except Exception as exc:  # noqa: BLE001 - GraphRAG is strictly opt-in
            skipped["graphrag"] = f"{type(exc).__name__}: {exc}"

        latency_samples: dict[str, list[float]] = {mode: [] for mode in MODES}
        totals = {mode: {name: 0.0 for name in QUALITY_METRICS} for mode in MODES}

        def timed(mode: str, fn: Any) -> Any:
            if not measure_latency:
                return fn()
            started = time.perf_counter()
            value = fn()
            latency_samples[mode].append((time.perf_counter() - started) * 1000.0)
            return value

        for row in queries:
            grades = qrels[str(row["qid"])]
            relevant = relevant_docs(grades)
            rankings: dict[str, list[str]] = {
                "bm25": timed("bm25", lambda: rank_by(ids, bm25_scores(_terms(str(row["query"])), doc_terms))),
                "vector": timed(
                    "vector",
                    lambda: [
                        chunk.chunk_id
                        for chunk, _ in index.vector_search(embedder.embed([str(row["query"])])[0], len(ids))
                    ],
                ),
                "hybrid": timed(
                    "hybrid", lambda: [hit.chunk.chunk_id for hit in hybrid.search(str(row["query"]), k=len(ids))]
                ),
            }
            if graph is not None:
                try:
                    rankings["graphrag"] = timed(
                        "graphrag", lambda: [hit.chunk.chunk_id for hit in graph.search(str(row["query"]), k=len(ids))]
                    )
                except Exception as exc:  # noqa: BLE001 - keep the other modes measurable
                    skipped["graphrag"] = f"{type(exc).__name__}: {exc}"
                    graph = None
            for mode, ranked in rankings.items():
                top10 = ranked[:10]
                scores = {
                    "p@5": precision_at_k(ranked, relevant, 5),
                    "p@10": precision_at_k(ranked, relevant, 10),
                    "r@5": recall_at_k(ranked, relevant, 5),
                    "r@10": recall_at_k(ranked, relevant, 10),
                    "mrr@10": reciprocal_rank(ranked, relevant, 10),
                    "ndcg@10": ndcg_at_k(ranked, grades, 10),
                    "evidence_coverage@10": 1.0 if any(doc in relevant for doc in top10) else 0.0,
                }
                for name, value in scores.items():
                    totals[mode][name] += value

    count = len(queries)  # guard: an empty query set averages to 0.0, never ZeroDivisionError

    def _avg(total: float) -> float:
        return round(total / count, 4) if count else 0.0

    available = [mode for mode in MODES if mode not in skipped]
    metrics = {mode: {name: _avg(totals[mode][name]) for name in QUALITY_METRICS} for mode in available}
    latency = {
        mode: {
            "p50": round(percentile(latency_samples[mode], 0.5), 4) if latency_samples[mode] else 0.0,
            "p95": round(percentile(latency_samples[mode], 0.95), 4) if latency_samples[mode] else 0.0,
        }
        for mode in available
    }
    return {
        "fixture": str(directory),
        "dataset": "beir-scifact",
        "embedder": embedder.name,
        "seed": SEED,
        "documents": len(corpus),
        "queries": count,
        "qrel_rows": sum(len(grades) for grades in qrels.values()),
        "modes": available,
        "metrics": metrics,
        "latency_ms": latency if measure_latency else {},
        "skipped": skipped,
    }


def _git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build_payload(result: dict[str, Any]) -> dict[str, Any]:
    """Map evaluate() output into the shared benchmark JSON schema."""
    skipped: dict[str, str] = {str(key): str(value) for key, value in result["skipped"].items()}
    fixture = (
        f"BEIR SciFact v1: {result['documents']} docs / {result['queries']} queries, "
        f"{result['embedder']}, seed {result['seed']}, {result['qrel_rows']} human qrels; {LICENSE_NOTE}"
    )
    rows: list[dict[str, Any]] = []

    def row(mode: str, metric: str, value: float | None, unit: str, higher: bool) -> dict[str, Any]:
        is_skipped = mode in skipped
        return {
            "capability": mode,
            "metric": metric,
            "value": None if is_skipped else value,
            "unit": unit,
            "higher_is_better": higher,
            "fixture": fixture,
            "status": "skipped" if is_skipped else "measured",
            "reason": skipped.get(mode) if is_skipped else None,
        }

    for mode in MODES:
        for metric in QUALITY_METRICS:
            value = result["metrics"].get(mode, {}).get(metric)
            rows.append(row(mode, metric, value, "ratio", True))
        for metric, key in (("latency_p50_ms", "p50"), ("latency_p95_ms", "p95")):
            value = result["latency_ms"].get(mode, {}).get(key)
            rows.append(row(mode, metric, value, "ms", False))
    return {
        "suite": "retrieval-real",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_sha": _git_sha(),
        "env": {"os": platform.platform(), "python": platform.python_version()},
        "results": rows,
    }


def _write_lf(path: Path, text: str) -> None:
    """Write LF-only bytes so checksums match git's `eol=lf` blob on every OS."""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def build_subset(raw: Path = RAW_CACHE / "extracted" / "scifact", output: Path = FIXTURE) -> dict[str, Any]:
    """Rebuild the versioned subset deterministically from the cached official archive.

    Sampling: sort the 300 query IDs that have BEIR test qrels, draw ``N_QUERIES``
    with ``random.Random(SEED).sample``, then keep every document judged for those
    queries and pad to ``N_DOCS`` with randomly sampled unjudged documents. No label
    is invented: qrels are copied verbatim from the official TSV.
    """
    corpus = [json.loads(line) for line in (raw / "corpus.jsonl").read_text(encoding="utf-8").splitlines() if line]
    queries = [json.loads(line) for line in (raw / "queries.jsonl").read_text(encoding="utf-8").splitlines() if line]
    with (raw / "qrels" / "test.tsv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    by_id = {str(item["_id"]): item for item in corpus}
    query_by_id = {str(item["_id"]): str(item["text"]) for item in queries}
    qids = sorted({row["query-id"] for row in rows})
    rng = random.Random(SEED)
    chosen_qids = sorted(rng.sample(qids, N_QUERIES))
    chosen = set(chosen_qids)
    judged = sorted({row["corpus-id"] for row in rows if row["query-id"] in chosen})
    if len(judged) > N_DOCS:
        raise ValueError(f"selected queries judge {len(judged)} docs, exceeding N_DOCS={N_DOCS}")
    pool = sorted(set(by_id) - set(judged))
    extras = rng.sample(pool, N_DOCS - len(judged))
    chosen_docs = sorted(set(judged) | set(extras))

    corpus_rows = [
        {
            "doc_id": doc_id,
            "title": str(by_id[doc_id].get("title", "")),
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{doc_id}/",
            "doi": None,
            "doc_type": "scientific_abstract",
            "publication": {"pmid": doc_id, "source": "PubMed", "year": None},
            "text": str(by_id[doc_id]["text"]),
            "provenance": {
                "dataset": "beir-scifact",
                "original_id": doc_id,
                "source_file": "corpus.jsonl",
                "subset_version": "v1",
                "role": "judged" if doc_id in judged else "unjudged_distractor",
            },
            "license": LICENSE_ABSTRACTS,
            "license_source": LICENSE_SOURCE,
            "attribution": ATTRIBUTION,
        }
        for doc_id in chosen_docs
    ]
    query_rows = [
        {
            "qid": qid,
            "query": query_by_id[qid],
            "provenance": {
                "dataset": "beir-scifact",
                "original_id": qid,
                "source_file": "queries.jsonl",
                "subset_version": "v1",
            },
            "license": LICENSE_ANNOTATIONS,
            "license_source": LICENSE_SOURCE,
            "attribution": ATTRIBUTION,
        }
        for qid in chosen_qids
    ]
    qrel_rows: dict[str, dict[str, dict[str, Any]]] = {qid: {} for qid in chosen_qids}
    for row in rows:
        if row["query-id"] in chosen:
            qrel_rows[row["query-id"]][row["corpus-id"]] = {
                "grade": int(row["score"]),
                "original_grade": int(row["score"]),
                "label_source": "human",
                "license": LICENSE_ANNOTATIONS,
                "license_source": LICENSE_SOURCE,
                "attribution": ATTRIBUTION,
            }

    output.mkdir(parents=True, exist_ok=True)
    provenance_meta = {
        "dataset": "beir-scifact",
        "subset_version": "v1",
        "seed": SEED,
        "modified_derivative": True,
        "license_source": LICENSE_SOURCE,
        "licenses": {
            "claims_and_annotations": LICENSE_ANNOTATIONS,
            "abstracts_from_s2orc": LICENSE_ABSTRACTS,
            "scifact_code": "Apache 2.0",
            "beir_packaging_code": "Apache 2.0",
        },
        "attribution": ATTRIBUTION,
    }
    payloads = {
        "corpus.json": corpus_rows,
        "queries.json": query_rows,
        "qrels.json": qrel_rows,
        "ids.json": {"queries": chosen_qids, "qrel_doc_ids": judged, "_provenance": provenance_meta},
        "agent_proposed.json": {
            "labels": {},
            "note": "No agent-proposed labels. Future additions must set label_source='agent-proposed' "
                    "and needs_human_review=true, and are excluded from scoring by load_fixture().",
            "_provenance": provenance_meta,
        },
    }
    for name, payload in payloads.items():
        _write_lf(output / name, json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    archive = RAW_CACHE / "scifact.zip"
    lines = [f"{_sha256(archive)}  scifact.zip (official BEIR archive)"] if archive.is_file() else []
    lines += [f"{_sha256(output / name)}  {name}" for name in payloads]
    _write_lf(output / "checksums.sha256", "\n".join(lines) + "\n")
    return {"queries": len(chosen_qids), "documents": len(chosen_docs), "qrel_rows": sum(len(v) for v in qrel_rows.values())}


def to_markdown(result: dict[str, Any]) -> str:
    lines = [
        f"dataset={result['dataset']} documents={result['documents']} queries={result['queries']} "
        f"embedder={result['embedder']} seed={result['seed']}",
        "",
        "| Mode | P@5 | P@10 | R@5 | R@10 | MRR@10 | nDCG@10 | EvCov@10 | p50 ms | p95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode in MODES:
        if mode in result["skipped"]:
            reason = str(result["skipped"][mode]).replace("|", "\\|")
            lines.append(f"| {mode} | skipped: {reason} | - | - | - | - | - | - | - | - |")
            continue
        metrics, latency = result["metrics"][mode], result["latency_ms"].get(mode, {})
        lines.append(
            f"| {mode} | " + " | ".join(f"{metrics[name]:.4f}" for name in QUALITY_METRICS)
            + f" | {latency.get('p50', 0.0):.4f} | {latency.get('p95', 0.0):.4f} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--raw-cache", type=Path, default=RAW_CACHE / "extracted" / "scifact")
    parser.add_argument("--build-subset", action="store_true", help="rebuild v1 fixture from the cached archive")
    args = parser.parse_args(argv)
    if args.build_subset:
        stats = build_subset(args.raw_cache, args.fixture)
        print(f"built subset: {stats['documents']} docs / {stats['queries']} queries / {stats['qrel_rows']} qrels")
        return 0
    result = evaluate(args.fixture)
    print(to_markdown(result))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    _write_lf(args.output, json.dumps(build_payload(result), indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
