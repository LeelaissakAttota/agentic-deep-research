"""FV-08 benchmark tests: synthetic ground truth, schema and honest skips."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_research.document_ingest import ingest_pdf
from scripts.bench_pdf_ocr import (
    FIXTURE_DIR,
    RESULT_PATH,
    build_results,
    generate_fixtures,
    levenshtein,
    validate_payload,
)


def test_fixture_generation_is_deterministic(tmp_path: Path) -> None:
    first_dir, second_dir = tmp_path / "a", tmp_path / "b"
    generate_fixtures(first_dir)
    generate_fixtures(second_dir)
    a = {p.name: p.read_bytes() for p in first_dir.glob("*.pdf")}
    b = {p.name: p.read_bytes() for p in second_dir.glob("*.pdf")}
    assert a and a == b


def test_ground_truth_has_all_required_fixtures() -> None:
    truth = json.loads((FIXTURE_DIR / "ground_truth.json").read_text(encoding="utf-8"))
    for name in (
        "native.pdf",
        "mixed.pdf",
        "image_only.pdf",
        "figures.pdf",
        "tables.pdf",
        "multicolumn.pdf",
        "rotated.pdf",
        "empty_page.pdf",
        "corrupt.pdf",
        "large.pdf",
    ):
        assert name in truth["fixtures"]
    assert truth["human_verified_scans"] == "pending owner-provided data"


def test_validate_payload_accepts_written_result() -> None:
    payload = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    validate_payload(payload)
    assert payload["suite"] == "pdf_ocr"


def test_validate_payload_rejects_bad_entries() -> None:
    base = {"suite": "pdf_ocr", "generated_at": "now", "git_sha": "x", "env": {}, "results": []}
    bad = dict(
        base,
        results=[
            {
                "capability": "ocr",
                "metric": "cer",
                "value": None,
                "unit": "ratio",
                "higher_is_better": False,
                "fixture": "f",
                "status": "measured",
                "reason": None,
            }
        ],
    )
    with pytest.raises(ValueError):
        validate_payload(bad)


def test_skipped_metrics_are_null_with_reason() -> None:
    results = build_results()
    skipped = [entry for entry in results if entry["status"] == "skipped"]
    assert skipped
    assert all(entry["value"] is None and entry["reason"] for entry in skipped)
    assert any("owner-provided" in entry["reason"] for entry in skipped)


def test_ocr_metrics_are_skipped_when_no_engine_is_available() -> None:
    from deep_research.document_ingest.ocr_adapter import resolve_ocr_adapter

    if not resolve_ocr_adapter().available():
        cer = next(entry for entry in build_results() if entry["metric"] == "cer")
        assert cer["status"] == "skipped"
        assert "no OCR engine" in str(cer["reason"])


def test_page_ref_metric_matches_documents() -> None:
    truth = json.loads((FIXTURE_DIR / "ground_truth.json").read_text(encoding="utf-8"))["fixtures"]
    results = {(entry["fixture"], entry["metric"]): entry["value"] for entry in build_results() if entry["status"] == "measured"}
    doc = ingest_pdf((FIXTURE_DIR / "native.pdf").read_bytes(), "native.pdf")
    per_page: dict[int, str] = {}
    for block in doc.blocks:
        per_page[block.page] = (per_page.get(block.page, "") + " " + block.text).strip()
    expected = truth["native.pdf"]["page_refs"]
    computed = round(sum(1 for item in expected if str(item["text"]) in per_page.get(int(item["page"]), "")) / len(expected), 4)
    assert results[("native.pdf", "page_ref_accuracy")] == computed
    assert computed == 1.0


def test_levenshtein_handles_empty_strings() -> None:
    assert levenshtein("", "abc") == 3
    assert levenshtein("abc", "abc") == 0
