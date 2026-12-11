"""Pluggable page-level OCR adapter with an honest unavailable path."""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Protocol

from deep_research.document_ingest.models import Bbox, OCR, OCR_NOT_NEEDED, OCR_PARTIAL, OCR_UNAVAILABLE, OCR_USED, Block

MIN_PAGE_CHARS = 20


@dataclass(frozen=True)
class OcrLine:
    text: str
    bbox: Bbox | None
    confidence: float | None


@dataclass(frozen=True)
class OcrPageResult:
    page: int
    lines: tuple[OcrLine, ...]
    engine_name: str
    engine_version: str | None
    mean_confidence: float | None
    coords_available: bool


class OcrAdapter(Protocol):
    name: str
    version: str | None

    def available(self) -> bool: ...

    def ocr_image(self, data: bytes, page: int) -> OcrPageResult | None: ...


class UnavailableOcrAdapter:
    """Default when no engine is installed: never returns empty text silently."""

    name: str = "unavailable"
    version: str | None = None

    def available(self) -> bool:
        return False

    def ocr_image(self, data: bytes, page: int) -> OcrPageResult | None:
        return None


_PACKAGES = {"rapidocr": "rapidocr-onnxruntime", "tesseract": "pytesseract"}


class FreeOcrAdapter:
    """Wraps the project's existing local OCR helper (no new dependency, no network)."""

    name: str = "free_local"
    version: str | None = None

    def __init__(self) -> None:
        from deep_research.tools import ocr as local_ocr

        self._ocr = local_ocr

    def available(self) -> bool:
        return bool(self._ocr.engine_name())

    def ocr_image(self, data: bytes, page: int) -> OcrPageResult | None:
        result = self._ocr.ocr_image(data)
        if result is None or not str(result.text).strip():
            return None
        engine = str(result.engine)
        lines = tuple(
            OcrLine(text=line.strip(), bbox=None, confidence=result.confidence) for line in result.text.splitlines() if line.strip()
        )
        package = _PACKAGES.get(engine)
        engine_version: str | None = None
        if package:
            try:
                engine_version = version(package)
            except PackageNotFoundError:
                engine_version = None
        return OcrPageResult(
            page=page,
            lines=lines,
            engine_name=engine,
            engine_version=engine_version,
            mean_confidence=result.confidence,
            coords_available=False,
        )


def resolve_ocr_adapter(preferred: str | None = None) -> OcrAdapter:
    """Return an available adapter or the explicit ``ocr_unavailable`` adapter."""

    if preferred and preferred.strip().lower() in ("off", "none", "0", "false"):
        return UnavailableOcrAdapter()
    if preferred and preferred.strip().lower() not in ("auto", "free_local"):
        return UnavailableOcrAdapter()
    try:
        adapter = FreeOcrAdapter()
    except Exception:
        return UnavailableOcrAdapter()
    return adapter if adapter.available() else UnavailableOcrAdapter()


def pages_needing_ocr(page_texts: tuple[str, ...], min_chars: int = MIN_PAGE_CHARS) -> tuple[int, ...]:
    """1-based page numbers whose native text layer is absent or too small."""

    return tuple(number for number, text in enumerate(page_texts, 1) if len(text.strip()) < min_chars)


def ocr_blocks(
    doc_id: str,
    adapter: OcrAdapter,
    page_texts: tuple[str, ...],
    images_by_page: dict[int, list[bytes]],
    start_ord: int,
    min_chars: int = MIN_PAGE_CHARS,
) -> tuple[list[Block], str, str | None, str | None]:
    """OCR image-only pages. Returns (blocks, status, engine, engine_version)."""

    needed = pages_needing_ocr(page_texts, min_chars)
    if not needed:
        return [], OCR_NOT_NEEDED, None, None
    if not adapter.available():
        return [], OCR_UNAVAILABLE, None, None
    blocks: list[Block] = []
    engine: str | None = None
    engine_version: str | None = None
    succeeded = 0
    ord_index = start_ord
    for page in needed:
        for data in images_by_page.get(page, []):
            result = adapter.ocr_image(data, page)
            if result is None or not result.lines:
                continue
            succeeded += 1
            engine, engine_version = result.engine_name, result.engine_version
            for line in result.lines:
                confidence = (
                    line.confidence
                    if line.confidence is not None
                    else (result.mean_confidence if result.mean_confidence is not None else 0.5)
                )
                blocks.append(
                    Block(
                        doc_id=doc_id,
                        page=page,
                        ord=ord_index,
                        section="",
                        text=line.text,
                        extraction_method=OCR,
                        confidence=confidence,
                        bbox=line.bbox,
                        provenance={
                            "source": "ocr",
                            "engine": result.engine_name,
                            "engine_version": str(result.engine_version or "unknown"),
                            "coords": "available" if result.coords_available else "unavailable",
                            "page": str(page),
                        },
                    )
                )
                ord_index += 1
    if succeeded == 0:
        return [], OCR_UNAVAILABLE, None, None
    status = OCR_USED if succeeded == len(needed) else OCR_PARTIAL
    return blocks, status, engine, engine_version
