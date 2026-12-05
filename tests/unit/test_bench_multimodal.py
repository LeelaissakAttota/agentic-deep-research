"""Tests for the offline multimodal benchmark script and its measured JSON.

The tests never depend on the committed media: they generate fixtures into ``tmp_path``
with the same deterministic code the bench uses.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_PATH = REPO_ROOT / "scripts" / "bench_multimodal.py"


def _load_bench() -> Any:
    spec = importlib.util.spec_from_file_location("bench_multimodal_under_test", BENCH_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bench() -> Any:
    return _load_bench()


def _measured_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "capability": "pdf",
        "metric": "char_accuracy",
        "value": 1.0,
        "unit": "ratio",
        "higher_is_better": True,
        "fixture": "10 PDFs / 20 pages with known text",
        "status": "measured",
        "reason": None,
    }
    row.update(overrides)
    return row


def _payload(*rows: dict[str, Any]) -> dict[str, Any]:
    return {
        "suite": "multimodal",
        "generated_at": "2026-01-01T00:00:00+00:00",
        "git_sha": "abc123",
        "env": {"os": "test", "python": "3.12"},
        "results": list(rows),
    }


def _ffmpeg_available() -> bool:
    """Same detection as the bench fixture generator: ffmpeg and ffprobe on PATH."""

    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _is_skipped(row: dict[str, Any]) -> bool:
    return row["status"] == "skipped" and row["value"] is None and bool(row["reason"])


def test_metric_functions_hand_computed(bench: Any) -> None:
    assert bench.cer("the cat sat", "the cat fat") == pytest.approx(1 / 11)
    assert bench.wer("the cat sat", "the cat fat") == pytest.approx(1 / 3)
    assert bench.character_accuracy("the cat sat", "the cat fat") == pytest.approx(10 / 11)
    assert bench.word_accuracy("the cat sat", "the cat fat") == pytest.approx(2 / 3)
    assert bench.cer("the cat\nsat", "the cat sat") == 0.0
    assert bench.wer("the  cat   sat", "the cat sat") == 0.0
    assert bench.exact_match("  the\tcat\nsat ", "the cat sat") is True
    assert bench.exact_match("the cat sat", "the cat ran") is False
    assert bench.cer("", "") == 0.0
    assert bench.cer("x", "") == 1.0
    assert bench.wer("", "") == 0.0
    assert bench.wer("a b", "a b c") == pytest.approx(1 / 3)


def test_json_schema_validation_accepts_valid_and_rejects_invalid(bench: Any) -> None:
    valid = _payload(_measured_row())
    assert bench.validate_payload(valid) is None

    skipped = _measured_row(status="skipped", value=None, reason="no OCR engine available")
    assert bench.validate_payload(_payload(skipped)) is None

    with pytest.raises(ValueError):
        bench.validate_payload(_payload(_measured_row(status="skipped", value=0.5, reason="bad")))
    with pytest.raises(ValueError):
        bench.validate_payload(_payload(_measured_row(status="measured", value=None, reason=None)))
    with pytest.raises(ValueError):
        bench.validate_payload(_payload(_measured_row(status="skipped", value=None, reason="")))
    with pytest.raises(ValueError):
        bench.validate_payload(_payload(_measured_row(extra=1)))
    with pytest.raises(ValueError):
        bench.validate_payload({**_payload(_measured_row()), "suite": "wrong"})


def test_results_json_matches_schema_and_keeps_skips_null(bench: Any) -> None:
    payload = json.loads((REPO_ROOT / "docs/benchmarks/results/multimodal.json").read_text())
    bench.validate_payload(payload)
    assert payload["suite"] == "multimodal"
    assert payload["results"]
    for row in payload["results"]:
        if row["status"] == "skipped":
            assert row["value"] is None
            assert row["reason"]
        else:
            assert isinstance(row["value"], (int, float))
            assert not isinstance(row["value"], bool)
            assert row["reason"] is None


def test_fixture_generation_is_deterministic(bench: Any, tmp_path: Path) -> None:
    first = tmp_path / "fixtures-a"
    second = tmp_path / "fixtures-b"
    gt_a = bench.generate_fixtures(first, seed=11)
    gt_b = bench.generate_fixtures(second, seed=11)
    assert gt_a == gt_b
    assert len(gt_a["pdfs"]) == 10
    assert all(len(pdf["pages"]) == 2 for pdf in gt_a["pdfs"])
    assert len(gt_a["images"]) == 10
    have_ffmpeg = _ffmpeg_available()
    assert gt_a["ffmpeg"] is have_ffmpeg
    if have_ffmpeg:
        assert len(gt_a["videos"]) == 3
        assert sum(len(video["segments"]) for video in gt_a["videos"]) == 12
        assert len(gt_a["audio"]) == 3
    else:
        assert gt_a["videos"] == []
        assert gt_a["audio"] == []
    for pdf in gt_a["pdfs"]:
        assert (first / pdf["file"]).read_bytes() == (second / pdf["file"]).read_bytes()
    for image in gt_a["images"]:
        assert (first / image["file"]).read_bytes() == (second / image["file"]).read_bytes()


def test_end_to_end_reports_skips_as_skipped_and_is_deterministic(
    bench: Any, tmp_path: Path
) -> None:
    fixtures = tmp_path / "fixtures"
    out_one = tmp_path / "run1.json"
    out_two = tmp_path / "run2.json"
    assert bench.main(["--fixtures-dir", str(fixtures), "--out", str(out_one)]) == 0
    assert bench.main(["--fixtures-dir", str(fixtures), "--out", str(out_two)]) == 0

    first = json.loads(out_one.read_text())
    second = json.loads(out_two.read_text())
    bench.validate_payload(first)
    assert first["results"]

    for row in first["results"]:
        if row["status"] == "skipped":
            assert row["value"] is None
            assert isinstance(row["reason"], str) and row["reason"]
        else:
            assert isinstance(row["value"], (int, float))
            assert not isinstance(row["value"], bool)
            assert row["reason"] is None

    pdf_metrics = {
        row["metric"] for row in first["results"] if row["capability"] == "pdf" and row["status"] == "measured"
    }
    assert {"page_exact_match", "char_accuracy", "ms_per_page"} <= pdf_metrics

    video_rows = [row for row in first["results"] if row["capability"] == "video"]
    audio_rows = [row for row in first["results"] if row["capability"] == "audio"]
    if _ffmpeg_available():
        assert len(video_rows) == 3
        assert all(row["status"] == "measured" and row["value"] is not None for row in video_rows)
        audio_duration = [row for row in audio_rows if row["metric"] == "duration_accuracy"]
        assert len(audio_duration) == 1
        assert audio_duration[0]["status"] == "measured"
        assert audio_duration[0]["value"] is not None
    else:
        assert len(video_rows) == 3
        assert all(_is_skipped(row) for row in video_rows)
        assert len(audio_rows) == 3
        assert all(_is_skipped(row) for row in audio_rows)

    ocr_rows = [row for row in first["results"] if row["capability"] == "ocr"]
    assert ocr_rows
    for row in ocr_rows:
        if row["status"] == "skipped":
            assert row["value"] is None
            assert "no OCR engine" in row["reason"]
        else:
            assert isinstance(row["value"], (int, float))

    def accuracy_rows(payload: dict[str, Any]) -> list[tuple[str, str, float]]:
        return [
            (row["capability"], row["metric"], float(row["value"]))
            for row in payload["results"]
            if row["status"] == "measured" and "ms_per" not in row["metric"]
        ]

    assert accuracy_rows(first) == accuracy_rows(second)
