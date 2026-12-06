"""FV-08 classification tests: native, scanned, mixed, encrypted, corrupt."""

from __future__ import annotations

import io
from pathlib import Path

from pypdf import PdfWriter

from deep_research.document_ingest.classify import classify_pdf, inspect_pdf
from deep_research.document_ingest.models import CORRUPT, ENCRYPTED_UNSUPPORTED, MIXED, NATIVE_TEXT, SCANNED

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "doc_ingest"


def _raw(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_classify_native_text() -> None:
    assert classify_pdf(_raw("native.pdf")) == NATIVE_TEXT
    assert classify_pdf(_raw("large.pdf")) == NATIVE_TEXT


def test_classify_scanned_image_only() -> None:
    assert classify_pdf(_raw("image_only.pdf")) == SCANNED


def test_classify_mixed_page_layer() -> None:
    assert classify_pdf(_raw("mixed.pdf")) == MIXED


def test_classify_corrupt_pdf() -> None:
    inspection = inspect_pdf(_raw("corrupt.pdf"))
    assert inspection.kind == CORRUPT
    assert inspection.reader is None
    assert inspection.reason


def test_classify_non_pdf_bytes() -> None:
    assert classify_pdf(b"plain text, not a pdf") == CORRUPT
    assert classify_pdf(b"") == CORRUPT


def test_classify_encrypted_unsupported() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("owner-password")
    buf = io.BytesIO()
    writer.write(buf)
    inspection = inspect_pdf(buf.getvalue())
    assert inspection.kind == ENCRYPTED_UNSUPPORTED
    assert inspection.encrypted is True


def test_inspection_reports_page_count_and_metadata() -> None:
    inspection = inspect_pdf(_raw("large.pdf"))
    assert inspection.page_count == 60
    assert len(inspection.page_texts) == 60
    assert "usable text layer" in inspection.reason
