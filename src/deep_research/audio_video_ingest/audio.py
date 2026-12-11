"""Audio-track extraction. Local ffmpeg only; fail closed; never fake audio."""

from __future__ import annotations

import subprocess
from pathlib import Path

from deep_research.audio_video_ingest.media_probe import probe_media, require_ffmpeg
from deep_research.audio_video_ingest.models import MISSING_AUDIO_TRACK, MediaMetadata
from deep_research.media.errors import MediaError

DEFAULT_SAMPLE_RATE = 16000
DEFAULT_CHANNELS = 1


def extract_audio_track(
    source: str | Path,
    out_dir: str | Path,
    *,
    filename: str = "audio.wav",
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
    metadata: MediaMetadata | None = None,
) -> Path:
    """Extract a 16 kHz mono PCM WAV track. Raises on missing audio/corrupt input."""

    src = Path(source)
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / filename
    meta = metadata or probe_media(src)
    if meta.status not in ("ok", None) and meta.status == "corrupt_media":
        raise MediaError("Cannot extract audio from corrupt media.", "corrupt_media")
    if not meta.has_audio:
        raise MediaError("Media has no audio track.", MISSING_AUDIO_TRACK)
    exe = require_ffmpeg()
    cmd = [
        exe,
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-i",
        str(src),
        "-vn",
        "-ac",
        str(channels),
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        str(target),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=1800, check=False)
    except (subprocess.SubprocessError, OSError) as exc:
        raise MediaError("ffmpeg audio extraction failed.", "audio_extraction_failed") from exc
    if proc.returncode != 0 or not target.exists() or target.stat().st_size == 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()[:200]
        raise MediaError(f"ffmpeg audio extraction failed. {detail}".strip(), "audio_extraction_failed")
    return target


def audio_unavailable_reason(meta: MediaMetadata) -> str | None:
    if not meta.has_audio:
        return MISSING_AUDIO_TRACK
    return None
