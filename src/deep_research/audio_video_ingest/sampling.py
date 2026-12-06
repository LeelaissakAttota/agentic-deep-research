"""Configurable frame sampling. Documented policy: **not every frame**."""

from __future__ import annotations

import io
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deep_research.audio_video_ingest.media_probe import (
    ffmpeg_path,
    frame_engine,
    frame_engine_version,
    require_ffmpeg,
)
from deep_research.audio_video_ingest.models import FRAMES_UNAVAILABLE, FrameSample, MediaMetadata
from deep_research.media import frames as frames_mod
from deep_research.media.errors import MediaError, MediaUnavailable

# Reuse FV existing media frame sampler semantics, but expose an explicit policy.
sample_times = frames_mod.sample_times

FRAME_WIDTH = frames_mod.FRAME_WIDTH


@dataclass(frozen=True)
class FrameSamplingPolicy:
    """How many frames to sample and where. Not every frame by default.

    mode:
      - ``uniform``: ``max_frames`` centered in equal slices (FV media ``sample_times``).
      - ``every_n_seconds``: one frame per ``interval_seconds``, capped by ``max_frames``.
      - ``count``: exactly ``max_frames`` uniform samples.
    """

    mode: str = "uniform"
    max_frames: int = 8
    interval_seconds: float | None = None
    start_offset_seconds: float = 0.0
    end_offset_seconds: float = 0.0
    include_start: bool = False
    include_end: bool = False
    not_every_frame: bool = True

    def __post_init__(self) -> None:
        if self.max_frames < 0:
            raise ValueError("max_frames must be >= 0")
        if self.interval_seconds is not None and self.interval_seconds <= 0:
            raise ValueError("interval_seconds must be > 0 when set")

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "max_frames": self.max_frames,
            "interval_seconds": self.interval_seconds,
            "start_offset_seconds": self.start_offset_seconds,
            "end_offset_seconds": self.end_offset_seconds,
            "include_start": self.include_start,
            "include_end": self.include_end,
            "not_every_frame": self.not_every_frame,
        }


def sample_timestamps(duration: float | None, policy: FrameSamplingPolicy | None = None) -> list[float]:
    """Timestamps to sample; never returns every source frame unless duration < 1 and max_frames allows."""

    pol = policy or FrameSamplingPolicy()
    if duration is None or duration <= 0 or pol.max_frames == 0:
        return []
    total = max(0.0, float(duration))
    start = max(0.0, min(pol.start_offset_seconds, total))
    end = max(start, total - max(0.0, pol.end_offset_seconds))
    span = end - start
    if span <= 0:
        return [round(start, 2)] if pol.max_frames >= 1 else []
    cap = max(0, pol.max_frames)
    if pol.mode == "every_n_seconds" and pol.interval_seconds:
        count = max(1, int(span / pol.interval_seconds))
        count = min(count, cap)
        if count == 0:
            return []
        # center within equal slices to avoid black leader frames
        step = span / count
        times = [start + step * (i + 0.5) for i in range(count)]
    else:
        count = cap
        if count == 0:
            return []
        step = span / count
        times = [start + step * (i + 0.5) for i in range(count)]
    if pol.include_start:
        times[0] = start
    if pol.include_end:
        times[-1] = max(start, end - 1e-3)
    out: list[float] = []
    for t in sorted(times):
        r = round(min(max(start, t), max(start, end - 1e-3)), 2)
        if r not in out:
            out.append(r)
    return out


def extract_video_frames(source: str | Path, timestamps: list[float], *, source_file: str | None = None,
                         policy: FrameSamplingPolicy | None = None) -> list[FrameSample]:
    """Extract JPEG frames at timestamps. Frames that fail to decode are skipped, not faked."""

    src = Path(source)
    engine = frame_engine()
    version = frame_engine_version()
    if engine == "none":
        raise MediaUnavailable("ffmpeg on PATH or PyAV for keyframes", "install ffmpeg; no external processing is used")
    pol = policy or FrameSamplingPolicy()
    src_name = source_file or str(src)
    shots: list[tuple[float, bytes]]
    try:
        shots = frames_mod.extract_frames(src, timestamps)
    except (MediaError, MediaUnavailable):
        shots = []
    samples: list[FrameSample] = []
    for idx, (ts, data) in enumerate(shots):
        width = height = None
        try:
            from PIL import Image

            with Image.open(io.BytesIO(data)) as im:
                width, height = im.size
        except Exception:
            width = height = None
        samples.append(FrameSample(timestamp=ts, frame_index=idx, image_bytes=data, image_ref=None,
                                   width=width, height=height, source_file=src_name, engine=engine,
                                   engine_version=version))
    return samples


def extract_video_frames_with_policy(source: str | Path, metadata: MediaMetadata | None = None,
                                     policy: FrameSamplingPolicy | None = None) -> list[FrameSample]:
    duration = metadata.duration_seconds if metadata else None
    times = sample_timestamps(duration, policy)
    return extract_video_frames(source, times, policy=policy)


def frames_status(metadata: MediaMetadata, policy: FrameSamplingPolicy | None = None) -> str:
    if frame_engine() == "none":
        return FRAMES_UNAVAILABLE
    if not metadata.has_video:
        return "no_video"
    if sample_timestamps(metadata.duration_seconds, policy) == []:
        return "no_timestamps"
    return "ok"
