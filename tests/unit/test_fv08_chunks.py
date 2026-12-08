"""FV-08 retrieval integration: doc/page provenance survives chunking and selection."""

from __future__ import annotations

import os
from pathlib import Path

from deep_research.document_ingest import ingest_pdf
from deep_research.document_ingest.chunks import (
    retrieve_document_sources,
    to_attachment_entries,
    to_doc_chunks,
    to_rag_chunks,
)
from deep_research.document_ingest.models import CAPTION, FIGURE_REF, NATIVE, OCR, TABLE
from deep_research.document_ingest.ocr_adapter import resolve_ocr_adapter

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "doc_ingest"

# Same resolver the ingestion pipeline uses, so the assertion matches the engine
# that is actually available (never fabricated when absent).
HAVE_OCR = resolve_ocr_adapter(os.environ.get("ADR_PDF_OCR_ENGINE")).available()


def _doc(name: str):
    return ingest_pdf((FIXTURES / name).read_bytes(), filename=name)


def test_doc_chunks_keep_doc_and_page_refs() -> None:
    doc = _doc("native.pdf")
    chunks = to_doc_chunks(doc)
    assert chunks
    assert all(chunk.doc_id == doc.doc_id for chunk in chunks)
    assert all(isinstance(chunk.page, int) and chunk.page >= 1 for chunk in chunks)
    assert all(chunk.chunk_id and chunk.provenance.get("page") for chunk in chunks)


def test_rag_chunks_encode_page_in_stable_fields() -> None:
    doc = _doc("native.pdf")
    rag = to_rag_chunks(doc, "run-1")
    assert rag
    assert all(chunk.doc_hash == doc.doc_id for chunk in rag)
    assert all(chunk.source_id.startswith(f"{doc.doc_id}#p") for chunk in rag)
    assert all(chunk.section.startswith("p") for chunk in rag)
    assert all(chunk.run_id == "run-1" for chunk in rag)


def test_attachment_entries_preserve_extraction_method_and_refs() -> None:
    doc = _doc("tables.pdf")
    entries = to_attachment_entries(doc)
    assert len(entries) == 1
    assert entries[0]["doc_id"] == doc.doc_id
    assert entries[0]["kind"] == "pdf"
    chunk = entries[0]["chunks"][0]
    for key in ("page", "doc_id", "section", "figure_ref", "table_ref", "extraction_method", "provenance"):
        assert key in chunk


def test_retrieval_sources_keep_page_in_metadata() -> None:
    doc = _doc("native.pdf")
    sources, evidence = retrieve_document_sources(doc, "Results summary")
    assert sources and evidence
    assert all(source.metadata.get("attachment") is True for source in sources)
    assert all(item.metadata.get("page") is not None for item in evidence)
    assert all(source.title.startswith(doc.filename) for source in sources)


def test_tables_and_captions_are_retrievable_chunks() -> None:
    doc = _doc("tables.pdf")
    methods = {chunk.extraction_method for chunk in to_doc_chunks(doc)}
    assert TABLE in methods and CAPTION in methods


def test_ocr_and_figure_ref_chunks_are_retrievable() -> None:
    scanned = _doc("image_only.pdf")
    chunks = to_doc_chunks(scanned)
    methods = {chunk.extraction_method for chunk in chunks}
    assert FIGURE_REF in methods
    if HAVE_OCR:
        ocr_chunks = [chunk for chunk in chunks if chunk.extraction_method == OCR]
        assert ocr_chunks
        assert all(chunk.text.strip() for chunk in ocr_chunks)
        sources, evidence = retrieve_document_sources(scanned, ocr_chunks[0].text)
        assert sources and evidence
        assert any(item.content == ocr_chunks[0].text for item in evidence)
        assert any(source.metadata.get("page") == ocr_chunks[0].page for source in sources)
    else:
        assert OCR not in methods  # no engine installed: never fabricate OCR chunks


def test_native_block_chunks_exist() -> None:
    doc = _doc("native.pdf")
    assert NATIVE in {chunk.extraction_method for chunk in to_doc_chunks(doc)}
