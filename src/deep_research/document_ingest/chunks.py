"""Retrieval integration: chunk normalized blocks while keeping doc and page references."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from deep_research.core.attachment_context import select_attachment_sources
from deep_research.document_ingest.models import Bbox, NormalizedDocument
from deep_research.evidence.evidence import Evidence
from deep_research.evidence.source import Source
from deep_research.rag.chunking import Chunk


@dataclass(frozen=True)
class DocChunk:
    doc_id: str
    page: int
    section: str
    text: str
    extraction_method: str
    confidence: float
    figure_ref: str | None = None
    table_ref: str | None = None
    bbox: Bbox | None = None
    chunk_id: str = ""
    provenance: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.chunk_id:
            digest = hashlib.sha1(f"{self.doc_id}|{self.page}|{self.extraction_method}|{self.text}".encode("utf-8")).hexdigest()[:20]
            object.__setattr__(self, "chunk_id", digest)

    def as_attachment_chunk(self) -> dict[str, Any]:
        """Shape consumed by ``attachment_context.select_attachment_sources``."""

        return {
            "page": self.page,
            "text": self.text,
            "doc_id": self.doc_id,
            "section": self.section,
            "figure_ref": self.figure_ref,
            "table_ref": self.table_ref,
            "extraction_method": self.extraction_method,
            "confidence": self.confidence,
            "bbox": list(self.bbox) if self.bbox else None,
            "provenance": dict(self.provenance),
        }

    def as_rag_chunk(self, run_id: str, ord_index: int, title: str = "") -> Chunk:
        """Map into the existing RAG ``Chunk`` type; doc + page stay in stable fields."""

        return Chunk(
            chunk_id=f"{self.doc_id}:{self.chunk_id}",
            run_id=run_id,
            kind="source",
            ord=ord_index,
            text=self.text,
            citations=[],
            title=title or self.doc_id,
            section=f"p{self.page} {self.section}".strip(),
            doc_hash=self.doc_id,
            source_id=f"{self.doc_id}#p{self.page}",
        )


def to_doc_chunks(doc: NormalizedDocument) -> tuple[DocChunk, ...]:
    """One chunk per normalized block, preserving every provenance field."""

    return tuple(
        DocChunk(
            doc_id=block.doc_id,
            page=block.page,
            section=block.section,
            text=block.text,
            extraction_method=block.extraction_method,
            confidence=block.confidence,
            figure_ref=block.figure_ref,
            table_ref=block.table_ref,
            bbox=block.bbox,
            provenance=dict(block.provenance),
        )
        for block in doc.blocks
        if block.text.strip()
    )


def to_rag_chunks(doc: NormalizedDocument, run_id: str) -> tuple[Chunk, ...]:
    return tuple(chunk.as_rag_chunk(run_id, index, doc.filename) for index, chunk in enumerate(to_doc_chunks(doc)))


def to_attachment_entries(doc: NormalizedDocument) -> tuple[dict[str, Any], ...]:
    """Entries for the existing attachment→evidence pipeline."""

    return (
        {
            "kind": "pdf",
            "title": doc.filename,
            "page_count": doc.page_count,
            "has_text": doc.has_text,
            "note": doc.metadata.get("classification_reason"),
            "image_count": len(doc.figures),
            "doc_id": doc.doc_id,
            "chunks": [chunk.as_attachment_chunk() for chunk in to_doc_chunks(doc)],
        },
    )


def retrieve_document_sources(doc: NormalizedDocument, query: str, *, max_chunks: int = 8) -> tuple[list[Source], list[Evidence]]:
    """Prove end-to-end page provenance through the existing attachment selector."""

    return select_attachment_sources(list(to_attachment_entries(doc)), query, max_chunks=max_chunks, max_chars=1_500)
