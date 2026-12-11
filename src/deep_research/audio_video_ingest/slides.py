"""Slide text via FV-08 OCR adapter; visual description via FV-08 image adapter.

This module *reuses* ``deep_research.document_ingest.ocr_adapter`` and
``deep_research.document_ingest.figures``. It does not modify FV-08.
"""

from __future__ import annotations

from deep_research.audio_video_ingest.models import (
    NULL_UNDERSTANDING,
    OCR_NOT_NEEDED,
    OCR_UNAVAILABLE,
    OCR_USED,
    UNDERSTOOD,
    UNDERSTANDING_UNAVAILABLE,
    FrameSample,
    SlideText,
    VisualDescription,
)
from deep_research.document_ingest.figures import ImageUnderstandingAdapter, NullImageUnderstandingAdapter
from deep_research.document_ingest.models import OCR, Block
from deep_research.document_ingest.ocr_adapter import OcrAdapter, UnavailableOcrAdapter, resolve_ocr_adapter

# FV-08 extraction method label for OCR blocks; reuse, do not redefine FV-08 behavior.
OCR_EXTRACTION_METHOD = OCR


def slide_text_for_frame(
    recording_id: str, frame: FrameSample, adapter: OcrAdapter | None, *, source_file: str | None = None, segment: int | None = None
) -> SlideText:
    """OCR one timestamped frame. ``ocr_unavailable`` when no FV-08 OCR engine."""

    src = source_file or frame.source_file or ""
    data = frame.image_bytes
    if not data:
        return SlideText(
            recording_id=recording_id,
            frame_ts=frame.timestamp,
            source_file=src,
            text="",
            ocr_status=OCR_UNAVAILABLE,
            engine=None,
            engine_version=None,
            segment=segment,
        )
    ocr_adapter = adapter or UnavailableOcrAdapter()
    if not ocr_adapter.available():
        return SlideText(
            recording_id=recording_id,
            frame_ts=frame.timestamp,
            source_file=src,
            text="",
            ocr_status=OCR_UNAVAILABLE,
            engine=ocr_adapter.name,
            engine_version=ocr_adapter.version,
            segment=segment,
        )
    page = segment if segment is not None else 0
    result = ocr_adapter.ocr_image(data, page)
    if result is None or not any(line.text.strip() for line in result.lines):
        return SlideText(
            recording_id=recording_id,
            frame_ts=frame.timestamp,
            source_file=src,
            text="",
            ocr_status=OCR_NOT_NEEDED,
            engine=result.engine_name if result else ocr_adapter.name,
            engine_version=result.engine_version if result else ocr_adapter.version,
            segment=segment,
        )
    text = "\n".join(line.text.strip() for line in result.lines if line.text.strip())
    return SlideText(
        recording_id=recording_id,
        frame_ts=frame.timestamp,
        source_file=src,
        text=text,
        ocr_status=OCR_USED,
        engine=result.engine_name,
        engine_version=result.engine_version,
        mean_confidence=result.mean_confidence,
        segment=segment,
    )


def slide_text_for_frames(
    recording_id: str,
    frames: tuple[FrameSample, ...] | list[FrameSample],
    adapter: OcrAdapter | None = None,
    *,
    source_file: str | None = None,
) -> tuple[SlideText, ...]:
    ocr_adapter = adapter if adapter is not None else resolve_ocr_adapter(None)
    return tuple(
        slide_text_for_frame(recording_id, frame, ocr_adapter, source_file=source_file, segment=idx) for idx, frame in enumerate(frames)
    )


def visual_description_for_frame(
    recording_id: str,
    frame: FrameSample,
    adapter: ImageUnderstandingAdapter | None,
    *,
    source_file: str | None = None,
    segment: int | None = None,
) -> VisualDescription:
    """Use FV-08 ImageUnderstandingAdapter. Null/absent ⇒ no semantic claim."""

    src = source_file or frame.source_file or ""
    data = frame.image_bytes or b""
    understander = adapter or NullImageUnderstandingAdapter()
    adapter_name = understander.name
    if not understander.semantic:
        return VisualDescription(
            recording_id=recording_id,
            frame_ts=frame.timestamp,
            source_file=src,
            description=None,
            status=NULL_UNDERSTANDING,
            adapter=adapter_name,
            segment=segment,
        )
    try:
        description = understander.describe(data, page=segment if segment is not None else 0, bbox=None)
    except Exception:
        return VisualDescription(
            recording_id=recording_id,
            frame_ts=frame.timestamp,
            source_file=src,
            description=None,
            status=UNDERSTANDING_UNAVAILABLE,
            adapter=adapter_name,
            segment=segment,
        )
    return VisualDescription(
        recording_id=recording_id,
        frame_ts=frame.timestamp,
        source_file=src,
        description=description,
        status=UNDERSTOOD if description else NULL_UNDERSTANDING,
        adapter=adapter_name,
        segment=segment,
    )


def visual_descriptions_for_frames(
    recording_id: str,
    frames: tuple[FrameSample, ...] | list[FrameSample],
    adapter: ImageUnderstandingAdapter | None = None,
    *,
    source_file: str | None = None,
) -> tuple[VisualDescription, ...]:
    return tuple(
        visual_description_for_frame(recording_id, frame, adapter, source_file=source_file, segment=idx) for idx, frame in enumerate(frames)
    )


def slide_text_to_block(recording_id: str, slide: SlideText, ord_index: int) -> Block:
    """Map slide OCR to FV-08 Block (unchanged model); timestamps in provenance."""

    return Block(
        doc_id=recording_id,
        page=slide.segment if slide.segment is not None else 0,
        ord=ord_index,
        section="",
        text=slide.text,
        extraction_method=OCR_EXTRACTION_METHOD,
        provenance={
            "source": "slide_text",
            "recording_id": recording_id,
            "frame_ts": f"{slide.frame_ts:.3f}",
            "source_file": slide.source_file,
            "engine": str(slide.engine or "unknown"),
            "engine_version": str(slide.engine_version or "unknown"),
            "ocr_status": slide.ocr_status,
        },
    )


__all__: list[str] = [
    "ImageUnderstandingAdapter",
    "NullImageUnderstandingAdapter",
    "OcrAdapter",
    "slide_text_for_frame",
    "slide_text_for_frames",
    "slide_text_to_block",
    "visual_description_for_frame",
    "visual_descriptions_for_frames",
]
