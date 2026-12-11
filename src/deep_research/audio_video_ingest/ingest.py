"""End-to-end additive FV-09 ingestion. No DB schema; no network; no fake content."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from deep_research.audio_video_ingest.asr import AsrAdapter, resolve_asr_adapter
from deep_research.audio_video_ingest.audio import extract_audio_track
from deep_research.audio_video_ingest.diarization import DiarizationAdapter, apply_diarization, diarize
from deep_research.audio_video_ingest.formats import suffix_kind
from deep_research.audio_video_ingest.media_probe import frame_engine, probe_media
from deep_research.audio_video_ingest.models import (
    ASR_UNAVAILABLE,
    AUDIO,
    CORRUPT_MEDIA,
    DIARIZATION_NOT_REQUESTED,
    FRAMES_UNAVAILABLE,
    MEDIA_TOO_LARGE,
    MISSING_AUDIO_TRACK,
    OK,
    UNSUPPORTED_MEDIA,
    VIDEO,
    AsrResult,
    AvIngestResult,
    DiarizationResult,
    FrameSample,
    SlideText,
    VisualDescription,
)
from deep_research.audio_video_ingest.sampling import FrameSamplingPolicy, extract_video_frames_with_policy
from deep_research.audio_video_ingest.slides import (
    NullImageUnderstandingAdapter,
    OcrAdapter,
    slide_text_for_frames,
    visual_descriptions_for_frames,
)
from deep_research.audio_video_ingest.timeline import (
    build_timeline,
    timeline_chunks,
    timeline_to_blocks,
    transcript_entries,
)
from deep_research.document_ingest.figures import ImageUnderstandingAdapter
from deep_research.document_ingest.ocr_adapter import resolve_ocr_adapter
from deep_research.media.errors import MediaError


def _recording_id(path: Path, raw: bytes | None = None) -> str:
    h = hashlib.sha256()
    h.update(str(path.resolve()).encode("utf-8"))
    h.update(str(path.stat().st_size if path.exists() else 0).encode())
    if raw is not None:
        h.update(raw)
    else:
        try:
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
        except OSError:
            pass
    return h.hexdigest()[:16]


def ingest_av(  # noqa: C901 - flat sequential ingestion steps
    source: str | Path,
    *,
    asr_adapter: AsrAdapter | None = None,
    diarization_adapter: DiarizationAdapter | None = None,
    ocr_adapter: OcrAdapter | None = None,
    image_understander: ImageUnderstandingAdapter | None = None,
    frame_policy: FrameSamplingPolicy | None = None,
    extract_frames: bool = True,
    extract_audio: bool = True,
    language: str | None = None,
    max_bytes: int | None = None,
    recording_id: str | None = None,
    asr_preferred: str | None = None,
) -> AvIngestResult:
    """Ingest a local WAV/MP3/M4A/audio or video file into a unified timeline."""

    src = Path(source)
    source_file = str(src)
    warnings: list[str] = []
    kind_by_suffix = suffix_kind(src)
    metadata = probe_media(src, max_bytes=max_bytes)
    rid = recording_id or _recording_id(src)
    rec_source = source_file

    if metadata.status == MEDIA_TOO_LARGE:
        empty_asr = AsrResult(status=ASR_UNAVAILABLE, engine="unavailable", reason=MEDIA_TOO_LARGE, source_file=rec_source)
        return AvIngestResult(
            recording_id=rid,
            source_file=rec_source,
            media_type=kind_by_suffix,
            metadata=metadata,
            asr=empty_asr,
            diarization=DiarizationResult(status=DIARIZATION_NOT_REQUESTED),
            status=MEDIA_TOO_LARGE,
            warnings=tuple(warnings + list(metadata.warnings)),
        )
    if metadata.status in (CORRUPT_MEDIA, UNSUPPORTED_MEDIA) or not (metadata.has_audio or metadata.has_video):
        empty_asr = AsrResult(status=ASR_UNAVAILABLE, engine="unavailable", reason=metadata.status, source_file=rec_source)
        return AvIngestResult(
            recording_id=rid,
            source_file=rec_source,
            media_type=metadata.media_type,
            metadata=metadata,
            asr=empty_asr,
            diarization=DiarizationResult(status=DIARIZATION_NOT_REQUESTED),
            status=metadata.status,
            warnings=tuple(warnings + list(metadata.warnings)),
        )

    # ASR
    asr_engine = asr_adapter or resolve_asr_adapter(asr_preferred)
    asr_source = src
    extracted_audio: str | None = None
    temp_dir_obj: tempfile.TemporaryDirectory[str] | None = None
    try:
        if extract_audio and metadata.has_audio:
            try:
                temp_dir_obj = tempfile.TemporaryDirectory(prefix="fv09-audio-")
                extracted = extract_audio_track(src, temp_dir_obj.name, metadata=metadata)
                extracted_audio = str(extracted)
                asr_source = extracted
            except MediaError as exc:
                warnings.append(f"audio extraction skipped: {exc}")
                if getattr(exc, "kind", "") == MISSING_AUDIO_TRACK:
                    warnings.append(MISSING_AUDIO_TRACK)
        asr = asr_engine.transcribe(asr_source, language=language, source_file=rec_source)
    except Exception as exc:
        asr = AsrResult(
            status=ASR_UNAVAILABLE,
            engine=getattr(asr_engine, "name", "unknown"),
            engine_version=getattr(asr_engine, "version", None),
            reason=f"{type(exc).__name__}: {str(exc)[:160]}",
            source_file=rec_source,
        )
    if not metadata.has_audio:
        warnings.append(MISSING_AUDIO_TRACK)
        if asr.status == "ok":
            asr = AsrResult(
                status=ASR_UNAVAILABLE,
                segments=(),
                engine=asr.engine,
                engine_version=asr.engine_version,
                reason=MISSING_AUDIO_TRACK,
                source_file=rec_source,
            )
    segments = asr.segments

    # Diarization (optional)
    diar_adapter = diarization_adapter
    if diar_adapter is None:
        diarization = DiarizationResult(status=DIARIZATION_NOT_REQUESTED, engine="none", reason="not requested")
    else:
        diarization = diarize(asr_source, diar_adapter, source_file=rec_source)
    segments = apply_diarization(segments, diarization)
    # Rebuild transcript entries with speakers applied.
    t_entries = transcript_entries(rid, rec_source, segments, engine=asr.engine, engine_version=asr.engine_version)

    # Frames + slides + visuals
    frames: tuple[FrameSample, ...] = ()
    slides: tuple[SlideText, ...] = ()
    visuals: tuple[VisualDescription, ...] = ()
    policy = frame_policy or FrameSamplingPolicy()
    if extract_frames and metadata.media_type == VIDEO and metadata.has_video:
        if frame_engine() == "none":
            warnings.append(FRAMES_UNAVAILABLE)
        else:
            frame_list = extract_video_frames_with_policy(src, metadata, policy)
            frames = tuple(frame_list)
            ocr = ocr_adapter if ocr_adapter is not None else resolve_ocr_adapter(None)
            slides = slide_text_for_frames(rid, frames, ocr, source_file=rec_source)
            understander = image_understander or NullImageUnderstandingAdapter()
            visuals = visual_descriptions_for_frames(rid, frames, understander, source_file=rec_source)

    timeline = build_timeline(
        rid,
        rec_source,
        transcript_entries_=t_entries,
        slides=slides,
        visuals=visuals,
        speaker_turns=list(diarization.turns),
        asr_engine=asr.engine,
        asr_engine_version=asr.engine_version,
        diarization_engine=diarization.engine,
        diarization_engine_version=diarization.engine_version,
    )
    chunks = timeline_chunks(timeline)
    blocks = timeline_to_blocks(timeline)  # FV-08 Block reuse.

    media_type = VIDEO if metadata.media_type == VIDEO else (AUDIO if metadata.media_type == AUDIO else kind_by_suffix)
    if not metadata.has_audio:
        warnings.append(MISSING_AUDIO_TRACK)
    status = OK if (metadata.has_audio or metadata.has_video) else CORRUPT_MEDIA
    # Deduplicate warnings preserving order.
    seen: set[str] = set()
    deduped_list: list[str] = []
    for warning in warnings:
        if warning not in seen:
            seen.add(warning)
            deduped_list.append(warning)
    deduped = tuple(deduped_list)
    if temp_dir_obj is not None:
        temp_dir_obj.cleanup()
    return AvIngestResult(
        recording_id=rid,
        source_file=rec_source,
        media_type=media_type,
        metadata=metadata,
        asr=asr,
        diarization=diarization,
        timeline=timeline.entries,
        chunks=chunks,
        blocks=blocks,
        slides=slides,
        visuals=visuals,
        frames=frames,
        extracted_audio=extracted_audio,
        status=status,
        warnings=deduped,
        engine="ffmpeg" if frame_engine() != "none" else None,
        engine_version=None,
    )


def ingest_audio(source: str | Path, **kwargs: object) -> AvIngestResult:
    return ingest_av(source, extract_frames=False, **kwargs)  # type: ignore[arg-type]


def ingest_video(source: str | Path, **kwargs: object) -> AvIngestResult:
    return ingest_av(source, **kwargs)  # type: ignore[arg-type]
