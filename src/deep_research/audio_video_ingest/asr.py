"""Pluggable speech-to-text adapter. Honest unavailable path; never fake text."""

from __future__ import annotations

import importlib.util
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Protocol

from deep_research.audio_video_ingest.models import (
    ASR_CORRUPT_MEDIA,
    ASR_ERROR,
    ASR_NO_SPEECH,
    ASR_OK,
    ASR_UNAVAILABLE,
    ASR_UNSUPPORTED_LANGUAGE,
    AsrResult,
    TranscriptSegment,
)

ENGINE_FASTER_WHISPER = "faster-whisper"
ENGINE_UNAVAILABLE = "unavailable"


class AsrAdapter(Protocol):
    """Speech-to-text adapter. ``transcribe`` returns ``asr_unavailable`` when no engine."""

    name: str
    version: str | None

    def available(self) -> bool: ...

    def transcribe(self, path: Path, *, language: str | None = None, source_file: str | None = None) -> AsrResult: ...


def _pkg_version(package: str) -> str | None:
    try:
        return version(package)
    except (PackageNotFoundError, Exception):
        return None


class UnavailableAsrAdapter:
    """Default when no speech engine is installed: never returns empty-as-success."""

    name = ENGINE_UNAVAILABLE
    version: str | None = None

    def available(self) -> bool:
        return False

    def transcribe(self, path: Path, *, language: str | None = None, source_file: str | None = None) -> AsrResult:
        return AsrResult(
            status=ASR_UNAVAILABLE,
            segments=(),
            language=None,
            language_confidence=None,
            language_source=None,
            unsupported_language=False,
            engine=self.name,
            engine_version=None,
            reason="no speech-to-text engine installed; not faking transcript text",
            source_file=source_file or str(path),
        )


def _faster_whisper_installed() -> bool:
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        return False


class FasterWhisperAsrAdapter:
    """Local faster-whisper. No network download; cached local model only."""

    name = ENGINE_FASTER_WHISPER

    def __init__(self, model_name: str = "base", device: str = "auto", compute_type: str = "int8", local_files_only: bool = True) -> None:
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.local_files_only = local_files_only
        self.version = _pkg_version("faster-whisper")

    def available(self) -> bool:
        return _faster_whisper_installed()

    def transcribe(self, path: Path, *, language: str | None = None, source_file: str | None = None) -> AsrResult:
        src_file = source_file or str(path)
        if not self.available():
            return AsrResult(
                status=ASR_UNAVAILABLE,
                engine=self.name,
                engine_version=self.version,
                reason="faster-whisper is not installed",
                source_file=src_file,
            )
        try:
            from faster_whisper import WhisperModel

            model = WhisperModel(
                self.model_name, device=self.device, compute_type=self.compute_type, local_files_only=self.local_files_only
            )
            segments, info = model.transcribe(str(path), language=language or None, vad_filter=True)
            lang = getattr(info, "language", None)
            lang_prob = getattr(info, "language_probability", None)
            out: list[TranscriptSegment] = []
            for i, seg in enumerate(segments):
                text = str(getattr(seg, "text", "") or "").strip()
                if not text:
                    continue
                out.append(
                    TranscriptSegment(
                        start=float(getattr(seg, "start", 0.0)),
                        end=float(getattr(seg, "end", 0.0)),
                        text=text,
                        language=lang,
                        confidence=None,
                        segment_id=i,
                    )
                )
            status = ASR_OK if out else ASR_NO_SPEECH
            return AsrResult(
                status=status,
                segments=tuple(out),
                language=lang,
                language_confidence=float(lang_prob) if lang_prob is not None else None,
                language_source="engine" if lang else None,
                engine=self.name,
                engine_version=self.version,
                source_file=src_file,
            )
        except Exception as exc:  # missing model weights / decode errors: honest unavailable, never fake
            name = type(exc).__name__
            reason = f"{name}: {str(exc)[:160]}"
            unsupported = language is not None and "language" in reason.lower()
            return AsrResult(
                status=ASR_UNSUPPORTED_LANGUAGE if unsupported else ASR_UNAVAILABLE,
                segments=(),
                language=None,
                unsupported_language=unsupported,
                engine=self.name,
                engine_version=self.version,
                reason=reason,
                source_file=src_file,
            )


class ScriptedAsrAdapter:
    """Test/pluggable adapter: returns pre-set result. Not a production engine."""

    def __init__(self, result: AsrResult, name: str = "scripted", version: str | None = None) -> None:
        self.result = result
        self.name = name
        self.version = version

    def available(self) -> bool:
        return True

    def transcribe(self, path: Path, *, language: str | None = None, source_file: str | None = None) -> AsrResult:
        return self.result


def resolve_asr_adapter(preferred: str | None = None, **kwargs: Any) -> AsrAdapter:
    """Return available local adapter or explicit ``UnavailableAsrAdapter``. Never remote/paid."""

    if preferred and preferred.strip().lower() in ("off", "none", "0", "false", "null"):
        return UnavailableAsrAdapter()
    choice = (preferred or "auto").strip().lower()
    if choice in ("auto", "faster-whisper", "faster_whisper", "local", ENGINE_FASTER_WHISPER):
        adapter = FasterWhisperAsrAdapter(**kwargs)
        return adapter if adapter.available() else UnavailableAsrAdapter()
    # Unknown preferred engine: do not silently pretend; return unavailable.
    return UnavailableAsrAdapter()


__all__ = [
    "ASR_CORRUPT_MEDIA",
    "ASR_ERROR",
    "ASR_NO_SPEECH",
    "ASR_OK",
    "ASR_UNAVAILABLE",
    "ASR_UNSUPPORTED_LANGUAGE",
    "AsrAdapter",
    "FasterWhisperAsrAdapter",
    "ScriptedAsrAdapter",
    "UnavailableAsrAdapter",
    "resolve_asr_adapter",
]
