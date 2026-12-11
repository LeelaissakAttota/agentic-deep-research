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
    assert result["extended_by"] == "P3-02"
    assert [b["name"] for b in result["benchmarks"]] == [
        "vector_retrieval",
        "rag_retrieval",
        "orchestrator_offline",
        "http_pooled",
        "http_per_call",
        "model_parallel_unbounded",
        "model_parallel_bounded",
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
    assert len(payload["benchmarks"]) == 7
    assert str(DEFAULT_OUTPUT).startswith("data")


def test_repeated_measurements_are_valid_not_thresholded() -> None:
    first = run_benchmarks(repeats=3, warmup=1, vectors=10, dimension=8)
    second = run_benchmarks(repeats=3, warmup=1, vectors=10, dimension=8)
    assert [b["name"] for b in first["benchmarks"]] == [b["name"] for b in second["benchmarks"]]
    assert all(len(b["samples_ms"]) == 3 for b in second["benchmarks"])


def test_p3_02_scenarios_are_synthetic_and_reproducible() -> None:
    from deep_research.performance.benchmark import benchmark_http_pooling, benchmark_model_parallel

    http = benchmark_http_pooling(repeats=3, warmup=1)
    models = benchmark_model_parallel(repeats=3, warmup=1)
    assert [b["name"] for b in http] == ["http_pooled", "http_per_call"]
    assert [b["name"] for b in models] == ["model_parallel_unbounded", "model_parallel_bounded"]
    for benchmark in (*http, *models):
        assert benchmark["metadata"]["synthetic"] is True
        assert benchmark["metadata"]["network"] is False
        assert len(benchmark["samples_ms"]) == benchmark["repeats"]
        assert benchmark["p95_ms"] >= benchmark["median_ms"] - 1e-6
    bounded = models[1]["metadata"]
    assert bounded["peak_concurrency"] and max(bounded["peak_concurrency"]) <= bounded["max_concurrent"]


def test_p3_02_http_scenario_opens_no_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    from deep_research.performance.benchmark import benchmark_http_pooling

    original = socket.socket.connect

    def guarded(self: socket.socket, address: object, *args: object, **kwargs: object) -> object:
        host = address[0] if isinstance(address, tuple) and address else ""
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"benchmark attempted a real network connection to {host!r}")
        return original(self, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    assert all(b["median_ms"] >= 0.0 for b in benchmark_http_pooling(repeats=2, warmup=0))
