"""Normalized document model for FV-08 ingestion.

Every block, figure and table carries document and page provenance so retrieval
chunks can keep ``doc_id`` / ``page`` references end to end. Interpretation is
kept separate from extracted values: the default image-understanding adapter is
``null`` and never claims semantic understanding.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

NATIVE_TEXT = "native_text"
SCANNED = "scanned"
MIXED = "mixed"
ENCRYPTED_UNSUPPORTED = "encrypted_unsupported"
CORRUPT = "corrupt"

NATIVE = "native_text"
OCR = "ocr"
TABLE = "table"
CAPTION = "caption"
FIGURE_REF = "figure_ref"
EQUATION = "equation"

OCR_UNAVAILABLE = "ocr_unavailable"
OCR_NOT_NEEDED = "not_needed"
OCR_USED = "used"
OCR_PARTIAL = "partial"
OCR_SKIPPED = "skipped"

NULL_UNDERSTANDING = "null_adapter"
NOT_ATTEMPTED = "not_attempted"
UNDERSTOOD = "described"

Bbox = tuple[float, float, float, float]


@dataclass(frozen=True)
class Block:
    """One retrievable unit of a document, with extraction provenance."""

    doc_id: str
    page: int
    ord: int
    section: str
    text: str
    extraction_method: str
    block_id: str = ""
    confidence: float = 1.0
    figure_ref: str | None = None
    table_ref: str | None = None
    bbox: Bbox | None = None
    provenance: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.block_id:
            object.__setattr__(self, "block_id", f"{self.doc_id}:p{self.page}:b{self.ord}")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Figure:
    """An embedded image: extracted facts only, no semantic interpretation."""

    doc_id: str
    page: int
    figure_id: str
    image_ref: str
    image_format: str
    width: int
    height: int
    bbox: Bbox | None = None
    caption: str | None = None
    caption_page: int | None = None
    caption_confidence: float = 0.0
    association_method: str = "none"
    understanding: str | None = None
    understanding_status: str = NOT_ATTEMPTED
    understanding_adapter: str = "null"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Table:
    """Raw table cells and structure; ``interpretation`` stays empty by default."""

    doc_id: str
    page: int
    table_id: str
    cells: tuple[tuple[str, ...], ...]
    page_span: tuple[int, int]
    bbox: Bbox | None = None
    caption: str | None = None
    caption_page: int | None = None
    caption_confidence: float = 0.0
    association_method: str = "none"
    extraction_method: str = "heuristic_text"
    confidence: float = 0.0
    interpretation: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["cells"] = [list(row) for row in self.cells]
        data["page_span"] = list(self.page_span)
        return data


@dataclass(frozen=True)
class Page:
    number: int
    rotation: int = 0
    text: str = ""
    detected_page_number: str | None = None
    image_refs: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Link:
    page: int
    uri: str
    rect: Bbox | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class NormalizedDocument:
    doc_id: str
    filename: str
    kind: str
    source_sha256: str
    page_count: int
    metadata: dict[str, str] = field(default_factory=dict)
    pages: tuple[Page, ...] = ()
    blocks: tuple[Block, ...] = ()
    figures: tuple[Figure, ...] = ()
    tables: tuple[Table, ...] = ()
    links: tuple[Link, ...] = ()
    ocr_status: str = OCR_NOT_NEEDED
    ocr_engine: str | None = None
    ocr_version: str | None = None
    image_understanding_status: str = NOT_ATTEMPTED
    image_understanding_adapter: str = "null"
    warnings: tuple[str, ...] = ()

    @property
    def has_text(self) -> bool:
        return any(block.text.strip() for block in self.blocks)

    def as_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "filename": self.filename,
            "kind": self.kind,
            "source_sha256": self.source_sha256,
            "page_count": self.page_count,
            "metadata": dict(self.metadata),
            "pages": [p.as_dict() for p in self.pages],
            "blocks": [b.as_dict() for b in self.blocks],
            "figures": [f.as_dict() for f in self.figures],
            "tables": [t.as_dict() for t in self.tables],
            "links": [lnk.as_dict() for lnk in self.links],
            "ocr_status": self.ocr_status,
            "ocr_engine": self.ocr_engine,
            "ocr_version": self.ocr_version,
            "image_understanding_status": self.image_understanding_status,
            "image_understanding_adapter": self.image_understanding_adapter,
            "warnings": list(self.warnings),
        }
