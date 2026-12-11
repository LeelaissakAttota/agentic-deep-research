"""Deterministic, offline performance benchmarks for Phase 8 (P2-01).

The harness measures local operations only (no live models, network, credentials or database).
It records input sizes and environment metadata and reports median and p95 latencies. Results are
written to a local JSON file (default ``data/benchmarks/baseline.json``, gitignored) and may be used
for before/after comparison; the harness never asserts machine-specific timing thresholds.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import math
import os
import platform
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable

from deep_research.memory.embeddings import HashingEmbedder
from deep_research.memory.vector_store import LocalVectorStore

DEFAULT_REPEATS = 15
DEFAULT_WARMUP = 2
DEFAULT_VECTORS = 500
DEFAULT_DIMENSION = 64
DEFAULT_OUTPUT = Path("data") / "benchmarks" / "baseline.json"


def percentile(values: list[float], fraction: float) -> float:
    """Linear-interpolated percentile; ``fraction`` must be in [0, 1].

    Empty samples return ``0.0`` so callers can handle insufficient data explicitly.
    """
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be between 0 and 1")
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def measure(
    name: str,
    operation: Callable[[], Any],
    *,
    repeats: int = DEFAULT_REPEATS,
    warmup: int = DEFAULT_WARMUP,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run warm-up + measured repetitions and return structured timing data."""
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    if warmup < 0:
        raise ValueError("warmup cannot be negative")
    for _ in range(warmup):
        operation()
    samples: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        operation()
        samples.append((time.perf_counter() - start) * 1_000.0)
    return {
        "name": name,
        "repeats": repeats,
        "warmup": warmup,
        "samples_ms": [round(s, 4) for s in samples],
        "median_ms": round(statistics.median(samples), 4),
        "p95_ms": round(percentile(samples, 0.95), 4),
        "p95_meaningful": repeats >= 20,
        "metadata": metadata or {},
    }


def _synthetic_vectors(count: int, dimension: int) -> tuple[list[str], list[list[float]]]:
    """Generate deterministic unit-length vectors without an embedding model."""
    embedder = HashingEmbedder(dimension=max(dimension, 8))
    texts = [f"deterministic benchmark document {index} solar storage evidence" for index in range(count)]
    return texts, embedder.embed(texts)


def benchmark_vector_retrieval(count: int, dimension: int, repeats: int, warmup: int) -> dict[str, Any]:
    """Measure local vector-store top-k search over a fixed synthetic index."""
    ids, vectors = _synthetic_vectors(count, dimension)
    store = LocalVectorStore()
    store.upsert(ids, vectors, ids, [{"index": i} for i in range(len(ids))])
    query = vectors[0]
    return measure(
        "vector_retrieval",
        lambda: store.search(query, 10),
        repeats=repeats,
        warmup=warmup,
        metadata={"vectors": count, "dimension": dimension, "top_k": 10, "backend": store.backend},
    )


def benchmark_rag_retrieval(count: int, dimension: int, repeats: int, warmup: int) -> dict[str, Any]:
    """Measure the hybrid RAG retrieval pipeline with a deterministic local index."""
    from deep_research.rag.config import RagSettings
    from deep_research.rag.index import LocalIndex
    from deep_research.rag.service import RagService

    texts, vectors = _synthetic_vectors(count, dimension)
    report: dict[str, Any] = {
        "content": "\n\n".join(texts),
        "citations": [{"number": i + 1, "title": f"source {i + 1}"} for i in range(count)],
    }
    from pydantic_settings import SettingsConfigDict

    class BenchmarkRagSettings(RagSettings):
        model_config = SettingsConfigDict(env_file=None, env_prefix="ADR_RAG_", case_sensitive=False, extra="ignore")

    settings = BenchmarkRagSettings(enabled=True, index="local", index_dir=str(Path("data") / "benchmarks" / "rag"))
    embedder = HashingEmbedder(dimension=max(dimension, 8))
    index = LocalIndex(Path(settings.index_dir), embedder.name)
    service = RagService(settings, embedder, index, "benchmark")
    service.index_report("benchmark-run", report)
    return measure(
        "rag_retrieval",
        lambda: service.search("solar storage evidence"),
        repeats=repeats,
        warmup=warmup,
        metadata={"chunks_indexed": index.count(), "dimension": dimension, "index": index.name},
    )


