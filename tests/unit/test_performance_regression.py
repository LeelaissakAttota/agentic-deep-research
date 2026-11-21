"""P4-01 — warn-only performance regression evidence (no timing gates)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_research.performance.regression import compare_benchmarks, main, render_report


def _payload(name: str, median: float, p95: float) -> dict[str, object]:
    return {
        "schema_version": 1,
        "task": "P2-01",
        "environment": {"python": "3.12", "platform": "fixture"},
        "benchmarks": [{"name": name, "median_ms": median, "p95_ms": p95, "samples_ms": [median]}],
    }


def test_synthetic_regression_is_flagged_without_blocking() -> None:
    baseline = _payload("vector_retrieval", 10.0, 20.0)
    current = _payload("vector_retrieval", 25.0, 50.0)
    report = compare_benchmarks(current, baseline)
    slower = [f for f in report["findings"] if f["slower"]]
    assert len(slower) == 2
    assert slower[0]["benchmark"] == "vector_retrieval"
    assert report["blocking"] is False


def test_noise_does_not_produce_a_finding() -> None:
    baseline = _payload("vector_retrieval", 10.0, 20.0)
    current = _payload("vector_retrieval", 10.5, 20.4)
    report = compare_benchmarks(current, baseline)
    assert all(not f["slower"] and not f["faster"] for f in report["findings"])


def test_added_and_removed_benchmarks_are_reported() -> None:
    baseline = _payload("old", 1.0, 2.0)
    current = _payload("new", 1.0, 2.0)
    report = compare_benchmarks(current, baseline)
    assert report["added_benchmarks"] == ["new"]
    assert report["removed_benchmarks"] == ["old"]
    assert report["findings"] == []


def test_report_is_deterministic_and_warn_only() -> None:
    report = compare_benchmarks(_payload("a", 20.0, 30.0), _payload("a", 10.0, 15.0))
    text = render_report(report)
    assert text == render_report(compare_benchmarks(_payload("a", 20.0, 30.0), _payload("a", 10.0, 15.0)))
    assert "Warn-only" in text and "Decision 023" in text
    assert "| a | median_ms | 10 | 20 | +100.0% | slower |" in text


def test_invalid_tolerance_rejected() -> None:
    with pytest.raises(ValueError):
        compare_benchmarks(_payload("a", 1, 1), _payload("a", 1, 1), tolerance=0)


def test_report_never_echoes_arbitrary_environment_values() -> None:
    payload = _payload("a", 10, 20)
    payload["environment"] = {"python": "3.12", "api_key": "sk-ant-secret-should-not-appear"}
    text = render_report(compare_benchmarks(payload, payload))
    assert "sk-ant-secret-should-not-appear" not in text
    assert "api_key" not in text
    assert "python" in text


def test_missing_comparable_evidence_is_inconclusive_not_fabricated() -> None:
    report = compare_benchmarks(_payload("a", 1, 2), _payload("b", 3, 4))
    assert report["status"] == "inconclusive"
    assert report["findings"] == []
    assert "No comparable" in report["reason"]
    assert "Inconclusive" in render_report(report)


def test_malformed_payloads_are_handled_safely() -> None:
    for bad in ({}, [], {"benchmarks": "not-a-list"}, {"benchmarks": [1, 2, None]}):
        report = compare_benchmarks(bad, _payload("a", 1, 2))
        assert report["status"] == "inconclusive"
        assert report["findings"] == []
        assert "Decision 023" in render_report(report)


def test_report_explains_comparison_basis() -> None:
    text = render_report(compare_benchmarks(_payload("a", 1, 2), _payload("a", 1, 2)))
    assert "Comparison basis" in text
    assert "Baseline environment" in text and "Current environment" in text
    assert "locally recorded P2-01/P3-02 benchmark artifacts" in text


def test_cli_missing_evidence_is_inconclusive_and_never_fails(tmp_path: Path) -> None:
    output = tmp_path / "report.md"
    assert main(["--current", str(tmp_path / "missing.json"),
                 "--baseline", str(tmp_path / "missing2.json"),
                 "--output", str(output)]) == 0
    text = output.read_text(encoding="utf-8")
    assert "Status: inconclusive" in text
    assert "Could not read benchmark evidence" in text


def test_cli_never_overwrites_input_evidence(tmp_path: Path) -> None:
    evidence = tmp_path / "baseline.json"
    evidence.write_text(json.dumps(_payload("a", 10, 20)), encoding="utf-8")
    before = evidence.read_text(encoding="utf-8")
    assert main(["--current", str(evidence), "--baseline", str(evidence),
                 "--output", str(evidence)]) == 0
    assert evidence.read_text(encoding="utf-8") == before


def test_cli_writes_artifact_and_never_fails(tmp_path: Path) -> None:
    current = tmp_path / "current.json"
    baseline = tmp_path / "baseline.json"
    current.write_text(json.dumps(_payload("a", 30, 40)), encoding="utf-8")
    baseline.write_text(json.dumps(_payload("a", 10, 20)), encoding="utf-8")
    output = tmp_path / "report.md"
    assert main(["--current", str(current), "--baseline", str(baseline), "--output", str(output)]) == 0
    assert "slower" in output.read_text(encoding="utf-8")
