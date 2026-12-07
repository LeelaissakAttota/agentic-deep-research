"""Supported audio/video format classification. Conservative: extension + probe."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from deep_research.audio_video_ingest.models import (
    AUDIO,
    SUPPORTED_AUDIO_EXTENSIONS,
    SUPPORTED_VIDEO_EXTENSIONS,
    UNKNOWN,
    UNSUPPORTED_MEDIA,
    VIDEO,
)

# M4A/AAC containers are audio; some `.m4a` may still report a video stream.
AUDIO_EXTENSIONS = SUPPORTED_AUDIO_EXTENSIONS
VIDEO_EXTENSIONS = SUPPORTED_VIDEO_EXTENSIONS


def suffix_kind(path: str | Path) -> str:
    """Classify by extension only; does not prove decodability."""

    ext = Path(path).suffix.lower()
    if ext in AUDIO_EXTENSIONS:
        return AUDIO
    if ext in VIDEO_EXTENSIONS:
        return VIDEO
    return UNKNOWN


def is_supported_media(path: str | Path) -> bool:
    return suffix_kind(path) != UNKNOWN


def supported_formats() -> dict[str, Any]:
    return {
        "audio": sorted(AUDIO_EXTENSIONS),
        "video": sorted(VIDEO_EXTENSIONS),
        "required_audio": ["WAV", "MP3", "M4A"],
        "status_if_unsupported": UNSUPPORTED_MEDIA,
    }
