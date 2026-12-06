"""FV-08 native extraction tests: order, rotation, sections, equations, limits."""

from __future__ import annotations

from pathlib import Path

from deep_research.document_ingest import ingest_pdf
from deep_research.document_ingest.classify import inspect_pdf
from deep_research.document_ingest.extract import extract_native, page_lines
from deep_research.document_ingest.figures import embedded_images
from deep_research.document_ingest.models import EQUATION, NATIVE

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "doc_ingest"


def _doc(name: str):
    return ingest_pdf((FIXTURES / name).read_bytes(), filename=name)


def test_native_text_heading_section_and_page_number() -> None:
    doc = _doc("native.pdf")
    texts = [block.text for block in doc.blocks]
    assert "Introduction to synthetic documents" in texts
    assert doc.pages[0].detected_page_number == "1"
    assert any(block.section.startswith("Introduction") for block in doc.blocks if block.page == 1)
    assert all(block.page in (1, 2) for block in doc.blocks)


def test_bbox_recorded_for_native_lines() -> None:
    doc = _doc("native.pdf")
    native = [block for block in doc.blocks if block.extraction_method == NATIVE]
    assert native
    assert all(block.bbox is not None and len(block.bbox) == 4 for block in native)


def test_multi_column_reading_order() -> None:
    reader = inspect_pdf((FIXTURES / "multicolumn.pdf").read_bytes()).reader
    lines = [text for _, text in page_lines(reader.pages[0])]
    left = next(i for i, line in enumerate(lines) if "Left column" in line)
    right = next(i for i, line in enumerate(lines) if "Right column" in line)
    assert left < right


def test_rotated_page_records_rotation_and_text() -> None:
    doc = _doc("rotated.pdf")
    assert doc.pages[0].rotation == 90
    assert any("Rotated page text" in block.text for block in doc.blocks)


def test_equation_text_is_separate_block() -> None:
    doc = _doc("equation.pdf")
    equations = [block for block in doc.blocks if block.extraction_method == EQUATION]
    assert any("E = mc^2" in block.text for block in equations)


def test_empty_page_is_warned_about() -> None:
    doc = _doc("empty_page.pdf")
    assert doc.page_count == 2
    assert any("empty pages" in warning for warning in doc.warnings)
    assert not any(block.page == 2 for block in doc.blocks)


def test_corrupt_document_is_not_silently_empty() -> None:
    doc = _doc("corrupt.pdf")
    assert doc.kind == "corrupt"
    assert doc.blocks == ()
    assert doc.warnings


def test_large_pdf_page_references_stay_accurate() -> None:
    doc = _doc("large.pdf")
    assert doc.page_count == 60
    assert any(block.page == 60 and "Page 60" in block.text for block in doc.blocks)


def test_low_res_scan_image_is_inventoried() -> None:
    reader = inspect_pdf((FIXTURES / "image_only.pdf").read_bytes()).reader
    images = embedded_images(reader)
    assert len(images) == 1
    assert images[0].width == 64 and images[0].height == 64
    assert images[0].image_ref
    assert images[0].bbox is not None


def test_duplicate_document_has_same_doc_id() -> None:
    raw = (FIXTURES / "native.pdf").read_bytes()
    first, second = ingest_pdf(raw, "one.pdf"), ingest_pdf(raw, "two.pdf")
    assert first.doc_id == second.doc_id
    assert first.source_sha256 == second.source_sha256


def test_native_extraction_uses_supplied_doc_id() -> None:
    reader = inspect_pdf((FIXTURES / "native.pdf").read_bytes()).reader
    result = extract_native(reader, "custom-id")
    assert all(block.doc_id == "custom-id" for block in result.blocks)
    assert result.links == ()
