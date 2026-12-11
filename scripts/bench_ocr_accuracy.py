"""Offline OCR accuracy benchmark (FV-18).

Runs rapidocr_onnxruntime on synthetic fixture pages under tests/fixtures/ocr/
and measures CER (character error rate) and WER (word error rate) per page plus
aggregates.

Writes results to docs/benchmarks/results/ocr_accuracy.json.
"""

import io
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

RESULTS_PATH = Path("docs/benchmarks/results/ocr_accuracy.json")


def _normalize_ws(text: str) -> str:
    """Collapse all whitespace into single spaces."""
    return " ".join(text.split())


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _git_sha() -> str:
    """HEAD at generation time; the dashboard schema requires a non-empty string."""
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip() or "unknown"
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def cer(extracted: str, expected: str) -> float:
    got, want = _normalize_ws(extracted), _normalize_ws(expected)
    if not want:
        return 0.0 if not got else 1.0
    return _levenshtein(got, want) / len(want)


def wer(extracted: str, expected: str) -> float:
    got, want = _normalize_ws(extracted).split(), _normalize_ws(expected).split()
    if not want:
        return 0.0 if not got else 1.0
    return _levenshtein(got, want) / len(want)


def ocr_image_bytes(data: bytes) -> str:
    """Run rapidocr on one image; imports are lazy so CER/WER math needs no extra."""
    import numpy as np
    import rapidocr_onnxruntime
    from PIL import Image

    engine = rapidocr_onnxruntime.RapidOCR()
    with Image.open(io.BytesIO(data)) as img:
        rgb = img.convert("RGB")
    arr = np.asarray(rgb)
    boxes, _ = engine(arr)
    lines = []
    for box in boxes or []:
        text = str(box[1]).strip() if len(box) >= 2 else ""
        if text:
            lines.append(text)
    return "\n".join(lines)


def _process_one(fixtures_dir: Path, fname: str, expected: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Process one fixture: OCR it and compute metrics."""
    rows: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {
        "file": fname,
        "expected": expected,
        "extracted": "",
        "cer": 0.0,
        "wer": 0.0,
        "runtime_ms": 0.0,
    }

    img_path = fixtures_dir / fname
    if not img_path.exists():
        rows.append(
            {
                "capability": "ocr",
                "metric": "cer",
                "value": None,
                "unit": "ratio",
                "higher_is_better": False,
                "fixture": fname,
                "status": "skipped",
                "reason": f"missing fixture file {fname}",
            }
        )
        rows.append(
            {
                "capability": "ocr",
                "metric": "wer",
                "value": None,
                "unit": "ratio",
                "higher_is_better": False,
                "fixture": fname,
                "status": "skipped",
                "reason": f"missing fixture file {fname}",
            }
        )
        rows.append(
            {
                "capability": "ocr",
                "metric": "runtime_ms",
                "value": None,
                "unit": "ms",
                "higher_is_better": False,
                "fixture": fname,
                "status": "skipped",
                "reason": f"missing fixture file {fname}",
            }
        )
        return rows, None

    data = img_path.read_bytes()
    started = time.perf_counter()
    try:
        extracted = ocr_image_bytes(data)
        runtime_ms = (time.perf_counter() - started) * 1000.0
    except Exception as exc:
        rows.append(
            {
                "capability": "ocr",
                "metric": "cer",
                "value": None,
                "unit": "ratio",
                "higher_is_better": False,
                "fixture": fname,
                "status": "skipped",
                "reason": f"ocr engine error: {exc!r}",
            }
        )
        rows.append(
            {
                "capability": "ocr",
                "metric": "wer",
                "value": None,
                "unit": "ratio",
                "higher_is_better": False,
                "fixture": fname,
                "status": "skipped",
                "reason": f"ocr engine error: {exc!r}",
            }
        )
        rows.append(
            {
                "capability": "ocr",
                "metric": "runtime_ms",
                "value": None,
                "unit": "ms",
                "higher_is_better": False,
                "fixture": fname,
                "status": "skipped",
                "reason": f"ocr engine error: {exc!r}",
            }
        )
        return rows, None

    c = cer(extracted, expected)
    w = wer(extracted, expected)

    summary["extracted"] = extracted
    summary["cer"] = c
    summary["wer"] = w
    summary["runtime_ms"] = runtime_ms

    rows.append(
        {
            "capability": "ocr",
            "metric": "cer",
            "value": round(c, 4),
            "unit": "ratio",
            "higher_is_better": False,
            "fixture": fname,
            "status": "measured",
            "reason": None,
        }
    )
    rows.append(
        {
            "capability": "ocr",
            "metric": "wer",
            "value": round(w, 4),
            "unit": "ratio",
            "higher_is_better": False,
            "fixture": fname,
            "status": "measured",
            "reason": None,
        }
    )
    rows.append(
        {
            "capability": "ocr",
            "metric": "runtime_ms",
            "value": round(runtime_ms, 2),
            "unit": "ms",
            "higher_is_better": False,
            "fixture": fname,
            "status": "measured",
            "reason": None,
        }
    )

    return rows, summary


def run_benchmark(fixtures_dir: Path, out_path: Path) -> Dict[str, Any]:
    with open(fixtures_dir / "ground_truth.json") as f:
        gt = json.load(f)

    results: List[Dict[str, Any]] = []

    cers: List[float] = []
    wers: List[float] = []

    for entry in gt["images"]:
        fname = entry["file"]
        expected = entry["text"]
        rows, summary = _process_one(fixtures_dir, fname, expected)
        if summary is not None:
            c = summary["cer"]
            w = summary["wer"]
            cers.append(c)
            wers.append(w)
        else:
            rows = rows or []
        results.extend(rows)

    def _median(values: List[float]) -> float:
        if not values:
            return 0.0
        s = sorted(values)
        n = len(s)
        if n % 2 == 1:
            return s[n // 2]
        return (s[n // 2 - 1] + s[n // 2]) / 2.0

    # Aggregate rows
    for metric, values in (("cer", cers), ("wer", wers)):
        if values:
            results.append(
                {
                    "capability": "ocr",
                    "metric": f"{metric}_mean",
                    "value": round(sum(values) / len(values), 4),
                    "unit": "ratio",
                    "higher_is_better": False,
                    "fixture": "overall",
                    "status": "measured",
                    "reason": None,
                }
            )
            results.append(
                {
                    "capability": "ocr",
                    "metric": f"{metric}_median",
                    "value": round(_median(values), 4),
                    "unit": "ratio",
                    "higher_is_better": False,
                    "fixture": "overall",
                    "status": "measured",
                    "reason": None,
                }
            )

    payload = {
        "suite": "FV-18 OCR accuracy benchmark",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "env": {"fixtures": "synthetic", "engine": "rapidocr-onnxruntime"},
        "results": results,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2))
    return payload


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures-dir", type=Path, default=Path("tests/fixtures/ocr"))
    parser.add_argument("--out", type=Path, default=RESULTS_PATH)
    args = parser.parse_args()
    run_benchmark(args.fixtures_dir, args.out)


if __name__ == "__main__":
    main()
