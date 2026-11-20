"""Deterministic offline performance harness tests (P2-01)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_research.performance.benchmark import DEFAULT_OUTPUT, main, measure, percentile, run_benchmarks


def test_percentile_correctness() -> None:
    assert percentile([], 0.5) == 0.0
    assert percentile([7.0], 0.95) == 7.0
    assert percentile([1.0, 3.0], 0.5) == 2.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.95) == pytest.approx(3.85)
    with pytest.raises(ValueError):
        percentile([1.0], 1.5)


def test_measure_records_samples_and_metadata() -> None:
    result = measure("count", lambda: 1 + 1, repeats=4, warmup=1, metadata={"n": 2})
    assert result["repeats"] == 4 and result["warmup"] == 1
    assert len(result["samples_ms"]) == 4
    assert result["median_ms"] >= 0.0 and result["p95_ms"] >= 0.0
    assert result["metadata"] == {"n": 2}
    assert result["p95_meaningful"] is False
    with pytest.raises(ValueError):
        measure("bad", lambda: None, repeats=0)


def test_run_benchmarks_is_offline_and_structured() -> None:
    result = run_benchmarks(repeats=3, warmup=1, vectors=20, dimension=16)
    assert result["task"] == "P2-01" and result["schema_version"] == 1
    assert [b["name"] for b in result["benchmarks"]] == [
        "vector_retrieval", "rag_retrieval", "orchestrator_offline"
    ]
    for benchmark in result["benchmarks"]:
        assert len(benchmark["samples_ms"]) == 3
        assert benchmark["median_ms"] >= 0.0
        assert benchmark["p95_ms"] >= benchmark["median_ms"] - 1e-6
        assert benchmark["metadata"]
    assert result["benchmarks"][2]["last_status"] == "completed"


def test_cli_writes_json_to_explicit_path(tmp_path: Path) -> None:
    output = tmp_path / "nested" / "baseline.json"
    assert main(["--output", str(output), "--repeats", "2", "--warmup", "0", "--vectors", "10", "--dimension", "8"]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["inputs"]["vectors"] == 10
    assert len(payload["benchmarks"]) == 3
    assert str(DEFAULT_OUTPUT).startswith("data")


def test_repeated_measurements_are_valid_not_thresholded() -> None:
    first = run_benchmarks(repeats=3, warmup=1, vectors=10, dimension=8)
    second = run_benchmarks(repeats=3, warmup=1, vectors=10, dimension=8)
    assert [b["name"] for b in first["benchmarks"]] == [b["name"] for b in second["benchmarks"]]
    assert all(len(b["samples_ms"]) == 3 for b in second["benchmarks"])
