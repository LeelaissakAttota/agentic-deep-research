"""Unit tests for scripts/bench_performance.py: metrics, schema, labels and an end-to-end run."""

from __future__ import annotations

import importlib.util
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "bench_performance.py"
RESULT_PATH = ROOT / "docs" / "benchmarks" / "results" / "performance.json"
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
    spec = importlib.util.spec_from_file_location("bench_performance_under_test", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_module()


def _assert_schema(payload: dict[str, Any]) -> None:
    assert set(payload) == {"suite", "generated_at", "git_sha", "env", "results"}
    assert payload["suite"] == "performance"
    assert isinstance(datetime.fromisoformat(payload["generated_at"]), datetime)
    assert isinstance(payload["git_sha"], str) and payload["git_sha"]
    assert set(payload["env"]) == {"os", "python"}
    assert all(isinstance(payload["env"][key], str) and payload["env"][key] for key in ("os", "python"))
    assert isinstance(payload["results"], list) and payload["results"]
    for row in payload["results"]:
        assert set(row) == REQUIRED_KEYS
        assert row["capability"] in {"pool", "cache", "dedup"}
        assert isinstance(row["metric"], str) and row["metric"]
        assert isinstance(row["unit"], str) and row["unit"]
        assert isinstance(row["fixture"], str) and row["fixture"]
        assert isinstance(row["higher_is_better"], bool)
        assert row["status"] in {"measured", "skipped"}
        if row["status"] == "measured":
            assert isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool)
            assert row["reason"] is None
        else:
            assert row["value"] is None
            assert isinstance(row["reason"], str) and row["reason"]


def test_precision_recall_f1_on_hand_computed_case() -> None:
    assert bench.precision_recall_f1(3, 1, 2) == (0.75, 0.6, 0.6667)
    assert bench.precision_recall_f1(4, 0, 0) == (1.0, 1.0, 1.0)
    assert bench.precision_recall_f1(0, 0, 5) == (0.0, 0.0, 0.0)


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


def test_measured_json_matches_dashboard_schema() -> None:
    payload = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    _assert_schema(payload)
    assert {row["capability"] for row in payload["results"]} == {"pool", "cache", "dedup"}
    assert any(row["status"] == "measured" for row in payload["results"])


def test_dedup_fixture_labels_reference_real_source_ids() -> None:
    fixture = bench.load_fixture()
    sources: list[dict[str, Any]] = fixture["sources"]
    groups: dict[str, Any] = fixture["groups"]
    ids = [source["source_id"] for source in sources]
    assert len(sources) == 40
    assert len(set(ids)) == len(ids)
    assert sorted(source["number"] for source in sources) == list(range(1, 41))
    assert all(source["group"] in groups for source in sources)

    seen: list[str] = []
    for group_id, group in groups.items():
        members: list[str] = group["members"]
        assert members and len(set(members)) == len(members)
        assert isinstance(group["kind"], str) and group["kind"]
        for member in members:
            assert member in ids
            assert next(source for source in sources if source["source_id"] == member)["group"] == group_id
        seen.extend(members)
    assert sorted(seen) == sorted(ids)

    kinds = {group["kind"] for group in groups.values()}
    assert {
        "same_url_tracking_params",
        "http_vs_https",
        "trailing_slash",
        "same_content_different_url",
        "near_duplicate_rewording",
        "true_non_duplicate",
    } <= kinds


def test_dedup_confusion_counts_match_labelled_pairs() -> None:
    fixture = bench.load_fixture()
    expected_pairs = sum(len(members) * (len(members) - 1) // 2 for members in (g["members"] for g in fixture["groups"].values()))
    tp, fp, fn = bench.dedup_confusion(fixture)
    assert tp + fn == expected_pairs
    assert fp == 0  # exact URL/content signals only; short reworded pairs stay guarded out
    assert tp >= 15


def test_bench_url_derives_isolated_url_without_mutating_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = "postgresql+psycopg://benchuser@127.0.0.1:5433/adr_test"
    monkeypatch.setenv("ADR_TEST_DATABASE_URL", original)
    url, reason = bench._bench_url()
    assert reason is None and url is not None
    assert url != original and url.endswith("/" + bench.BENCH_DB_NAME)
    assert os.environ["ADR_TEST_DATABASE_URL"] == original


def test_main_preserves_test_database_url_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a bench run must not leak its isolated DB name into later tests."""
    original = "postgresql+psycopg://benchuser@127.0.0.1:5433/adr_test"
    monkeypatch.setenv("ADR_TEST_DATABASE_URL", original)
    output = tmp_path / "performance.json"
    assert bench.main(["--output", str(output), "--requests-per-level", "25"]) == 0
    assert os.environ["ADR_TEST_DATABASE_URL"] == original
    _assert_schema(json.loads(output.read_text(encoding="utf-8")))


def test_main_end_to_end_writes_valid_json(tmp_path: Path) -> None:
    output = tmp_path / "performance.json"
    assert bench.main(["--output", str(output), "--requests-per-level", "25"]) == 0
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


def test_main_end_to_end_skips_pool_without_db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "_read_test_url", lambda: "")
    output = tmp_path / "performance.json"
    assert bench.main(["--output", str(output), "--requests-per-level", "25"]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    _assert_schema(payload)
    pool_rows = [row for row in payload["results"] if row["capability"] == "pool"]
    assert pool_rows and all(row["status"] == "skipped" for row in pool_rows)
    assert all("ADR_TEST_DATABASE_URL" in (row["reason"] or "") for row in pool_rows)
    assert all(row["status"] == "measured" for row in payload["results"] if row["capability"] in {"cache", "dedup"})
