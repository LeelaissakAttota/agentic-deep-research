"""Unified FV-09 timeline model + retrieval chunks with exact timestamps."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from deep_research.audio_video_ingest.models import (
    KIND_SLIDE_TEXT,
    KIND_SPEAKER_TURN,
    KIND_SPEECH,
    KIND_TRANSCRIPT,
    KIND_VISUAL_DESCRIPTION,
    SlideText,
    TimelineChunk,
    TimelineEntry,
    TranscriptSegment,
    VisualDescription,
)
from deep_research.document_ingest.models import Block

CAPTION = "caption"
FIGURE_REF = "figure_ref"

# FV-08 extraction_method labels reused for timeline-derived blocks.
TRANSCRIPT = "transcript"
SLIDE_TEXT = "slide_text"
VISUAL_DESCRIPTION = "visual_description"
FRAME = "frame"
SPEAKER_TURN = "speaker_turn"


def fmt_timestamp(seconds: float | None) -> str:
    """``mm:ss.mmm`` (``h:mm:ss.mmm`` past an hour). Exact to millisecond."""

    if seconds is None:
        return "00:00.000"
    ms = max(0, int(round(float(seconds) * 1000)))
    total_seconds, ms_part = divmod(ms, 1000)
    hours, rest = divmod(total_seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}.{ms_part:03d}"
    return f"{minutes:02d}:{secs:02d}.{ms_part:03d}"


def citation_for(recording_id: str, start: float, end: float, *, source_file: str | None = None, frame_ts: float | None = None) -> str:
    src = source_file or recording_id
    if frame_ts is not None:
        return f"{src}#{fmt_timestamp(frame_ts)}"
    return f"{src}#{fmt_timestamp(start)}-{fmt_timestamp(end)}"


def _chunk_id(recording_id: str, kind: str, start: float, end: float, text: str, ord_index: int) -> str:
    digest = hashlib.sha1(f"{recording_id}|{kind}|{start:.3f}|{end:.3f}|{ord_index}|{text}".encode("utf-8")).hexdigest()
    return digest[:20]


@dataclass(frozen=True)
class Timeline:
    """FV-09 unified timeline."""

    recording_id: str
    source_file: str
    entries: tuple[TimelineEntry, ...] = ()

    def sorted_entries(self) -> tuple[TimelineEntry, ...]:
        return tuple(sorted(self.entries, key=lambda e: (e.start, e.end, e.kind)))


def transcript_entries(
    recording_id: str, source_file: str, segments: tuple[TranscriptSegment, ...], *, engine: str | None, engine_version: str | None
) -> list[TimelineEntry]:
    entries: list[TimelineEntry] = []
    for i, seg in enumerate(segments):
        if not seg.text.strip():
            continue
        seg_index = seg.segment_id if seg.segment_id is not None else i
        entries.append(
            TimelineEntry(
                recording_id=recording_id,
                kind=KIND_TRANSCRIPT,
                start=seg.start,
                end=seg.end,
                segment=seg_index,
                speaker=seg.speaker,
                frame_ts=None,
                text=seg.text,
                source_file=source_file,
                engine=engine,
                engine_version=engine_version,
                provenance={
                    "source": "asr",
                    "segment": str(seg_index),
                    "start": f"{seg.start:.3f}",
                    "end": f"{seg.end:.3f}",
                    "recording_id": recording_id,
                    "source_file": source_file,
                    "engine": str(engine or "unknown"),
                    "engine_version": str(engine_version or "unknown"),
                },
            )
        )
    return entries


def slide_entries(slides: tuple[SlideText, ...], *, engine_version: str | None = None) -> list[TimelineEntry]:
    entries: list[TimelineEntry] = []
    for slide in slides:
        if not slide.text.strip():
            continue
        entries.append(
            TimelineEntry(
                recording_id=slide.recording_id,
                kind=KIND_SLIDE_TEXT,
                start=slide.frame_ts,
                end=slide.frame_ts,
                segment=slide.segment,
                speaker=None,
                frame_ts=slide.frame_ts,
                text=slide.text,
                source_file=slide.source_file,
                engine=slide.engine,
                engine_version=slide.engine_version or engine_version,
                provenance={
                    "source": "slide_text",
                    "ocr_status": slide.ocr_status,
                    "frame_ts": f"{slide.frame_ts:.3f}",
                    "recording_id": slide.recording_id,
                    "source_file": slide.source_file,
                    "engine": str(slide.engine or "unknown"),
                    "engine_version": str(slide.engine_version or "unknown"),
                },
            )
        )
    return entries


def visual_entries(visuals: tuple[VisualDescription, ...]) -> list[TimelineEntry]:
    entries: list[TimelineEntry] = []
    for visual in visuals:
        # Null adapter contributes no semantic description; still a timestamped frame event if desired.
        if not (visual.description or "").strip():
            continue
        entries.append(
            TimelineEntry(
                recording_id=visual.recording_id,
                kind=KIND_VISUAL_DESCRIPTION,
                start=visual.frame_ts,
                end=visual.frame_ts,
                segment=visual.segment,
                speaker=None,
                frame_ts=visual.frame_ts,
                text=visual.description or "",
                visual_description=visual.description,
                source_file=visual.source_file,
                engine=visual.adapter,
                engine_version=visual.engine_version,
                provenance={
                    "source": "visual_description",
                    "status": visual.status,
                    "adapter": visual.adapter,
                    "frame_ts": f"{visual.frame_ts:.3f}",
                    "recording_id": visual.recording_id,
                    "source_file": visual.source_file,
                },
            )
        )
    return entries


def speaker_entries(
    recording_id: str, source_file: str, turns: list[Any], *, engine: str | None, engine_version: str | None
) -> list[TimelineEntry]:
    entries: list[TimelineEntry] = []
    for i, turn in enumerate(turns):
        start = float(getattr(turn, "start", 0.0))
        end = float(getattr(turn, "end", start))
        speaker = getattr(turn, "speaker", None)
        entries.append(
            TimelineEntry(
                recording_id=recording_id,
                kind=KIND_SPEAKER_TURN,
                start=start,
                end=end,
                segment=i,
                speaker=speaker,
                frame_ts=None,
                text="",
                source_file=source_file,
                engine=engine,
                engine_version=engine_version,
                provenance={"source": "diarization", "speaker": str(speaker or "unknown")},
            )
        )
    return entries


def build_timeline(
    recording_id: str,
    source_file: str,
    *,
    transcript_entries_: list[TimelineEntry] | None = None,
    slides: tuple[SlideText, ...] = (),
    visuals: tuple[VisualDescription, ...] = (),
    speaker_turns: list[Any] | None = None,
    asr_engine: str | None = None,
    asr_engine_version: str | None = None,
    diarization_engine: str | None = None,
    diarization_engine_version: str | None = None,
) -> Timeline:
    entries: list[TimelineEntry] = []
    entries.extend(transcript_entries_ or [])
    entries.extend(slide_entries(slides))
    entries.extend(visual_entries(visuals))
    if speaker_turns:
        entries.extend(
            speaker_entries(recording_id, source_file, speaker_turns, engine=diarization_engine, engine_version=diarization_engine_version)
        )
    ordered = sorted(entries, key=lambda e: (e.start, e.end, e.kind))
    return Timeline(recording_id=recording_id, source_file=source_file, entries=tuple(ordered))


def timeline_chunks(timeline: Timeline) -> tuple[TimelineChunk, ...]:
    """Retrieval chunks over transcript/segments/slide text/visual descriptions; exact timestamps kept."""

    chunks: list[TimelineChunk] = []
    for idx, entry in enumerate(timeline.entries):
        text = (entry.text or entry.visual_description or "").strip()
        if not text:
            continue
        if entry.kind not in (KIND_TRANSCRIPT, KIND_SPEECH, KIND_SLIDE_TEXT, KIND_VISUAL_DESCRIPTION):
            continue
        kind = entry.kind
        citation = citation_for(entry.recording_id, entry.start, entry.end, source_file=entry.source_file, frame_ts=entry.frame_ts)
        prov = dict(entry.provenance)
        prov.update(
            {
                "kind": kind,
                "start": f"{entry.start:.3f}",
                "end": f"{entry.end:.3f}",
                "citation": citation,
                "recording_id": entry.recording_id,
                "source_file": entry.source_file,
            }
        )
        if entry.speaker is not None:
            prov["speaker"] = entry.speaker
        if entry.frame_ts is not None:
            prov["frame_ts"] = f"{entry.frame_ts:.3f}"
        if entry.engine:
            prov["engine"] = entry.engine
        if entry.engine_version:
            prov["engine_version"] = entry.engine_version
        chunks.append(
            TimelineChunk(
                recording_id=entry.recording_id,
                chunk_id=_chunk_id(entry.recording_id, kind, entry.start, entry.end, text, idx),
                kind=kind,
                text=text,
                start=entry.start,
                end=entry.end,
                segment=entry.segment,
                speaker=entry.speaker,
                frame_ts=entry.frame_ts,
                visual_description=entry.visual_description,
                source_file=entry.source_file,
                engine=entry.engine,
                engine_version=entry.engine_version,
                citation=citation,
                provenance=prov,
            )
        )
    return tuple(chunks)


def chunks_to_blocks(chunks: tuple[TimelineChunk, ...] | list[TimelineChunk]) -> tuple[Block, ...]:
    """Reuse FV-08 normalized ``Block``; timestamps/provenance preserved. No FV-08 changes."""

    blocks: list[Block] = []
    for ord_index, chunk in enumerate(chunks):
        method = {
            KIND_TRANSCRIPT: TRANSCRIPT,
            KIND_SPEECH: TRANSCRIPT,
            KIND_SLIDE_TEXT: SLIDE_TEXT,
            KIND_VISUAL_DESCRIPTION: VISUAL_DESCRIPTION,
        }.get(chunk.kind, chunk.kind)
        prov = dict(chunk.provenance)
        prov.update(
            {
                "recording_id": chunk.recording_id,
                "start": f"{chunk.start:.3f}",
                "end": f"{chunk.end:.3f}",
                "citation": chunk.citation,
                "source_file": chunk.source_file,
            }
        )
        if chunk.speaker:
            prov["speaker"] = chunk.speaker
        if chunk.frame_ts is not None:
            prov["frame_ts"] = f"{chunk.frame_ts:.3f}"
        if chunk.engine:
            prov["engine"] = chunk.engine
        if chunk.engine_version:
            prov["engine_version"] = chunk.engine_version
        page = chunk.segment if chunk.segment is not None else int(max(0.0, round(chunk.start)))
        blocks.append(
            Block(
                doc_id=chunk.recording_id, page=page, ord=ord_index, section="", text=chunk.text, extraction_method=method, provenance=prov
            )
        )
    return tuple(blocks)


def timeline_to_blocks(timeline: Timeline) -> tuple[Block, ...]:
    return chunks_to_blocks(timeline_chunks(timeline))