def benchmark_orchestrator(repeats: int, warmup: int) -> dict[str, Any]:
    """Measure one deterministic offline orchestration run (no database, no model calls)."""
    from deep_research.core.agents.analysis_agent import DeterministicAnalysisAgent
    from deep_research.demo.agent import DeterministicResearchAgent
    from deep_research.core.agents.evaluation_agent import DeterministicEvaluationAgent
    from deep_research.core.agents.planning_agent import DeterministicPlanningAgent
    from deep_research.core.agents.report_agent import DeterministicReportAgent
    from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
    from deep_research.domain.research_request import ResearchRequest

    def run_once() -> Any:
        orchestrator = MasterResearchOrchestrator(
            planning_agent=DeterministicPlanningAgent(web_tool="demo_web_search"),
            research_agent=DeterministicResearchAgent(),
            analysis_agent=DeterministicAnalysisAgent(),
            evaluation_agent=DeterministicEvaluationAgent(),
            report_agent=DeterministicReportAgent(),
            max_iterations=1,
        )
        return asyncio.run(orchestrator.start_research(ResearchRequest(objective="benchmark storage reliability")))

    result = measure(
        "orchestrator_offline",
        run_once,
        repeats=repeats,
        warmup=warmup,
        metadata={"agents": "deterministic", "max_iterations": 1, "session_repository": None},
    )
    result["last_status"] = str(getattr(run_once(), "status", "unknown"))
    return result


def benchmark_http_pooling(repeats: int, warmup: int) -> list[dict[str, Any]]:
    """Measure a fake-transport HTTP path with a pooled vs per-call client (P3-02).

    No network is used: ``httpx.MockTransport`` answers every request in process.
    The comparison is labelled synthetic and is never asserted as a timing gate.
    """
    import httpx

    calls = 12
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="ok"))
    url = "http://example.invalid/health"

    async def pooled() -> None:
        async with httpx.AsyncClient(transport=transport) as client:
            for _ in range(calls):
                await client.get(url)

    async def per_call() -> None:
        for _ in range(calls):
            async with httpx.AsyncClient(transport=transport) as client:
                await client.get(url)

    metadata = {"transport": "httpx.MockTransport", "calls": calls, "synthetic": True, "network": False}
    return [
        measure("http_pooled", lambda: asyncio.run(pooled()), repeats=repeats, warmup=warmup, metadata=metadata),
        measure("http_per_call", lambda: asyncio.run(per_call()), repeats=repeats, warmup=warmup, metadata=metadata),
    ]


def benchmark_model_parallel(repeats: int, warmup: int) -> list[dict[str, Any]]:
    """Fold the P2-05 fake-gateway concurrency comparison into the shared harness (P3-02)."""
    from deep_research.performance.model_parallel import run_model_concurrency_benchmark

    raw = run_model_concurrency_benchmark(repeats=max(repeats, 3))
    results: list[dict[str, Any]] = []
    for mode in ("unbounded", "bounded"):
        observation = raw["observations"][mode]
        results.append(
            {
                "name": f"model_parallel_{mode}",
                "repeats": raw["inputs"]["repeats"],
                "warmup": 0,
                "samples_ms": observation["samples_ms"],
                "median_ms": observation["median_ms"],
                "p95_ms": observation["p95_ms"],
                "p95_meaningful": raw["inputs"]["repeats"] >= 20,
                "metadata": {
                    "gateway": "in-process fake",
                    "calls": raw["inputs"]["calls"],
                    "max_concurrent": raw["inputs"]["max_concurrent"],
                    "peak_concurrency": observation["peak_concurrency"],
                    "synthetic": True,
                    "network": False,
                },
            }
        )
    return results


def run_benchmarks(
    *,
    repeats: int = DEFAULT_REPEATS,
    warmup: int = DEFAULT_WARMUP,
    vectors: int = DEFAULT_VECTORS,
    dimension: int = DEFAULT_DIMENSION,
) -> dict[str, Any]:
    """Run all offline benchmarks (P2-01 plus the P3-02 extensions) and return a tagged result."""
    result: dict[str, Any] = {
        "schema_version": 1,
        "task": "P2-01",
        "extended_by": "P3-02",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
            "pytest_asyncio": importlib.util.find_spec("pytest_asyncio") is not None,
            "deep_research_env_file": os.environ.get("DEEP_RESEARCH_ENV_FILE", ""),
        },
        "inputs": {"vectors": vectors, "dimension": dimension, "repeats": repeats, "warmup": warmup},
        "benchmarks": [
            benchmark_vector_retrieval(vectors, dimension, repeats, warmup),
            benchmark_rag_retrieval(vectors, dimension, repeats, warmup),
            benchmark_orchestrator(repeats, warmup),
            *benchmark_http_pooling(repeats, warmup),
            *benchmark_model_parallel(repeats, warmup),
        ],
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic offline performance baseline (P2-01)")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="JSON output path (local, gitignored)")
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--vectors", type=int, default=DEFAULT_VECTORS)
    parser.add_argument("--dimension", type=int, default=DEFAULT_DIMENSION)
    args = parser.parse_args(argv)
    result = run_benchmarks(repeats=args.repeats, warmup=args.warmup, vectors=args.vectors, dimension=args.dimension)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote baseline to {output} ({len(result['benchmarks'])} benchmarks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
