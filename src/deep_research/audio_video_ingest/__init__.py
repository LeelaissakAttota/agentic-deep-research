"""FV-09 additive audio/video ingestion + unified timeline.

No DB schema changes. No mandatory speech/vision engine. No network.
Reuses FV-08 ``deep_research.document_ingest`` normalized-block model and
OCR/image adapters without modifying them.
"""

from deep_research.audio_video_ingest.asr import (
    AsrAdapter,
    FasterWhisperAsrAdapter,
    ScriptedAsrAdapter,
    UnavailableAsrAdapter,
    resolve_asr_adapter,
)
from deep_research.audio_video_ingest.audio import extract_audio_track
from deep_research.audio_video_ingest.diarization import (
    DiarizationAdapter,
    ScriptedDiarizationAdapter,
    UnavailableDiarizationAdapter,
    apply_diarization,
    diarize,
)
from deep_research.audio_video_ingest.evaluation import compute_wer, synthetic_ground_truth_wer, word_error_rate
from deep_research.audio_video_ingest.formats import is_supported_media, supported_formats, suffix_kind
from deep_research.audio_video_ingest.ingest import ingest_audio, ingest_av, ingest_video
from deep_research.audio_video_ingest.media_probe import probe_media
from deep_research.audio_video_ingest.models import (
    AsrResult,
    AvIngestResult,
    DiarizationResult,
    FrameSample,
    MediaMetadata,
    SlideText,
    SpeakerTurn,
    TimelineChunk,
    TimelineEntry,
    TranscriptSegment,
    VisualDescription,
)
from deep_research.audio_video_ingest.sampling import FrameSamplingPolicy, sample_timestamps
from deep_research.audio_video_ingest.timeline import (
    Timeline,
    build_timeline,
    chunks_to_blocks,
    citation_for,
    fmt_timestamp,
    timeline_chunks,
    timeline_to_blocks,
)

__all__ = [
    "AsrAdapter",
    "AsrResult",
    "AvIngestResult",
    "DiarizationAdapter",
    "DiarizationResult",
    "FasterWhisperAsrAdapter",
    "FrameSample",
    "FrameSamplingPolicy",
    "MediaMetadata",
    "ScriptedAsrAdapter",
    "ScriptedDiarizationAdapter",
    "SlideText",
    "SpeakerTurn",
    "Timeline",
    "TimelineChunk",
    "TimelineEntry",
    "TranscriptSegment",
    "UnavailableAsrAdapter",
    "UnavailableDiarizationAdapter",
    "VisualDescription",
    "apply_diarization",
    "build_timeline",
    "chunks_to_blocks",
    "citation_for",
    "compute_wer",
    "diarize",
    "extract_audio_track",
    "fmt_timestamp",
    "ingest_audio",
    "ingest_av",
    "ingest_video",
    "is_supported_media",
    "probe_media",
    "resolve_asr_adapter",
    "sample_timestamps",
    "supported_formats",
    "suffix_kind",
    "synthetic_ground_truth_wer",
    "timeline_chunks",
    "timeline_to_blocks",
    "word_error_rate",
]
