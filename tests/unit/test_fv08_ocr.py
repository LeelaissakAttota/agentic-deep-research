"""FV-08 OCR adapter tests: unavailable path, fake engine with coords/confidence."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from deep_research.document_ingest.ocr_adapter import (
    FreeOcrAdapter,
    UnavailableOcrAdapter,
    ocr_blocks,
    pages_needing_ocr,
    resolve_ocr_adapter,
)
from deep_research.document_ingest.models import OCR, OCR_NOT_NEEDED, OCR_UNAVAILABLE, OCR_USED

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "doc_ingest"


@dataclass(frozen=True)
class _FakeOcr:
    available_flag: bool = True

    @property
    def name(self) -> str:
        return "fake"

    @property
    def version(self) -> str:
        return "9.9.9"

    def available(self) -> bool:
        return self.available_flag

    def ocr_image(self, data: bytes, page: int):
        from deep_research.document_ingest.ocr_adapter import OcrLine, OcrPageResult

        return OcrPageResult(
            page=page,
            lines=(OcrLine("SCAN", (1.0, 2.0, 3.0, 4.0), 0.91),),
            engine_name="fake",
            engine_version="9.9.9",
            mean_confidence=0.91,
            coords_available=True,
        )


def test_unavailable_adapter_never_returns_text() -> None:
    adapter = UnavailableOcrAdapter()
    assert adapter.available() is False
    assert adapter.ocr_image(b"anything", 1) is None


def test_pages_needing_ocr_uses_one_based_numbers() -> None:
    assert pages_needing_ocr(("a sufficiently long native text layer", "", "tiny")) == (2, 3)
    assert pages_needing_ocr(("a sufficiently long native text layer", "another long native text layer")) == ()


def test_ocr_unavailable_status_not_silent_empty() -> None:
    blocks, status, engine, version = ocr_blocks("doc", UnavailableOcrAdapter(), ("",), {1: [b"img"]}, 0)
    assert blocks == []
    assert status == OCR_UNAVAILABLE
    assert engine is None and version is None


def test_native_pages_do_not_request_ocr() -> None:
    blocks, status, _, _ = ocr_blocks("doc", _FakeOcr(), ("a long native text layer",), {}, 0)
    assert blocks == []
    assert status == OCR_NOT_NEEDED


def test_fake_engine_records_coords_version_confidence() -> None:
    blocks, status, engine, version = ocr_blocks("doc", _FakeOcr(), ("",), {1: [b"img"]}, 5)
    assert status == OCR_USED
    assert engine == "fake" and version == "9.9.9"
    assert len(blocks) == 1
    assert blocks[0].extraction_method == OCR
    assert blocks[0].bbox == (1.0, 2.0, 3.0, 4.0)
    assert blocks[0].confidence == 0.91
    assert blocks[0].provenance["engine"] == "fake"
    assert blocks[0].provenance["coords"] == "available"


def test_disabled_preferred_engine_is_unavailable() -> None:
    assert isinstance(resolve_ocr_adapter("off"), UnavailableOcrAdapter)
    assert isinstance(resolve_ocr_adapter("nonexistent_engine"), UnavailableOcrAdapter)


def test_default_adapter_is_available_or_explicitly_unavailable() -> None:
    adapter = resolve_ocr_adapter()
    assert adapter.available() in (True, False)
    if not adapter.available():
        assert isinstance(adapter, UnavailableOcrAdapter)


def test_free_adapter_available_matches_local_engine_probe() -> None:
    from deep_research.tools import ocr as local

    assert FreeOcrAdapter().available() == bool(local.engine_name())
