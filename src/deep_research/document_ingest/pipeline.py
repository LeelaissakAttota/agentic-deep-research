"""Ingest one PDF into a normalized, provenance-preserving document."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Any

from deep_research.document_ingest.classify import inspect_pdf
from deep_research.document_ingest.extract import extract_native
from deep_research.document_ingest.figures import (
    ImageUnderstandingAdapter,
    NullImageUnderstandingAdapter,
    build_figures,
    embedded_images,
)
from deep_research.document_ingest.models import (
    CAPTION,
    ENCRYPTED_UNSUPPORTED,
    FIGURE_REF,
    CORRUPT,
    NULL_UNDERSTANDING,
    OCR_SKIPPED,
    Block,
    NormalizedDocument,
    Page,
    SCANNED,
    TABLE,
)
from deep_research.document_ingest.ocr_adapter import (
    MIN_PAGE_CHARS,
    OcrAdapter,
    ocr_blocks,
    resolve_ocr_adapter,
)
from deep_research.document_ingest.tables import extract_tables

MAX_PAGES = 200


@dataclass(frozen=True)
class IngestOptions:
    doc_id: str | None = None
    ocr_adapter: OcrAdapter | None = None
    image_understander: ImageUnderstandingAdapter | None = None
    max_pages: int = MAX_PAGES
    ocr_min_chars: int = MIN_PAGE_CHARS


def _unavailable(raw: bytes, filename: str, reason: str, kind: str, doc_id: str) -> NormalizedDocument:
    return NormalizedDocument(
        doc_id=doc_id,
        filename=filename,
        kind=kind,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        page_count=0,
        metadata={"filename": filename},
        warnings=(reason,),
        ocr_status=OCR_SKIPPED,
        image_understanding_status=NULL_UNDERSTANDING,
    )


def ingest_pdf(  # noqa: C901 - flat sequential ingestion steps
    raw: bytes, filename: str = "document.pdf", *, options: IngestOptions | None = None
) -> NormalizedDocument:
    """Classify, extract, OCR-if-needed and normalize a PDF. Never fails silently."""

    opts = options or IngestOptions()
    digest = hashlib.sha256(raw).hexdigest()
    doc_id = opts.doc_id or digest[:16]
    inspection = inspect_pdf(raw)
    if inspection.kind in (CORRUPT, ENCRYPTED_UNSUPPORTED):
        return _unavailable(raw, filename, inspection.reason, inspection.kind, doc_id)
    reader: Any = inspection.reader
    if reader is None:
        return _unavailable(raw, filename, "PDF could not be read", CORRUPT, doc_id)

    native = extract_native(reader, doc_id)
    images = embedded_images(reader)
    images_by_page: dict[int, list[bytes]] = {}
    for image in images:
        images_by_page.setdefault(image.page, []).append(image.data)

    preferred_ocr = os.environ.get("ADR_PDF_OCR_ENGINE")
    adapter: OcrAdapter = opts.ocr_adapter or resolve_ocr_adapter(preferred_ocr)
    ocr, ocr_status, engine, engine_version = ocr_blocks(
        doc_id, adapter, inspection.page_texts, images_by_page, len(native.blocks), opts.ocr_min_chars
    )
    understander = opts.image_understander or NullImageUnderstandingAdapter()
    figures = build_figures(doc_id, reader, images, understander)
    tables = extract_tables(reader, doc_id)

    extra: list[Block] = list(ocr)
    ord_index = len(native.blocks) + len(ocr)
    for figure in figures:
        if figure.caption:
            extra.append(
                Block(
                    doc_id=doc_id,
                    page=figure.caption_page or figure.page,
                    ord=ord_index,
                    section="",
                    text=figure.caption,
                    extraction_method=CAPTION,
                    confidence=figure.caption_confidence,
                    figure_ref=figure.figure_id,
                    provenance={"source": "figure_caption", "association": figure.association_method, "page": str(figure.page)},
                )
            )
        else:
            extra.append(
                Block(
                    doc_id=doc_id,
                    page=figure.page,
                    ord=ord_index,
                    section="",
                    text=f"[Figure {figure.figure_id} on page {figure.page}]",
                    extraction_method=FIGURE_REF,
                    confidence=0.5,
                    figure_ref=figure.figure_id,
                    provenance={"source": "figure_reference", "page": str(figure.page)},
                )
            )
        ord_index += 1
    for table in tables:
        extra.append(
            Block(
                doc_id=doc_id,
                page=table.page,
                ord=ord_index,
                section="",
                text="\n".join(" | ".join(row) for row in table.cells),
                extraction_method=TABLE,
                confidence=table.confidence,
                table_ref=table.table_id,
                provenance={"source": "table_cells", "page_span": f"{table.page_span[0]}-{table.page_span[1]}"},
            )
        )
        ord_index += 1
        if table.caption:
            extra.append(
                Block(
                    doc_id=doc_id,
                    page=table.caption_page or table.page,
                    ord=ord_index,
                    section="",
                    text=table.caption,
                    extraction_method=CAPTION,
                    confidence=table.caption_confidence,
                    table_ref=table.table_id,
                    provenance={"source": "table_caption", "association": table.association_method, "page": str(table.page)},
                )
            )
            ord_index += 1

    blocks = tuple(sorted(list(native.blocks) + extra, key=lambda block: (block.page, block.ord)))
    pages = tuple(
        Page(
            number=page.number,
            rotation=page.rotation,
            text=page.text,
            detected_page_number=page.detected_page_number,
            image_refs=tuple(image.image_ref for image in images if image.page == page.number),
        )
        for page in native.pages
    )
    warnings: list[str] = [inspection.reason]
    if ocr_status == "ocr_unavailable" and inspection.kind in (SCANNED, "mixed"):
        warnings.append("ocr_unavailable: no OCR engine installed; scanned pages have no extracted text")
    empty_pages = [page.number for page in pages if not page.text.strip() and not page.image_refs]
    if empty_pages:
        warnings.append(f"empty pages: {empty_pages}")
    if not blocks:
        warnings.append("no extractable content")

    metadata = dict(inspection.metadata)
    metadata["filename"] = filename
    metadata["classification_reason"] = inspection.reason
    return NormalizedDocument(
        doc_id=doc_id,
        filename=filename,
        kind=inspection.kind,
        source_sha256=digest,
        page_count=inspection.page_count,
        metadata=metadata,
        pages=pages,
        blocks=blocks,
        figures=figures,
        tables=tables,
        links=native.links,
        ocr_status=ocr_status,
        ocr_engine=engine,
        ocr_version=engine_version,
        image_understanding_status=(NULL_UNDERSTANDING if understander.name == "null" else "adapter"),
        image_understanding_adapter=understander.name,
        warnings=tuple(warnings),
    )


def ingest_many(files: list[tuple[str, bytes]], *, options: IngestOptions | None = None) -> list[NormalizedDocument]:
    """Ingest several files; duplicate bytes yield the same ``doc_id``."""

    return [ingest_pdf(raw, name, options=options) for name, raw in files]
