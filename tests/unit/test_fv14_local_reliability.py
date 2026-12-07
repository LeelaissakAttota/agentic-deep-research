"""Unit tests for scripts/bench_local_reliability.py: metrics, schema, labels and an end-to-end run."""

from __future__ import annotations

import importlib.util
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "bench_local_reliability.py"
RESULT_PATH = ROOT / "docs" / "benchmarks" / "results" / "local_reliability.json"
REQUIRED_KEYS = {
    "capability",
    "metric",
    "value",
    "unit",
    "higher_is_better",
    "fixture",
    "status",
    "reason",
}


def _load_module() -> Any:
    """Load the benchmark script as a module."""
    spec = importlib.util.spec_from_file_location("bench_local_reliability", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_module()


def _assert_schema(payload: dict[str, Any]) -> None:
    assert set(payload) == {"suite", "generated_at", "git_sha", "env", "hardware", "results"}
    assert payload["suite"] == "local_reliability"
    assert isinstance(datetime.fromisoformat(payload["generated_at"]), datetime)
    assert isinstance(payload["git_sha"], str) and payload["git_sha"]
    assert set(payload["env"]) == {"os", "python"}
    assert all(isinstance(payload["env"][key], str) and payload["env"][key] for key in ("os", "python"))
    assert isinstance(payload["hardware"], dict)
    assert "cpu_count" in payload["hardware"]
    assert "total_memory_bytes" in payload["hardware"]
    assert isinstance(payload["results"], list) and payload["results"]
    for row in payload["results"]:
        assert set(row) == REQUIRED_KEYS
        assert row["capability"] == "pool"
        assert row["metric"] in {
            f"p50_ms_c{level}" for level in (1, 5, 10)
        } | {f"p95_ms_c{level}" for level in (1, 5, 10)} | {f"throughput_qps_c{level}" for level in (1, 5, 10)}
        assert row["unit"] in {"ms", "qps"}
        assert isinstance(row["higher_is_better"], bool)
        assert isinstance(row["fixture"], str) and row["fixture"]
        assert row["status"] in {"measured", "skipped"}
        if row["status"] == "measured":
            assert isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool)
            assert row["reason"] is None
        else:
            assert row["value"] is None
            assert isinstance(row["reason"], str) and row["reason"]


def test_percentile_on_hand_computed_case() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert bench.percentile(values, 0.5) == 2.5
    assert bench.percentile(values, 0.0) == 1.0
    assert bench.percentile(values, 1.0) == 4.0
    assert bench.percentile([7.0], 0.95) == 7.0
    assert bench.percentile([0.0, 10.0, 20.0, 30.0, 40.0], 0.95) == 38.0
    with pytest.raises(ValueError):
        bench.percentile([], 0.5)
    with pytest.raises(ValueError):
        bench.percentile(values, 1.5)


def test_hit_ratio_on_hand_computed_case() -> None:
    assert bench.hit_ratio(3, 4) == 0.75
    assert bench.hit_ratio(0, 5) == 0.0
    with pytest.raises(ValueError):
        bench.hit_ratio(0, 0)


def test_main_writes_valid_json(tmp_path: Path) -> None:
    output = tmp_path / "performance.json"
    result = bench.main(["--output", str(output), "--requests-per-level", "25"])
    assert result == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    _assert_schema(payload)
    by_capability: dict[str, list[dict[str, Any]]] = {}
    for row in payload["results"]:
        by_capability.setdefault(row["capability"], []).append(row)
    assert set(by_capability) == {"pool", "cache", "dedup"}
    assert all(row["status"] == "measured" for row in by_capability["cache"] + by_capability["dedup"])
    for row in by_capability["pool"]:
        if row["status"] == "skipped":
            assert "ADR_TEST_DATABASE_URL" in (row["reason"] or "") or "PostgreSQL" in (row["reason"] or "")
    # local_reliability should be measured
    assert any(r["capability"] == "local_reliability" and r["status"] == "measured" for r in payload["results"])


def test_main_end_to_end_skips_pool_without_db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "_read_test_url", lambda: "")
    output = tmp_path / "performance.json"
    assert bench.main(["--output", str(output), "--requests-per-level", "25"]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    _assert_schema(payload)
    pool_rows = [row for row in payload["results"] if row["capability"] == "pool"]
    assert pool_rows and all(row["status"] == "skipped" for row in pool_rows)
    assert all("ADR_TEST_DATABASE_URL" in (row["reason"] or "") for row in pool_rows)
    assert all(
        row["status"] == "measured"
        for row in payload["results"] if row["capability"] in {"cache", "dedup"}
    )


@pytest.mark.parametrize("concurrency", (1, 5, 10))
def test_concurrency_levels_run_for_each(concurrency: int) -> None:
    output = tmp_path / f"performance_{concurrency}.json"
    result = bench.main(["--output", str(output), "--requests-per-level", "100", "--concurrency-levels", str(concurrency)])
    assert result == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    _assert_schema(payload)
    pool_results = [
        row for row in payload["results"] if row["capability"] == "pool" and row["metric"].startswith("p50_ms_c")
    ]
    assert len(pool_results) >= concurrency * 3


if __name__ == "__main__":
    raise SystemExit(main())
