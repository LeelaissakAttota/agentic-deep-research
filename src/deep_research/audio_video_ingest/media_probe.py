"""Probe local media with ``ffprobe`` (fallback PyAV). Read-only; never network."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from deep_research.audio_video_ingest.formats import suffix_kind
from deep_research.audio_video_ingest.models import (
    AUDIO,
    CORRUPT_MEDIA,
    FFMPEG_UNAVAILABLE,
    MEDIA_TOO_LARGE,
    UNKNOWN,
    UNSUPPORTED_MEDIA,
    VIDEO,
    MediaMetadata,
)
from deep_research.media.errors import MediaError, MediaUnavailable

_FFPROBE_TIMEOUT = 60


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffmpeg_available() -> bool:
    return bool(ffmpeg_path() and ffprobe_path())


def _ffmpeg_version() -> str | None:
    exe = ffmpeg_path()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, timeout=15, check=False).stdout.decode("utf-8", errors="replace")
    except (subprocess.SubprocessError, OSError):
        return None
    first = (out.splitlines() or [""])[0].strip()
    return first or None


def frame_engine() -> str:
    if ffmpeg_available():
        return "ffmpeg"
    try:
        import importlib.util

        if importlib.util.find_spec("av") is not None:
            return "pyav"
    except Exception:
        return "none"
    return "none"


def frame_engine_version() -> str | None:
    engine = frame_engine()
    if engine == "ffmpeg":
        return _ffmpeg_version()
    if engine == "pyav":
        try:
            from importlib.metadata import PackageNotFoundError, version

            return version("av")
        except (PackageNotFoundError, Exception):
            return None
    return None


def _parse_fps(stream: dict[str, Any]) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = stream.get(key)
        if not raw or raw in ("0/0", "N/A"):
            continue
        try:
            if isinstance(raw, str) and "/" in raw:
                num, den = raw.split("/", 1)
                denominator = float(den)
                if denominator == 0:
                    continue
                value = float(num) / denominator
            else:
                value = float(raw)
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if value > 0:
            return value
    return None


def _ffprobe_json(path: Path) -> dict[str, Any]:
    exe = ffprobe_path()
    if not exe:
        raise MediaUnavailable("ffprobe", "install ffmpeg/ffprobe on PATH")
    cmd = [exe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=_FFPROBE_TIMEOUT, check=False)
    except (subprocess.SubprocessError, OSError) as exc:
        raise MediaError("ffprobe could not read the media file.", CORRUPT_MEDIA) from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()[:200]
        raise MediaError(f"ffprobe could not read the media file. {detail}".strip(), CORRUPT_MEDIA)
    try:
        info = json.loads(proc.stdout or b"{}")
    except ValueError as exc:
        raise MediaError("ffprobe returned invalid JSON.", CORRUPT_MEDIA) from exc
    return dict(info) if isinstance(info, dict) else {}


def probe_media(path: str | Path, *, max_bytes: int | None = None) -> MediaMetadata:  # noqa: C901
    """Return metadata or a ``MediaMetadata(status=...)``; raise nothing for corrupt input."""

    source = Path(path)
    source_file = str(source)
    kind_by_suffix = suffix_kind(source)
    size_bytes: int | None = None
    try:
        size_bytes = source.stat().st_size
    except OSError:
        return MediaMetadata(
            source_file=source_file, media_type=UNKNOWN, status=CORRUPT_MEDIA, warnings=("file not found or not readable",)
        )
    if max_bytes is not None and size_bytes > max_bytes:
        return MediaMetadata(
            source_file=source_file,
            media_type=kind_by_suffix,
            size_bytes=size_bytes,
            status=MEDIA_TOO_LARGE,
            warnings=(f"size {size_bytes} > max_bytes {max_bytes}",),
        )
    if not source.is_file():
        return MediaMetadata(source_file=source_file, media_type=UNKNOWN, status=CORRUPT_MEDIA, warnings=("not a file",))
    if kind_by_suffix == UNKNOWN:
        return MediaMetadata(
            source_file=source_file,
            media_type=UNKNOWN,
            size_bytes=size_bytes,
            status=UNSUPPORTED_MEDIA,
            warnings=("unsupported media extension",),
        )
    if not ffprobe_path():
        # Fallback PyAV
        try:
            import av

            with av.open(str(source)) as container:
                av_duration = float(container.duration or 0) / 1_000_000.0
                av_has_video = bool(container.streams.video)
                av_has_audio = bool(container.streams.audio)
                av_media_type = VIDEO if av_has_video else (AUDIO if av_has_audio else kind_by_suffix)
                av_audio_streams = len(container.streams.audio)
                av_video_streams = len(container.streams.video)
                return MediaMetadata(
                    source_file=source_file,
                    media_type=av_media_type,
                    size_bytes=size_bytes,
                    duration_seconds=av_duration,
                    audio_streams=av_audio_streams,
                    video_streams=av_video_streams,
                    has_audio=av_has_audio,
                    has_video=av_has_video,
                )
        except Exception:
            return MediaMetadata(
                source_file=source_file,
                media_type=kind_by_suffix,
                size_bytes=size_bytes,
                status=CORRUPT_MEDIA,
                warnings=("no ffprobe; PyAV could not read file",),
            )
    try:
        info = _ffprobe_json(source)
    except (MediaError, MediaUnavailable) as exc:
        return MediaMetadata(
            source_file=source_file, media_type=kind_by_suffix, size_bytes=size_bytes, status=CORRUPT_MEDIA, warnings=(str(exc),)
        )
    streams = info.get("streams") or []
    if not isinstance(streams, list):
        streams = []
    fmt = info.get("format") or {}
    if not isinstance(fmt, dict):
        fmt = {}
    audio_stream_list = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"]
    video_stream_list = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"]
    has_audio = bool(audio_stream_list)
    has_video = bool(video_stream_list)
    # A video-only container is still video; an audio-only file is audio.
    media_type = VIDEO if has_video else (AUDIO if has_audio else kind_by_suffix)
    duration_raw = fmt.get("duration")
    duration: float | None
    try:
        duration = float(duration_raw) if duration_raw not in (None, "N/A") else None
    except (TypeError, ValueError):
        duration = None
    # Fall back to stream duration if format duration missing.
    if duration is None:
        for s in streams:
            if isinstance(s, dict) and s.get("duration") not in (None, "N/A"):
                try:
                    duration = float(s["duration"])
                    break
                except (TypeError, ValueError):
                    continue
    audio0 = audio_stream_list[0] if audio_stream_list else {}
    video0 = video_stream_list[0] if video_stream_list else {}

    def _int(val: Any) -> int | None:
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    sample_rate = _int(audio0.get("sample_rate"))
    channels = _int(audio0.get("channels"))
    width = _int(video0.get("width"))
    height = _int(video0.get("height"))
    bit_rate = _int(fmt.get("bit_rate"))
    container_name = fmt.get("format_name")
    return MediaMetadata(
        source_file=source_file,
        media_type=media_type,
        container=str(container_name) if container_name else None,
        duration_seconds=duration,
        size_bytes=size_bytes if size_bytes is not None else _int(fmt.get("size")),
        bit_rate=bit_rate,
        audio_streams=len(audio_stream_list),
        video_streams=len(video_stream_list),
        has_audio=has_audio,
        has_video=has_video,
        audio_codec=str(audio0.get("codec_name")) if audio0.get("codec_name") else None,
        video_codec=str(video0.get("codec_name")) if video0.get("codec_name") else None,
        sample_rate=sample_rate,
        channels=channels,
        width=width,
        height=height,
        fps=_parse_fps(video0),
        title=str(fmt.get("tags", {}).get("title")) if isinstance(fmt.get("tags"), dict) and fmt.get("tags", {}).get("title") else None,
        status=CORRUPT_MEDIA if not (has_audio or has_video) else "ok",
        warnings=() if (has_audio or has_video) else ("no audio or video stream",),
    )


def ffmpeg_version() -> str | None:
    return _ffmpeg_version()


def ffprobe_available() -> bool:
    return bool(ffprobe_path())


def frames_unavailable_reason() -> str | None:
    if frame_engine() == "none":
        return "ffmpeg/ffprobe not on PATH and PyAV not installed"
    return None


def require_ffmpeg() -> str:
    exe = ffmpeg_path()
    if not exe or not ffprobe_path():
        raise MediaUnavailable("ffmpeg and ffprobe on PATH", "install ffmpeg; no external processing is used")
    return exe


__all__ = [
    "FFMPEG_UNAVAILABLE",
    "ffmpeg_available",
    "ffmpeg_path",
    "ffmpeg_version",
    "ffprobe_available",
    "ffprobe_path",
    "frame_engine",
    "frame_engine_version",
    "frames_unavailable_reason",
    "probe_media",
    "require_ffmpeg",
]
