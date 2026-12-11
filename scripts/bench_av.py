"""Offline FV-09 audio/video evaluation with synthetic fixtures.

Generates small deterministic WAV fixtures in-process (``wave`` + ``struct``)
and MP3/M4A/MP4 fixtures with a local ``ffmpeg`` binary. Runs the FV-09
ingestion modules, then writes dashboard-readable metrics to
``docs/benchmarks/results/audio_video.json``.

No network, no installs, no paid/live calls, no speech/vision model weights.
Every fixture is synthetic and labelled as such in ``ground_truth.json``.
WER is only emitted when a reference transcript exists; none of these fixtures
has a human transcript, so word-error metrics are skipped with a reason.

    uv run python scripts/bench_av.py
    uv run python scripts/bench_av.py --no-generate
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import shutil
import struct
import subprocess
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from deep_research.audio_video_ingest.asr import ScriptedAsrAdapter, UnavailableAsrAdapter
from deep_research.audio_video_ingest.diarization import (
    ScriptedDiarizationAdapter,
    SpeakerTurn,
)
from deep_research.audio_video_ingest.evaluation import (
    compute_wer,
    frame_coverage,
    traceability,
)
from deep_research.audio_video_ingest.formats import suffix_kind
from deep_research.audio_video_ingest.ingest import ingest_av
from deep_research.audio_video_ingest.media_probe import ffmpeg_available, probe_media
from deep_research.audio_video_ingest.models import (
    ASR_OK,
    ASR_UNAVAILABLE,
    CORRUPT_MEDIA,
    MISSING_AUDIO_TRACK,
    UNSUPPORTED_MEDIA,
    AsrResult,
    TranscriptSegment,
)
from deep_research.audio_video_ingest.sampling import FrameSamplingPolicy, sample_timestamps

FIXTURE_DIR = Path("tests/fixtures/av_ingest")
RESULT_PATH = Path("docs/benchmarks/results/audio_video.json")
SEED = 11
RATE = 16000
_TOP_KEYS = {"suite", "generated_at", "git_sha", "env", "results"}
_RESULT_KEYS = {"capability", "metric", "value", "unit", "higher_is_better", "fixture", "status", "reason"}
_VALID_UNITS = {"ratio", "count", "ms", "seconds"}

# Expected durations (seconds) — measured by ffprobe, checked with tolerance.
DURATIONS: dict[str, float] = {
    "speech.wav": 3.0,
    "speech.mp3": 3.0,
    "speech.m4a": 3.0,
    "short.wav": 0.8,
    "long.wav": 24.0,
    "noise.wav": 2.0,
    "silence.wav": 2.0,
    "multi_speaker.wav": 4.0,
    "video_with_audio.mp4": 3.0,
    "silent_video.mp4": 3.0,
}
SCRIPTED_TURNS = (
    SpeakerTurn(start=0.0, end=2.0, speaker="spk_1"),
    SpeakerTurn(start=2.0, end=4.0, speaker="spk_2"),
)


def _tone(
    seconds: float, frequency: float = 220.0, *, noise: bool = False, silence: bool = False, alternate: bool = False, rate: int = RATE
) -> bytes:
    """Deterministic PCM s16le mono audio. Synthetic by construction."""

    frames = int(seconds * rate)
    out = bytearray()
    for index in range(frames):
        t = index / rate
        if silence:
            sample = 0
        elif noise:
            # Deterministic pseudo-noise from a fixed LCG (no random module state).
            sample = int(((index * 1103515245 + SEED * 12345) & 0xFFFF) / 0xFFFF * 12000) - 6000
        else:
            freq = frequency * (1.5 if alternate and t >= seconds / 2 else 1.0)
            envelope = 0.5 + 0.5 * math.sin(2 * math.pi * 0.7 * t)
            sample = int(9000 * envelope * math.sin(2 * math.pi * freq * t))
        out.extend(struct.pack("<h", max(-32768, min(32767, sample))))
    return bytes(out)


def _write_wav(
    path: Path,
    seconds: float,
    *,
    frequency: float = 220.0,
    noise: bool = False,
    silence: bool = False,
    alternate: bool = False,
    rate: int = RATE,
) -> None:
    data = _tone(seconds, frequency, noise=noise, silence=silence, alternate=alternate, rate=rate)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data)


def _ffmpeg(args: list[str]) -> bool:
    exe = shutil.which("ffmpeg")
    if not exe:
        return False
    proc = subprocess.run([exe, "-nostdin", "-v", "error", "-y", *args], capture_output=True, timeout=300, check=False)
    return proc.returncode == 0


def generate_fixtures(fixture_dir: Path = FIXTURE_DIR) -> dict[str, Any]:
    """Create deterministic synthetic media plus a labelled ground-truth manifest."""

    fixture_dir.mkdir(parents=True, exist_ok=True)
    for old in fixture_dir.iterdir():
        if old.is_file():
            old.unlink()

    _write_wav(fixture_dir / "speech.wav", 3.0)
    _write_wav(fixture_dir / "short.wav", 0.8)
    # Long fixture stays below 1 MB: 8 kHz mono, 24 s = 384 KB.
    _write_wav(fixture_dir / "long.wav", 24.0, rate=8000)
    _write_wav(fixture_dir / "noise.wav", 2.0, noise=True)
    _write_wav(fixture_dir / "silence.wav", 2.0, silence=True)
    _write_wav(fixture_dir / "multi_speaker.wav", 4.0, alternate=True)

    ffmpeg_ok = ffmpeg_available()
    if ffmpeg_ok:
        speech = fixture_dir / "speech.wav"
        _ffmpeg(["-i", str(speech), "-c:a", "libmp3lame", "-b:a", "32k", str(fixture_dir / "speech.mp3")])
        _ffmpeg(["-i", str(speech), "-c:a", "aac", "-b:a", "32k", str(fixture_dir / "speech.m4a")])
        _ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x240:rate=12",
                "-i",
                str(speech),
                "-t",
                "3",
                "-c:v",
                "mpeg4",
                "-q:v",
                "8",
                "-c:a",
                "aac",
                "-b:a",
                "32k",
                "-shortest",
                str(fixture_dir / "video_with_audio.mp4"),
            ]
        )
        _ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x240:rate=12",
                "-t",
                "3",
                "-c:v",
                "mpeg4",
                "-q:v",
                "8",
                "-an",
                str(fixture_dir / "silent_video.mp4"),
            ]
        )

    (fixture_dir / "missing_audio_track.mp4").write_bytes(
        (fixture_dir / "silent_video.mp4").read_bytes()
        if (fixture_dir / "silent_video.mp4").exists()
        else b"\x00\x00\x00\x18ftypmp42placeholder-synthetic"
    )
    (fixture_dir / "corrupt.wav").write_bytes(b"RIFF\xff\xff\xff\xffWAVEnot-a-valid-wav-stream")
    (fixture_dir / "corrupt.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42corrupt-synthetic-payload")
    (fixture_dir / "unsupported.flac.txt").write_bytes(b"synthetic text file; not media")

    truth: dict[str, Any] = {
        "seed": SEED,
        "source": "synthetic fixtures generated by scripts/bench_av.py",
        "synthetic": True,
        "human_verified_transcript": "pending owner-provided data",
        "fixtures": {},
    }
    for name in sorted(DURATIONS):
        truth["fixtures"][name] = {
            "synthetic": True,
            "duration_seconds": DURATIONS[name],
            "kind": "video" if name.endswith(".mp4") else "audio",
        }
    truth["fixtures"]["speech.wav"]["scripted_reference"] = "alpha bravo charlie delta"
    truth["fixtures"]["multi_speaker.wav"]["scripted_speakers"] = ["spk_1", "spk_2"]
    truth["fixtures"]["silent_video.mp4"]["has_audio"] = False
    truth["fixtures"]["missing_audio_track.mp4"] = {
        "synthetic": True,
        "duration_seconds": 3.0,
        "kind": "video",
        "has_audio": False,
    }
    truth["fixtures"]["corrupt.wav"] = {
        "synthetic": True,
        "duration_seconds": None,
        "kind": "audio",
        "expected_status": CORRUPT_MEDIA,
    }
    truth["fixtures"]["corrupt.mp4"] = {
        "synthetic": True,
        "duration_seconds": None,
        "kind": "video",
        "expected_status": CORRUPT_MEDIA,
    }
    truth["fixtures"]["unsupported.flac.txt"] = {
        "synthetic": True,
        "duration_seconds": None,
        "kind": "unknown",
        "expected_status": UNSUPPORTED_MEDIA,
    }
    (fixture_dir / "ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
    return truth


def _scripted_asr_result() -> AsrResult:
    """A known-by-construction transcript; never passed off as real speech recognition."""

    segments = (
        TranscriptSegment(start=0.0, end=1.2, text="alpha bravo", segment_id=0),
        TranscriptSegment(start=1.2, end=2.8, text="charlie delta", segment_id=1),
    )
    return AsrResult(
        status=ASR_OK,
        segments=segments,
        language="en",
        language_source="synthetic",
        engine="scripted",
        engine_version="1.0",
        source_file="synthetic",
    )


def _result(
    capability: str,
    metric: str,
    value: float | int | None,
    unit: str,
    higher: bool,
    fixture: str,
    status: str = "measured",
    reason: str | None = None,
) -> dict[str, Any]:
    return {
        "capability": capability,
        "metric": metric,
        "value": value,
        "unit": unit,
        "higher_is_better": higher,
        "fixture": fixture,
        "status": status,
        "reason": reason,
    }


def _duration_error(path: Path, expected: float) -> float | None:
    meta = probe_media(path)
    if meta.status != "ok" or meta.duration_seconds is None:
        return None
    return round(abs(meta.duration_seconds - expected), 3)


def build_results(fixture_dir: Path = FIXTURE_DIR) -> list[dict[str, Any]]:
    """Run the ingestion pipeline on every fixture; report measured and skipped metrics."""

    out: list[dict[str, Any]] = []
    truth = json.loads((fixture_dir / "ground_truth.json").read_text(encoding="utf-8"))
    policy = FrameSamplingPolicy(mode="uniform", max_frames=8)
    no_engine = UnavailableAsrAdapter()

    for name, expected in truth["fixtures"].items():
        path = fixture_dir / name
        if not path.exists():
            out.append(_result("probe", "available", None, "ratio", True, name, "skipped", "fixture not generated (ffmpeg unavailable)"))
            continue
        meta = probe_media(path)
        expected_status = expected.get("expected_status")
        if expected_status:
            ok = 1.0 if meta.status == expected_status else 0.0
            out.append(_result("probe", "status_correct", ok, "ratio", True, name))
            continue
        err = _duration_error(path, float(expected["duration_seconds"]))
        if err is not None:
            out.append(_result("probe", "duration_abs_error_seconds", err, "seconds", False, name))
        suffix_ok = 1.0 if suffix_kind(path) in ("audio", "video") else 0.0
        out.append(_result("formats", "suffix_classification", suffix_ok, "ratio", True, name))

    # Fail-closed audio extraction on video with no audio stream.
    silent = fixture_dir / "silent_video.mp4"
    if silent.exists():
        result = ingest_av(silent, asr_adapter=no_engine, extract_frames=False)
        detected = 1.0 if MISSING_AUDIO_TRACK in result.warnings else 0.0
        out.append(_result("audio", "missing_audio_track_detected", detected, "ratio", True, silent.name))
        out.append(
            _result(
                "audio",
                "asr_status_honest",
                1.0 if result.asr.status == ASR_UNAVAILABLE and not result.asr.has_text else 0.0,
                "ratio",
                True,
                silent.name,
            )
        )

    # No speech engine: every transcript stays empty and status is asr_unavailable.
    speech = fixture_dir / "speech.wav"
    if speech.exists():
        result = ingest_av(speech, asr_adapter=no_engine, extract_frames=False)
        honest = 1.0 if result.asr.status == ASR_UNAVAILABLE and not result.chunks else 0.0
        out.append(_result("asr", "unavailable_never_fakes_text", honest, "ratio", True, speech.name))
        out.append(
            _result(
                "asr",
                "wer",
                None,
                "ratio",
                False,
                speech.name,
                "skipped",
                "no human reference transcript; synthetic fixture is not real speech",
            )
        )
        out.append(
            _result(
                "asr",
                "language_id",
                None,
                "ratio",
                True,
                speech.name,
                "skipped",
                "no speech engine installed; no language can be identified",
            )
        )

    # Multi-speaker via an injected scripted diarization adapter (engine is not installed).
    multi = fixture_dir / "multi_speaker.wav"
    if multi.exists():
        result = ingest_av(
            multi, asr_adapter=no_engine, diarization_adapter=ScriptedDiarizationAdapter(SCRIPTED_TURNS), extract_frames=False
        )
        expected_speakers = {"spk_1", "spk_2"}
        found = {entry.speaker for entry in result.timeline if entry.speaker}
        out.append(
            _result("diarization", "speaker_turns_applied", 1.0 if expected_speakers.issubset(found) else 0.0, "ratio", True, multi.name)
        )
        out.append(
            _result(
                "diarization",
                "installed_engine_accuracy",
                None,
                "ratio",
                True,
                multi.name,
                "skipped",
                "no diarization engine installed; scripted adapter only proves wiring",
            )
        )

    # Frame sampling: bounded count, exact timestamps, timeline traceability.
    video = fixture_dir / "video_with_audio.mp4"
    if video.exists():
        meta = probe_media(video)
        times = sample_timestamps(meta.duration_seconds, policy)
        out.append(_result("frames", "sampled_count", len(times), "count", False, video.name))
        out.append(_result("frames", "not_every_frame", 1.0 if len(times) <= policy.max_frames else 0.0, "ratio", True, video.name))
        cover = frame_coverage(times, meta.duration_seconds)
        out.append(_result("frames", "coverage", cover["value"], "ratio", True, video.name))
        out.append(
            _result(
                "frames", "alignment_error_seconds", None, "seconds", False, video.name, "skipped", "no human-annotated frame timestamps"
            )
        )
        # Scripted transcript exercises the timeline/chunk path without a speech engine.
        scripted = ScriptedAsrAdapter(_scripted_asr_result())
        result = ingest_av(video, asr_adapter=scripted, frame_policy=policy)
        if result.chunks:
            out.append(_result("timeline", "chunk_traceability", traceability(result.chunks)["value"], "ratio", True, video.name))
            exact = all(
                chunk.start is not None and chunk.end is not None and chunk.end >= chunk.start and chunk.citation for chunk in result.chunks
            )
            out.append(_result("timeline", "exact_timestamps_kept", 1.0 if exact else 0.0, "ratio", True, video.name))
        out.append(
            _result(
                "visual",
                "description_accuracy",
                None,
                "ratio",
                True,
                video.name,
                "skipped",
                "NullImageUnderstandingAdapter by default; no semantic claim",
            )
        )

    # WER only with a reference transcript — demonstrate skipped and measured paths.
    out.append(
        _result(
            "wer",
            "no_reference",
            compute_wer("alpha bravo", None).wer,
            "ratio",
            False,
            "none",
            "skipped",
            "no reference transcript; WER cannot be computed",
        )
    )
    measured = compute_wer(
        "alpha bravo charlie", "alpha bravo delta", reference_source="synthetic_ground_truth", synthetic_ground_truth=True
    )
    out.append(_result("wer", "synthetic_reference_check", measured.wer, "ratio", False, "synthetic.wav"))

    out.append(
        _result(
            "human",
            "real_speech_wer",
            None,
            "ratio",
            False,
            "owner-provided recordings",
            "skipped",
            "pending owner-provided human transcripts; synthetic fixtures are not real speech",
        )
    )
    out.append(
        _result(
            "human",
            "visual_description_accuracy",
            None,
            "ratio",
            True,
            "owner-provided video",
            "skipped",
            "pending owner-provided annotated video and a visual adapter",
        )
    )
    return out


def validate_payload(payload: dict[str, Any]) -> None:
    if set(payload) != _TOP_KEYS:
        raise ValueError("invalid top-level keys")
    if not isinstance(payload["results"], list):
        raise ValueError("results must be a list")
    for entry in payload["results"]:
        if set(entry) != _RESULT_KEYS or entry["unit"] not in _VALID_UNITS:
            raise ValueError("invalid result entry")
        if entry["status"] == "skipped":
            if entry["value"] is not None or not str(entry["reason"] or "").strip():
                raise ValueError("skipped entries need null value and a reason")
        elif entry["status"] == "measured" and not isinstance(entry["value"], (int, float)):
            raise ValueError("measured entries need numeric values")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-dir", type=Path, default=FIXTURE_DIR)
    parser.add_argument("--out", type=Path, default=RESULT_PATH)
    parser.add_argument("--no-generate", action="store_true", help="reuse existing fixture files")
    args = parser.parse_args(argv)
    if not args.no_generate:
        generate_fixtures(args.fixtures_dir)
    results = build_results(args.fixtures_dir)
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        sha = "unknown"
    payload = {
        "suite": "audio_video",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": sha,
        "env": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "ffmpeg": "available" if ffmpeg_available() else "unavailable",
        },
        "results": results,
    }
    validate_payload(payload)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    measured = sum(1 for entry in results if entry["status"] == "measured")
    skipped = sum(1 for entry in results if entry["status"] == "skipped")
    print(f"{measured} measured, {skipped} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
