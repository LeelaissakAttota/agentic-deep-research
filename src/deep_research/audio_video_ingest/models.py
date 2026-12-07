"""FV-09 audio/video ingestion data model.

Everything here is a plain value object: no DB schema, no network, no optional
dependency. Extraction is kept separate from interpretation. When no speech or
vision engine is available the model says so; it never invents transcript text,
speakers, descriptions or accuracy.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from deep_research.document_ingest.models import Block

AUDIO = "audio"
VIDEO = "video"
UNKNOWN = "unknown"

# Supported container/format families. WAV/MP3/M4A are required; extra entries
# are honest conveniences, not promises that every codec inside will decode.
SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".wav", ".wave", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".weba"}
)
SUPPORTED_VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".mpg", ".mpeg", ".ogv", ".ts"}
)
REQUIRED_AUDIO_FORMATS: tuple[str, ...] = ("WAV", "MP3", "M4A")

# Status constants. ASR in particular must never silently degrade to empty text.
ASR_OK = "ok"
ASR_UNAVAILABLE = "asr_unavailable"
ASR_NO_SPEECH = "no_speech"
ASR_UNSUPPORTED_LANGUAGE = "unsupported_language"
ASR_CORRUPT_MEDIA = "corrupt_media"
ASR_ERROR = "error"

DIARIZATION_OK = "ok"
DIARIZATION_UNAVAILABLE = "diarization_unavailable"
DIARIZATION_NOT_REQUESTED = "not_requested"

OCR_UNAVAILABLE = "ocr_unavailable"
OCR_NOT_NEEDED = "not_needed"
OCR_USED = "used"

UNDERSTANDING_UNAVAILABLE = "unavailable"
NULL_UNDERSTANDING = "null_adapter"
UNDERSTOOD = "described"

CORRUPT_MEDIA = "corrupt_media"
UNSUPPORTED_MEDIA = "unsupported_media"
MISSING_AUDIO_TRACK = "missing_audio_track"
MEDIA_TOO_LARGE = "media_too_large"
FRAMES_UNAVAILABLE = "frames_unavailable"
FFMPEG_UNAVAILABLE = "ffmpeg_unavailable"
OK = "ok"

KIND_TRANSCRIPT = "transcript"
KIND_SPEECH = "speech"
KIND_SPEAKER_TURN = "speaker_turn"
KIND_FRAME = "frame"
KIND_SLIDE_TEXT = "slide_text"
KIND_VISUAL_DESCRIPTION = "visual_description"


def _round(value: float | None, digits: int = 3) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


@dataclass(frozen=True)
class MediaMetadata:
    """What ``ffprobe``/PyAV can prove about a file; unknown fields stay ``None``."""

    source_file: str
    media_type: str = UNKNOWN  # audio | video | unknown
    container: str | None = None
    duration_seconds: float | None = None
    size_bytes: int | None = None
    bit_rate: int | None = None
    audio_streams: int = 0
    video_streams: int = 0
    has_audio: bool = False
    has_video: bool = False
    audio_codec: str | None = None
    video_codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    title: str | None = None
    status: str = OK
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["duration_seconds"] = _round(self.duration_seconds, 3)
        data["fps"] = _round(self.fps, 3)
        data["warnings"] = list(self.warnings)
        return data


@dataclass(frozen=True)
class TranscriptSegment:
    """One timestamped speech/text segment. ``text`` is only ever engine output."""

    start: float
    end: float
    text: str
    speaker: str | None = None
    language: str | None = None
    confidence: float | None = None
    segment_id: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AsrResult:
    """Speech-to-text result. ``status == 'asr_unavailable'`` means no text was produced."""

    status: str = ASR_UNAVAILABLE
    segments: tuple[TranscriptSegment, ...] = ()
    language: str | None = None
    language_confidence: float | None = None
    language_source: str | None = None  # e.g. "engine", "metadata", "user", None
    unsupported_language: bool = False
    engine: str = "unavailable"
    engine_version: str | None = None
    reason: str | None = None
    source_file: str | None = None
    duration_seconds: float | None = None

    @property
    def has_text(self) -> bool:
        return any(seg.text.strip() for seg in self.segments)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["segments"] = [seg.as_dict() for seg in self.segments]
        return data


@dataclass(frozen=True)
class SpeakerTurn:
    """Diarization turn; speaker labels are engine-provided, never invented."""

    start: float
    end: float
    speaker: str
    confidence: float | None = None


@dataclass(frozen=True)
class DiarizationResult:
    status: str = DIARIZATION_UNAVAILABLE  # ok | diarization_unavailable | not_requested
    turns: tuple[SpeakerTurn, ...] = ()
    engine: str = "unavailable"
    engine_version: str | None = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["turns"] = [asdict(turn) for turn in self.turns]
        return data


@dataclass(frozen=True)
class FrameSample:
    """One timestamped video frame. Not every source frame; see FrameSamplingPolicy."""

    timestamp: float
    frame_index: int | None = None
    image_bytes: bytes | None = None
    image_ref: str | None = None
    width: int | None = None
    height: int | None = None
    source_file: str | None = None
    engine: str = "ffmpeg"
    engine_version: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["image_bytes_len"] = len(self.image_bytes) if self.image_bytes is not None else 0
        data.pop("image_bytes", None)
        return data


@dataclass(frozen=True)
class SlideText:
    """OCR text from one frame, using FV-08 OcrAdapter. No slide-understanding claim."""

    recording_id: str
    frame_ts: float
    source_file: str
    text: str
    ocr_status: str = OCR_UNAVAILABLE  # used | not_needed | ocr_unavailable
    engine: str | None = None
    engine_version: str | None = None
    mean_confidence: float | None = None
    segment: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class VisualDescription:
    """Visual description from a pluggable image adapter; Null returns no claim."""

    recording_id: str
    frame_ts: float
    source_file: str
    description: str | None = None
    status: str = NULL_UNDERSTANDING  # null_adapter | described | unavailable
    adapter: str = "null"
    engine_version: str | None = None
    segment: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TimelineEntry:
    """Unified FV-09 timeline row with exact timestamps and provenance."""

    recording_id: str
    kind: str
    start: float
    end: float
    segment: int | None = None
    speaker: str | None = None
    frame_ts: float | None = None
    text: str = ""
    visual_description: str | None = None
    source_file: str = ""
    engine: str | None = None
    engine_version: str | None = None
    provenance: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["start"] = round(float(self.start), 3)
        data["end"] = round(float(self.end), 3)
        data["provenance"] = dict(self.provenance)
        return data


@dataclass(frozen=True)
class TimelineChunk:
    """Retrieval chunk over transcript/speech/slide/visual content with exact timestamps."""

    recording_id: str
    chunk_id: str
    kind: str
    text: str
    start: float
    end: float
    segment: int | None = None
    speaker: str | None = None
    frame_ts: float | None = None
    visual_description: str | None = None
    source_file: str = ""
    engine: str | None = None
    engine_version: str | None = None
    citation: str = ""
    provenance: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["start"] = round(float(self.start), 3)
        data["end"] = round(float(self.end), 3)
        data["provenance"] = dict(self.provenance)
        return data


@dataclass(frozen=True)
class AvIngestResult:
    """One ingested recording. Honest statuses; no schema changes; no fake content."""

    recording_id: str
    source_file: str
    media_type: str
    metadata: MediaMetadata
    asr: AsrResult
    diarization: DiarizationResult
    timeline: tuple[TimelineEntry, ...] = ()
    chunks: tuple[TimelineChunk, ...] = ()
    blocks: tuple[Block, ...] = ()
    slides: tuple[SlideText, ...] = ()
    visuals: tuple[VisualDescription, ...] = ()
    frames: tuple[FrameSample, ...] = ()
    extracted_audio: str | None = None
    status: str = OK
    warnings: tuple[str, ...] = ()
    engine: str | None = None
    engine_version: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "recording_id": self.recording_id,
            "source_file": self.source_file,
            "media_type": self.media_type,
            "metadata": self.metadata.as_dict(),
            "asr": self.asr.as_dict(),
            "diarization": self.diarization.as_dict(),
            "timeline": [entry.as_dict() for entry in self.timeline],
            "chunks": [chunk.as_dict() for chunk in self.chunks],
            "blocks": [block.as_dict() for block in self.blocks],
            "slides": [slide.as_dict() for slide in self.slides],
            "visuals": [visual.as_dict() for visual in self.visuals],
            "frames": [frame.as_dict() for frame in self.frames],
            "extracted_audio": self.extracted_audio,
            "status": self.status,
            "warnings": list(self.warnings),
            "engine": self.engine,
            "engine_version": self.engine_version,
        }
