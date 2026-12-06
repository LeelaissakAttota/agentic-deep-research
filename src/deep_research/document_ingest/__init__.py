"""FV-08 modular PDF/document ingestion (native text, OCR, tables, figures, chunks)."""

from deep_research.document_ingest.models import Block, Figure, Link, NormalizedDocument, Page, Table
from deep_research.document_ingest.pipeline import ingest_pdf

__all__ = [
    "Block",
    "Figure",
    "Link",
    "NormalizedDocument",
    "Page",
    "Table",
    "ingest_pdf",
]
