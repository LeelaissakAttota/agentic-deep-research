"""Document classification: native text, scanned, mixed, encrypted or corrupt."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from deep_research.document_ingest.models import CORRUPT, ENCRYPTED_UNSUPPORTED, MIXED, NATIVE_TEXT, SCANNED

MIN_TEXT_CHARS = 20


@dataclass(frozen=True)
class Inspection:
    kind: str
    reader: Any | None
    page_texts: tuple[str, ...]
    metadata: dict[str, str]
    page_count: int
    encrypted: bool
    reason: str


def _metadata(reader: Any) -> dict[str, str]:
    info = reader.metadata
    out: dict[str, str] = {}
    if info is None:
        return out
    for key in ("title", "author", "subject", "creator", "producer"):
        value = getattr(info, key, None)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()[:500]
    return out


def _page_text(page: Any) -> str:
    try:
        return str(page.extract_text() or "")
    except Exception:  # hostile or unusual page content stream
        return ""


def inspect_pdf(raw: bytes) -> Inspection:
    """Classify a PDF without modifying it. Never raises on malformed input."""

    if not raw.startswith(b"%PDF-"):
        return Inspection(CORRUPT, None, (), {}, 0, False, "missing %PDF header")
    try:
        reader = PdfReader(io.BytesIO(raw), strict=False)
        encrypted = bool(reader.is_encrypted)
        if encrypted:
            return Inspection(ENCRYPTED_UNSUPPORTED, None, (), {}, 0, True,
                              "encrypted PDFs are not supported")
        count = len(reader.pages)
    except (PdfReadError, ValueError, TypeError, OSError, KeyError) as exc:
        return Inspection(CORRUPT, None, (), {}, 0, False, f"unreadable PDF ({type(exc).__name__})")
    except Exception as exc:  # pypdf raises varied internal errors on hostile files
        return Inspection(CORRUPT, None, (), {}, 0, False, f"unreadable PDF ({type(exc).__name__})")
    if count == 0:
        return Inspection(CORRUPT, reader, (), _metadata(reader), 0, False, "PDF has no pages")
    texts = tuple(_page_text(page) for page in reader.pages)
    with_text = sum(1 for text in texts if len(text.strip()) >= MIN_TEXT_CHARS)
    if with_text == 0:
        kind = SCANNED
        reason = "no page has a usable text layer"
    elif with_text == count:
        kind = NATIVE_TEXT
        reason = "every page has a usable text layer"
    else:
        kind = MIXED
        reason = f"{with_text} of {count} pages have a usable text layer"
    return Inspection(kind, reader, texts, _metadata(reader), count, False, reason)


def classify_pdf(raw: bytes) -> str:
    """Convenience wrapper returning only the classification string."""

    return inspect_pdf(raw).kind
