"""Near-duplicate source layer: held-out precision, guards, threshold and determinism."""

from __future__ import annotations

import json
from copy import deepcopy
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from deep_research.verification import source_dedup as module
from deep_research.verification.source_dedup import build_source_dedup

ROOT = Path(__file__).resolve().parents[2]
HOLDOUT = ROOT / "tests" / "fixtures" / "dedup_near_holdout.json"
LONG_A = (
    "The regional transmission pilot recorded a four percent drop in peak losses after "
    "operators installed phase monitoring equipment across three substations during the "
    "twelve month trial period."
)
LONG_B = (
    "The regional transmission pilot recorded a four percent drop in peak losses after "
    "operators installed phase monitoring equipment across four substations during the "
    "twelve month trial period."
)


def _report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"citations": rows}


def _confusion(fixture: dict[str, Any]) -> tuple[int, int, int]:
    expected = {frozenset(pair) for group in fixture["groups"].values() for pair in combinations(group["members"], 2)}
    detected = build_source_dedup(_report(list(fixture["sources"])))
    predicted = {frozenset(pair) for group in detected["groups"] for pair in combinations(group["source_ids"], 2)}
    return len(expected & predicted), len(predicted - expected), len(expected - predicted)


def test_near_duplicate_positive_merges_with_near_basis() -> None:
    report = _report(
        [
            {"number": 1, "source_id": "near-a", "url": "https://wire.example.test/a", "excerpt": LONG_A},
            {"number": 2, "source_id": "near-b", "url": "https://digest.example.test/b", "excerpt": LONG_B},
        ]
    )
    result = build_source_dedup(report)
    group = result["groups"][0]
    assert group["member_numbers"] == [1, 2]
    assert group["basis"] == "near"
    assert module.NEAR_SIGNAL in group["match_signals"]
    assert group["merged"] is True
    assert result["advisory"] is True and result["blocking"] is False
    assert result["schema_version"] == module.SCHEMA_VERSION


def test_holdout_positives_and_hard_negatives_keep_precision_one() -> None:
    """Positives: hold-001/002, hold-003/004. Negatives: same-event hold-005/006,
    short same-topic hold-007/008."""
    fixture = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    assert _confusion(fixture) == (2, 0, 0)
    result = build_source_dedup(_report(list(fixture["sources"])))
    grouped = {frozenset(group["source_ids"]) for group in result["groups"] if group["overlap_reported"]}
    assert grouped == {frozenset({"hold-001", "hold-002"}), frozenset({"hold-003", "hold-004"})}


def test_short_text_guard_blocks_same_topic_rewordings() -> None:
    fixture = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    short = [row for row in fixture["sources"] if row["source_id"] in {"hold-007", "hold-008"}]
    result = build_source_dedup(_report(short))
    assert result["summary"]["unique_fingerprints"] == 2
    assert all(group["basis"] != "near" for group in result["groups"])


def test_contradiction_guard_blocks_near_merge() -> None:
    report = _report(
        [
            {"number": 1, "source_id": "near-a", "url": "https://wire.example.test/a", "excerpt": LONG_A},
            {"number": 2, "source_id": "near-b", "url": "https://digest.example.test/b", "excerpt": LONG_B},
        ]
    )
    report["claim_evidence_map"] = {
        "claims": [
            {
                "claim_id": "claim-1",
                "evidence": [{"source_id": "near-b", "relation": "opposing"}],
            }
        ]
    }
    result = build_source_dedup(report)
    assert [group["member_numbers"] for group in result["groups"]] == [[1], [2]]
    assert all(group["basis"] != "near" for group in result["groups"])
    assert all(group["merged"] is False for group in result["groups"])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.75", 0.75),
        ("1", 1.0),
        (" 0.9 ", 0.9),
        ("abc", 0.85),
        ("0", 0.85),
        ("1.5", 0.85),
        ("-0.2", 0.85),
        ("nan", 0.85),
        ("inf", 0.85),
    ],
)
def test_threshold_parsing_valid_invalid_and_out_of_range(monkeypatch: pytest.MonkeyPatch, raw: str, expected: float) -> None:
    monkeypatch.setenv(module.NEAR_THRESHOLD_ENV, raw)
    assert module._near_threshold() == expected


def test_threshold_defaults_when_key_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(module.NEAR_THRESHOLD_ENV, raising=False)
    assert module._near_threshold() == module.DEFAULT_NEAR_THRESHOLD


@pytest.mark.parametrize(("raw", "merged"), [("0.75", True), ("0.99", False)])
def test_threshold_changes_merge_behaviour(monkeypatch: pytest.MonkeyPatch, raw: str, merged: bool) -> None:
    monkeypatch.setenv(module.NEAR_THRESHOLD_ENV, raw)
    report = _report(
        [
            {"number": 1, "source_id": "near-a", "url": "https://wire.example.test/a", "excerpt": LONG_A},
            {"number": 2, "source_id": "near-b", "url": "https://digest.example.test/b", "excerpt": LONG_B},
        ]
    )
    result = build_source_dedup(report)
    assert result["summary"]["duplicate_citations"] == (1 if merged else 0)


def test_near_result_is_deterministic_and_does_not_mutate_input() -> None:
    fixture = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    report = _report(list(fixture["sources"]))
    before = deepcopy(report)
    first = build_source_dedup(report)
    assert report == before
    assert first == build_source_dedup(report)
