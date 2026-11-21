"""Deterministic offline benchmark for bounded model-call concurrency (P2-05).

Uses a fake in-process gateway only: no network, credentials, live models or paid APIs. Reports
sequential vs bounded-parallel observations with median/p95 so the cap can be compared without
asserting machine-specific timing thresholds.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.parallel import BoundedModelGateway

from .benchmark import percentile


class _FakeModelGateway(ModelGateway):
    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.active = 0
        self.peak = 0
        self.calls = 0

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
            return ModelResponse(text=request.prompt, model_id="fake")
        finally:
            self.active -= 1

    async def health_check(self) -> bool:
        return True


def _run_batch(gateway: ModelGateway, count: int) -> list[ModelResponse]:
    async def run() -> list[ModelResponse]:
        return await asyncio.gather(*(gateway.generate(ModelRequest(prompt=f"p{i}")) for i in range(count)))

    return asyncio.run(run())


def run_model_concurrency_benchmark(*, calls: int = 8, delay: float = 0.02, repeats: int = 7,
                                    max_concurrent: int = 2) -> dict[str, Any]:
    """Measure unbounded vs bounded parallel fake model calls; return structured observations."""
    results: dict[str, list[float]] = {"unbounded": [], "bounded": []}
    peaks: dict[str, list[int]] = {"unbounded": [], "bounded": []}
    for _ in range(repeats):
        unbounded_gateway = _FakeModelGateway(delay)
        started = time.perf_counter()
        _run_batch(unbounded_gateway, calls)
        results["unbounded"].append((time.perf_counter() - started) * 1_000.0)
        peaks["unbounded"].append(unbounded_gateway.peak)

        bounded_gateway = BoundedModelGateway(_FakeModelGateway(delay), max_concurrent=max_concurrent)
        started = time.perf_counter()
        _run_batch(bounded_gateway, calls)
        results["bounded"].append((time.perf_counter() - started) * 1_000.0)
        inner = getattr(bounded_gateway, "_inner")
        peaks["bounded"].append(inner.peak)
    return {
        "schema_version": 1,
        "task": "P2-05",
        "inputs": {"calls": calls, "delay_seconds": delay, "repeats": repeats, "max_concurrent": max_concurrent},
        "environment": {"python": sys.version.split()[0], "mode": "deterministic fake gateway"},
        "observations": {
            name: {
                "samples_ms": [round(value, 3) for value in values],
                "median_ms": round(statistics.median(values), 3),
                "p95_ms": round(percentile(values, 0.95), 3),
                "peak_concurrency": peaks[name],
            }
            for name, values in results.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="P2-05 bounded model-concurrency benchmark (offline)")
    parser.add_argument("--output", default=str(Path("data") / "benchmarks" / "p2_05_model_parallel.json"))
    args = parser.parse_args(argv)
    result = run_model_concurrency_benchmark()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote model concurrency benchmark to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
