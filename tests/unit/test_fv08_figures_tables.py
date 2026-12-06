"""FV-08 figure/table tests: bbox, captions, cross-page tables, Null adapter."""

from __future__ import annotations

from pathlib import Path

from deep_research.document_ingest import ingest_pdf
from deep_research.document_ingest.figures import NullImageUnderstandingAdapter, embedded_images
from deep_research.document_ingest.models import CAPTION, FIGURE_REF, TABLE, NULL_UNDERSTANDING

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "doc_ingest"


def _doc(name: str):
    return ingest_pdf((FIXTURES / name).read_bytes(), filename=name)


def test_embedded_figure_has_page_bbox_and_caption() -> None:
    doc = _doc("figures.pdf")
    assert len(doc.figures) == 1
    figure = doc.figures[0]
    assert figure.page == 1
    assert figure.bbox is not None and len(figure.bbox) == 4
    assert figure.caption == "Figure 1: Synthetic chart caption"
    assert figure.association_method == "nearest_below"
    assert figure.caption_confidence > 0.0


def test_null_image_understanding_never_claims_understanding() -> None:
    adapter = NullImageUnderstandingAdapter()
    assert adapter.semantic is False
    assert adapter.describe(b"bytes", 1, (0.0, 0.0, 1.0, 1.0)) is None
    doc = _doc("figures.pdf")
    figure = doc.figures[0]
    assert figure.understanding is None
    assert figure.understanding_status == NULL_UNDERSTANDING
    assert figure.understanding_adapter == "null"
    assert doc.image_understanding_status == NULL_UNDERSTANDING


def test_figure_reference_block_exists_for_retrieval() -> None:
    doc = _doc("image_only.pdf")
    assert any(block.extraction_method == FIGURE_REF for block in doc.blocks)
    assert all(block.figure_ref for block in doc.blocks if block.extraction_method == FIGURE_REF)


def test_table_cells_and_caption_are_separate_from_interpretation() -> None:
    doc = _doc("tables.pdf")
    assert doc.tables
    table = doc.tables[0]
    assert ("alpha", "12") in table.cells
    assert table.caption == "Table 1: Synthetic metrics"
    assert table.interpretation is None
    assert any(block.extraction_method == TABLE and block.table_ref == table.table_id for block in doc.blocks)
    assert any(block.extraction_method == CAPTION and block.table_ref == table.table_id for block in doc.blocks)


def test_table_across_pages_keeps_page_span() -> None:
    doc = _doc("tables.pdf")
    spans = {table.page_span for table in doc.tables}
    assert (1, 2) in spans
    assert any(row and row[0] == "charlie" for table in doc.tables for row in table.cells)


def test_image_inventory_uses_content_addressed_ref() -> None:
    from deep_research.document_ingest.classify import inspect_pdf

    reader = inspect_pdf((FIXTURES / "figures.pdf").read_bytes()).reader
    images = embedded_images(reader)
    assert len(images) == 1
    assert len(images[0].image_ref) == 16
    assert isinstance(images[0].image_format, str)
