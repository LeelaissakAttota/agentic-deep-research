"""Benchmark loader and Benchmarks dashboard page (offline, no database or network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_research.dashboard.benchmarks import BenchmarkData, load_benchmarks


def _rows(data: BenchmarkData, suite: str) -> list[object]:
    return [row for item in data.suites if item.suite == suite for row in item.results]


def test_loader_parses_every_result_file() -> None:
    data = load_benchmarks()
    assert data.errors == []
    suites = {suite.suite for suite in data.suites}
    assert {"retrieval", "load", "performance", "multimodal"} <= suites
    assert [suite.suite for suite in data.suites][0] == "retrieval"
    assert _rows(data, "retrieval") and _rows(data, "load")
    assert _rows(data, "performance") and _rows(data, "multimodal")


def test_skipped_rows_keep_none_value_and_full_reason() -> None:
    data = load_benchmarks()
    skipped = [row for suite in data.suites for row in suite.results if row.status == "skipped"]
    assert skipped
    assert all(row.value is None for row in skipped)
    assert all(isinstance(row.reason, str) and row.reason for row in skipped)
    ocr = next(row for row in skipped if row.capability == "ocr")
    assert "no OCR engine available" in (ocr.reason or "")


def test_schema_violation_is_reported_not_raised(tmp_path: Path) -> None:
    (tmp_path / "broken.json").write_text(json.dumps({"suite": "broken", "results": []}), encoding="utf-8")
    data = load_benchmarks(tmp_path)
    assert data.suites == []
    assert data.errors and "broken.json" in data.errors[0]
    assert "missing top-level keys" in data.errors[0]


def test_invalid_row_is_reported_not_raised(tmp_path: Path) -> None:
    payload = {
        "suite": "broken",
        "generated_at": "2026-12-05T00:00:00+00:00",
        "git_sha": "abc1234",
        "env": {"os": "test", "python": "3.12"},
        "results": [
            {
                "capability": "x",
                "metric": "y",
                "value": 0.5,
                "unit": "ratio",
                "higher_is_better": True,
                "fixture": "fixture",
                "status": "skipped",
                "reason": None,
            }
        ],
    }
    (tmp_path / "bad-row.json").write_text(json.dumps(payload), encoding="utf-8")
    data = load_benchmarks(tmp_path)
    assert data.suites == []
    assert data.errors and "value must be null when status is skipped" in data.errors[0]


def test_missing_folder_is_reported(tmp_path: Path) -> None:
    data = load_benchmarks(tmp_path / "does-not-exist")
    assert data.suites == [] and data.errors
    assert "folder not found" in data.errors[0]


def test_benchmarks_page_shows_measured_and_skipped_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    from tests.unit.test_dashboard_assistant import APP, _setup

    _setup(tmp_path, monkeypatch)
    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params.update({"page": "benchmarks"})
    at.run()
    assert not at.exception, [item.value for item in at.exception]
    text = " ".join(item.value for item in at.markdown)
    assert "Benchmarks" in text
    assert "generated " in text
    assert "0.7889" in text  # measured retrieval row
    assert "skipped" in text
    assert "no OCR engine available" in text  # skipped multimodal row keeps its reason
    assert "Synthetic fixtures, local laptop measurements" in " ".join(item.value for item in at.caption)
    assert "Performance" in text and "Multimodal" in text
