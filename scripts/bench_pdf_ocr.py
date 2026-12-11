"""Offline PDF/document-ingestion evaluation with synthetic ground-truth fixtures.

Generates small deterministic PDFs under ``tests/fixtures/doc_ingest``, runs the
FV-08 ingestion modules, and writes dashboard-readable metrics to
``docs/benchmarks/results/pdf_ocr.json``. No network, installs, paid calls or
OCR engine are required. Skipped capabilities carry ``value: null`` and a reason.

    uv run python scripts/bench_pdf_ocr.py
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from PIL import Image, ImageDraw
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from deep_research.document_ingest import ingest_pdf
from deep_research.document_ingest.ocr_adapter import resolve_ocr_adapter
from deep_research.document_ingest.models import NormalizedDocument

FIXTURE_DIR = Path("tests/fixtures/doc_ingest")
RESULT_PATH = Path("docs/benchmarks/results/pdf_ocr.json")
SEED = 7
FONT = "/F1"
PAGE_W, PAGE_H = 612, 792
_TOP_KEYS = {"suite", "generated_at", "git_sha", "env", "results"}
_RESULT_KEYS = {"capability", "metric", "value", "unit", "higher_is_better", "fixture", "status", "reason"}
_VALID_UNITS = {"ratio", "count", "ms"}
WORDS = "alpha bravo charlie delta echo foxtrot golf hotel".split()


def _text_page(writer: PdfWriter, lines: list[tuple[str, float, float, int]]) -> None:
    page = writer.add_blank_page(width=PAGE_W, height=PAGE_H)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject(FONT): font_ref})})
    commands: list[str] = []
    for text, x, y, size in lines:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT {FONT} {size} Tf {x} {y} Td ({safe}) Tj ET")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(commands).encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)


def _image_page(
    writer: PdfWriter, data: bytes, width: int, height: int, *, place_w: float = 240.0, x: float = 72.0, y: float = 480.0, rotate: int = 0
) -> None:
    page = writer.add_blank_page(width=PAGE_W, height=PAGE_H)
    image = DecodedStreamObject()
    image.set_data(data)
    image[NameObject("/Type")] = NameObject("/XObject")
    image[NameObject("/Subtype")] = NameObject("/Image")
    image[NameObject("/Width")] = NumberObject(width)
    image[NameObject("/Height")] = NumberObject(height)
    image[NameObject("/ColorSpace")] = NameObject("/DeviceRGB")
    image[NameObject("/BitsPerComponent")] = NumberObject(8)
    ref = writer._add_object(image)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): ref})})
    stream = DecodedStreamObject()
    stream.set_data(f"q {place_w} 0 0 {place_w * height / width} {x} {y} cm /Im0 Do Q".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    if rotate:
        page[NameObject("/Rotate")] = NumberObject(rotate)


def _figure_page(writer: PdfWriter, lines: list[tuple[str, float, float, int]], data: bytes, width: int, height: int, caption: str) -> None:
    page = writer.add_blank_page(width=PAGE_W, height=PAGE_H)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    image = DecodedStreamObject()
    image.set_data(data)
    image[NameObject("/Type")] = NameObject("/XObject")
    image[NameObject("/Subtype")] = NameObject("/Image")
    image[NameObject("/Width")] = NumberObject(width)
    image[NameObject("/Height")] = NumberObject(height)
    image[NameObject("/ColorSpace")] = NameObject("/DeviceRGB")
    image[NameObject("/BitsPerComponent")] = NumberObject(8)
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject(FONT): writer._add_object(font)}),
            NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): writer._add_object(image)}),
        }
    )
    commands: list[str] = []
    for text, x, y, size in lines:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT {FONT} {size} Tf {x} {y} Td ({safe}) Tj ET")
    commands.append("q 240 0 0 240 72 500 cm /Im0 Do Q")
    commands.append(f"BT {FONT} 11 Tf 72 470 Td ({caption}) Tj ET")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(commands).encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)


def _scan_image(text: str, size: tuple[int, int] = (64, 64)) -> tuple[bytes, int, int]:
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).text((4, size[1] // 2 - 6), text, fill="black")
    # Raw RGB is what a /DeviceRGB image XObject expects; pypdf exposes it back as
    # an encoded image via ``page.images`` for OCR/inventory.
    return image.tobytes(), size[0], size[1]


def _write_pdf(path: Path, pages: list[list[tuple[str, float, float, int]]]) -> None:
    writer = PdfWriter()
    for lines in pages:
        _text_page(writer, lines)
    with path.open("wb") as handle:
        writer.write(handle)


def generate_fixtures(fixture_dir: Path = FIXTURE_DIR) -> dict[str, Any]:
    """Create deterministic synthetic PDFs and their ground truth (no downloads)."""

    fixture_dir.mkdir(parents=True, exist_ok=True)
    for old in fixture_dir.glob("*.pdf"):
        old.unlink()
    truth: dict[str, Any] = {
        "seed": SEED,
        "source": "synthetic ground truth generated by bench_pdf_ocr.py",
        "human_verified_scans": "pending owner-provided data",
        "fixtures": {},
    }

    def add(name: str, kind: str, refs: list[dict[str, Any]], covered: list[int], **extra: Any) -> None:
        truth["fixtures"][name] = {"expected_kind": kind, "page_refs": refs, "covered_pages": covered, **extra}

    native_refs = [
        {"text": "Introduction to synthetic documents", "page": 1},
        {"text": "Methods and materials", "page": 1},
        {"text": "Results summary", "page": 2},
        {"text": "E = mc^2", "page": 2},
    ]
    _write_pdf(
        fixture_dir / "native.pdf",
        [
            [
                ("Introduction to synthetic documents", 72, 720, 16),
                ("Methods and materials", 72, 690, 13),
                ("alpha bravo charlie", 72, 660, 11),
                ("1", 300, 40, 10),
            ],
            [("Results summary", 72, 720, 16), ("E = mc^2", 72, 690, 12), ("delta echo foxtrot", 72, 660, 11)],
        ],
    )
    add("native.pdf", "native_text", native_refs, [1, 2], equations=["E = mc^2"])

    _write_pdf(
        fixture_dir / "mixed.pdf",
        [
            [("First page has native text", 72, 720, 14)],
        ],
    )
    scan, w, h = _scan_image("SCAN")
    writer = PdfWriter()
    _text_page(writer, [("First page has native text", 72, 720, 14)])
    _image_page(writer, scan, w, h)
    with (fixture_dir / "mixed.pdf").open("wb") as handle:
        writer.write(handle)
    add("mixed.pdf", "mixed", [{"text": "First page has native text", "page": 1}], [1], ocr_text="SCAN", ocr_pages=[2])

    writer = PdfWriter()
    _image_page(writer, scan, w, h, place_w=300)
    with (fixture_dir / "image_only.pdf").open("wb") as handle:
        writer.write(handle)
    add("image_only.pdf", "scanned", [], [], ocr_text="SCAN", ocr_pages=[1])

    _write_pdf(
        fixture_dir / "multicolumn.pdf",
        [
            [
                ("Left column heading", 72, 720, 14),
                ("left alpha bravo", 72, 690, 11),
                ("Right column heading", 320, 720, 14),
                ("right charlie delta", 320, 690, 11),
            ],
        ],
    )
    add(
        "multicolumn.pdf",
        "native_text",
        [{"text": "Left column heading", "page": 1}, {"text": "Right column heading", "page": 1}],
        [1],
        column_order=["Left column heading", "Right column heading"],
    )

    writer = PdfWriter()
    _text_page(
        writer,
        [
            ("Table 1: Synthetic metrics", 72, 740, 12),
            ("Metric | Value", 72, 710, 11),
            ("alpha | 12", 72, 690, 11),
            ("bravo | 34", 72, 670, 11),
        ],
    )
    _text_page(writer, [("Table 1 (continued)", 72, 740, 12), ("Metric | Value", 72, 710, 11), ("charlie | 56", 72, 690, 11)])
    with (fixture_dir / "tables.pdf").open("wb") as handle:
        writer.write(handle)
    add(
        "tables.pdf",
        "native_text",
        [],
        [1, 2],
        table_cells=["Metric", "Value", "alpha", "12", "bravo", "34", "charlie", "56"],
        table_captions=["Table 1: Synthetic metrics"],
        table_span=[1, 2],
    )

    figure_writer = PdfWriter()
    _figure_page(figure_writer, [("Figure section heading", 72, 720, 14)], scan, w, h, "Figure 1: Synthetic chart caption")
    with (fixture_dir / "figures.pdf").open("wb") as handle:
        figure_writer.write(handle)
    add(
        "figures.pdf",
        "native_text",
        [{"text": "Figure section heading", "page": 1}],
        [1],
        figure_captions=["Figure 1: Synthetic chart caption"],
    )

    _write_pdf(fixture_dir / "equation.pdf", [[("Equation sample", 72, 720, 14), ("E = mc^2", 72, 690, 12)]])
    add("equation.pdf", "native_text", [{"text": "E = mc^2", "page": 1}], [1], equations=["E = mc^2"])

    rotation_writer = PdfWriter()
    _text_page(rotation_writer, [("Rotated page text with sufficient length", 72, 720, 14)])
    rotation_writer.pages[0][NameObject("/Rotate")] = NumberObject(90)
    with (fixture_dir / "rotated.pdf").open("wb") as handle:
        rotation_writer.write(handle)
    add("rotated.pdf", "native_text", [{"text": "Rotated page text with sufficient length", "page": 1}], [1], rotation=90)

    _write_pdf(
        fixture_dir / "empty_page.pdf",
        [
            [("Only the first page has text", 72, 720, 14)],
            [],
        ],
    )
    add("empty_page.pdf", "mixed", [{"text": "Only the first page has text", "page": 1}], [1], empty_pages=[2])

    _write_pdf(fixture_dir / "large.pdf", [[(f"Page {number} marker word with sufficient length", 72, 720, 11)] for number in range(1, 61)])
    add("large.pdf", "native_text", [{"text": "Page 60 marker word with sufficient length", "page": 60}], list(range(1, 61)))

    (fixture_dir / "corrupt.pdf").write_bytes(b"%PDF-1.4\nnot a valid pdf structure\n%%EOF")
    add("corrupt.pdf", "corrupt", [], [])

    (fixture_dir / "ground_truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    return truth


def levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, char in enumerate(a, 1):
        current = [i]
        for j, other in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char != other)))
        previous = current
    return previous[-1]


def _ratio(value: float) -> float:
    return round(value, 4)


def _page_ref_accuracy(doc: NormalizedDocument, expected: list[dict[str, Any]]) -> float:
    if not expected:
        return 0.0
    per_page: dict[int, str] = {}
    for block in doc.blocks:
        per_page[block.page] = (per_page.get(block.page, "") + " " + block.text).strip()
    good = sum(1 for item in expected if str(item["text"]) in per_page.get(int(item["page"]), ""))
    return _ratio(good / len(expected))


def _table_cell_accuracy(doc: NormalizedDocument, expected: list[str]) -> float:
    if not expected:
        return 0.0
    actual = [cell.strip() for table in doc.tables for row in table.cells for cell in row]
    return _ratio(sum(1 for cell in expected if cell in actual) / len(expected))


def _caption_accuracy(doc: NormalizedDocument, expected: list[str]) -> float:
    if not expected:
        return 0.0
    captions = [f.caption or "" for f in doc.figures] + [t.caption or "" for t in doc.tables]
    return _ratio(sum(1 for caption in expected if any(caption in actual for actual in captions)) / len(expected))


def _coverage(doc: NormalizedDocument, expected: list[int]) -> float:
    if not expected:
        return 0.0
    covered = {block.page for block in doc.blocks if block.text.strip()}
    return _ratio(sum(1 for page in expected if page in covered) / len(expected))


def _ocr_reason() -> str:
    missing = []
    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        missing.append("rapidocr_onnxruntime not installed")
    if importlib.util.find_spec("pytesseract") is None:
        missing.append("pytesseract not installed")
    if shutil.which("tesseract") is None:
        missing.append("tesseract binary not on PATH")
    return "no OCR engine available: " + "; ".join(missing)


def build_results(fixture_dir: Path = FIXTURE_DIR) -> list[dict[str, Any]]:  # noqa: C901 - flat per-fixture metrics
    truth = json.loads((fixture_dir / "ground_truth.json").read_text(encoding="utf-8"))["fixtures"]
    docs: dict[str, NormalizedDocument] = {}
    for name in truth:
        docs[name] = ingest_pdf((fixture_dir / name).read_bytes(), filename=name)

    def result(
        capability: str, metric: str, value: float | None, unit: str, higher: bool, fixture: str, status: str, reason: str | None = None
    ) -> dict[str, Any]:
        return {
            "capability": capability,
            "metric": metric,
            "value": value,
            "unit": unit,
            "higher_is_better": higher,
            "fixture": fixture,
            "status": status,
            "reason": reason,
        }

    out: list[dict[str, Any]] = []
    for name, expected in truth.items():
        doc = docs[name]
        out.append(
            result(
                "ingest", "classification_accuracy", 1.0 if doc.kind == expected["expected_kind"] else 0.0, "ratio", True, name, "measured"
            )
        )
        if expected["page_refs"]:
            out.append(
                result("ingest", "page_ref_accuracy", _page_ref_accuracy(doc, expected["page_refs"]), "ratio", True, name, "measured")
            )
        if expected.get("table_cells"):
            out.append(
                result("ingest", "table_cell_accuracy", _table_cell_accuracy(doc, expected["table_cells"]), "ratio", True, name, "measured")
            )
        for key in ("table_captions", "figure_captions"):
            if expected.get(key):
                out.append(
                    result("ingest", "caption_association_accuracy", _caption_accuracy(doc, expected[key]), "ratio", True, name, "measured")
                )
        if expected.get("covered_pages"):
            out.append(result("ingest", "coverage", _coverage(doc, expected["covered_pages"]), "ratio", True, name, "measured"))

    engine = resolve_ocr_adapter()
    if engine.available():
        doc = ingest_pdf((fixture_dir / "image_only.pdf").read_bytes(), filename="image_only.pdf")
        expected_text = str(truth["image_only.pdf"]["ocr_text"])
        actual = " ".join(block.text for block in doc.blocks)
        distance = levenshtein(actual.strip(), expected_text.strip())
        out.append(result("ocr", "cer", _ratio(distance / max(1, len(expected_text))), "ratio", False, "image_only.pdf", "measured"))
        words_e, words_a = expected_text.split(), actual.split()
        token_distance = levenshtein(" ".join(words_a), " ".join(words_e))
        out.append(result("ocr", "wer", _ratio(token_distance / max(1, len(words_e))), "ratio", False, "image_only.pdf", "measured"))
    else:
        reason = _ocr_reason()
        for metric, higher in (("cer", False), ("wer", False)):
            out.append(result("ocr", metric, None, "ratio", higher, "image_only.pdf", "skipped", reason))

    out.append(
        result(
            "ocr",
            "human_verified_scan_accuracy",
            None,
            "ratio",
            True,
            "owner-provided scans",
            "skipped",
            "pending owner-provided human-verified scan data; synthetic fixtures are not real scans",
        )
    )
    return out


def validate_payload(payload: dict[str, Any]) -> None:
    if set(payload) != _TOP_KEYS:
        raise ValueError("invalid top-level keys")
    if not isinstance(payload["results"], list):
        raise ValueError("results must be a list")
    for entry in payload["results"]:
        if set(entry) != _RESULT_KEYS or entry["unit"] not in _VALID_UNITS:
            raise ValueError("invalid result entry")
        if entry["status"] == "skipped":
            if entry["value"] is not None or not str(entry["reason"] or "").strip():
                raise ValueError("skipped entries need null value and a reason")
        elif entry["status"] == "measured" and not isinstance(entry["value"], (int, float)):
            raise ValueError("measured entries need numeric values")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-dir", type=Path, default=FIXTURE_DIR)
    parser.add_argument("--out", type=Path, default=RESULT_PATH)
    parser.add_argument("--no-generate", action="store_true", help="reuse existing fixture files")
    args = parser.parse_args(argv)
    if not args.no_generate:
        generate_fixtures(args.fixtures_dir)
    results = build_results(args.fixtures_dir)
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        sha = "unknown"
    payload = {
        "suite": "pdf_ocr",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": sha,
        "env": {"os": platform.platform(), "python": platform.python_version()},
        "results": results,
    }
    validate_payload(payload)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    measured = sum(1 for entry in results if entry["status"] == "measured")
    skipped = sum(1 for entry in results if entry["status"] == "skipped")
    print(f"{measured} measured, {skipped} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
