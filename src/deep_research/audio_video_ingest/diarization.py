"""Optional speaker diarization. No pyannote installed; honest unavailable."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from deep_research.audio_video_ingest.models import (
    DIARIZATION_NOT_REQUESTED,
    DIARIZATION_OK,
    DIARIZATION_UNAVAILABLE,
    DiarizationResult,
    SpeakerTurn,
    TranscriptSegment,
)


class DiarizationAdapter(Protocol):
    name: str
    version: str | None

    def available(self) -> bool: ...

    def diarize(self, path: Path, *, source_file: str | None = None) -> tuple[SpeakerTurn, ...]: ...


class UnavailableDiarizationAdapter:
    """Default: no diarization engine; never invents speakers."""

    name = "unavailable"
    version: str | None = None

    def available(self) -> bool:
        return False

    def diarize(self, path: Path, *, source_file: str | None = None) -> tuple[SpeakerTurn, ...]:
        return ()


class ScriptedDiarizationAdapter:
    """Test/pluggable adapter returning pre-set turns. Not a production engine."""

    def __init__(self, turns: tuple[SpeakerTurn, ...], name: str = "scripted", version: str | None = None) -> None:
        self.turns = turns
        self.name = name
        self.version = version

    def available(self) -> bool:
        return True

    def diarize(self, path: Path, *, source_file: str | None = None) -> tuple[SpeakerTurn, ...]:
        return self.turns


def diarize(path: Path, adapter: DiarizationAdapter | None, *, source_file: str | None = None) -> DiarizationResult:
    if adapter is None:
        return DiarizationResult(status=DIARIZATION_NOT_REQUESTED, turns=(), engine="none", reason="diarization not requested")
    if not adapter.available():
        return DiarizationResult(
            status=DIARIZATION_UNAVAILABLE,
            turns=(),
            engine=adapter.name,
            engine_version=adapter.version,
            reason="no diarization engine installed; not inventing speakers",
        )
    try:
        turns = adapter.diarize(path, source_file=source_file)
    except Exception as exc:
        return DiarizationResult(
            status=DIARIZATION_UNAVAILABLE,
            turns=(),
            engine=adapter.name,
            engine_version=adapter.version,
            reason=f"{type(exc).__name__}: {str(exc)[:160]}",
        )
    return DiarizationResult(
        status=DIARIZATION_OK if turns else DIARIZATION_UNAVAILABLE,
        turns=turns,
        engine=adapter.name,
        engine_version=adapter.version,
        reason=None if turns else "engine returned no turns",
    )


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def apply_diarization(segments: tuple[TranscriptSegment, ...], diarization: DiarizationResult) -> tuple[TranscriptSegment, ...]:
    """Assign speaker by maximum time overlap. No-op unless diarization is ``ok``."""

    if diarization.status != DIARIZATION_OK or not diarization.turns:
        return segments
    out: list[TranscriptSegment] = []
    for seg in segments:
        best_speaker: str | None = seg.speaker
        best_overlap = 0.0
        for turn in diarization.turns:
            overlap = _overlap(seg.start, seg.end, turn.start, turn.end)
            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = turn.speaker
        out.append(
            TranscriptSegment(
                start=seg.start,
                end=seg.end,
                text=seg.text,
                speaker=best_speaker,
                language=seg.language,
                confidence=seg.confidence,
                segment_id=seg.segment_id,
            )
        )
    return tuple(out)
