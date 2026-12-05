"""Offline, measured benchmarks for the multimodal code paths that already exist in ``src/``.

The script drives the production helpers (``PdfReaderTool``, ``ocr.ocr_image``,
``media.frames``) against fixtures that this same script generates deterministically.
No network, no downloads, no installs, and no changes to ``src/``.

Usage:
    uv run python scripts/bench_multimodal.py \
        --fixtures-dir tests/fixtures/multimodal_bench \
        --out docs/benchmarks/results/multimodal.json

The output JSON has the exact shape the dashboard consumes: ``suite``,
``generated_at``, ``git_sha``, ``env`` and a ``results`` list whose entries have
``capability``, ``metric``, ``value``, ``unit``, ``higher_is_better``, ``fixture``,
``status`` and ``reason``.  A skipped capability has ``value: null`` and a non-empty
``reason``; it is never reported as a measured number.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.util
import io
import json
import platform
import random
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from PIL import Image, ImageDraw, ImageFont

from deep_research.media import frames
from deep_research.tools.pdf_tool import PdfReaderTool
from deep_research.tools.tool import ToolRequest

FIXTURE_DIR = Path("tests/fixtures/multimodal_bench")
RESULT_PATH = Path("docs/benchmarks/results/multimodal.json")
PDF_COUNT = 10
PDF_PAGES = 2
IMAGE_COUNT = 10
SEED = 7
PIXELS = (16, 16)
COLOR_TOLERANCE = 40.0

_WORDS = (
    "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike "
    "november oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee zulu"
).split()
_COLORS: list[tuple[int, int, int]] = [
    (31, 119, 180),
    (255, 127, 14),
    (44, 160, 44),
    (214, 39, 40),
    (148, 103, 189),
    (140, 86, 75),
]
_VIDEO_SPECS: tuple[tuple[float, int], ...] = ((2.0, 2), (4.0, 4), (6.0, 6))
_AUDIO_SPECS: tuple[tuple[str, float], ...] = (("tone", 2.0), ("silence", 4.0), ("mixed", 6.0))

_TOP_KEYS = {"suite", "generated_at", "git_sha", "env", "results"}
_RESULT_KEYS = {
    "capability",
    "metric",
    "value",
    "unit",
    "higher_is_better",
    "fixture",
    "status",
    "reason",
}
_VALID_UNITS = {"ratio", "ms", "s", "count"}


# ---------------------------------------------------------------------------
# Metric functions (hand-computed cases are covered by tests/unit/test_bench_multimodal.py)
# ---------------------------------------------------------------------------


def normalize_ws(text: str) -> str:
    """Collapse whitespace so PDF line wrapping does not fake an error."""

    return " ".join(text.split())


def levenshtein(a: str, b: str) -> int:
    """Edit distance (insertions, deletions, substitutions) between two strings."""

    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + (char_a != char_b),
                )
            )
        previous = current
    return previous[-1]


def levenshtein_tokens(a: Sequence[str], b: Sequence[str]) -> int:
    """Edit distance between two token sequences (used for word error rate)."""

    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, token_a in enumerate(a, 1):
        current = [i]
        for j, token_b in enumerate(b, 1):
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + (token_a != token_b),
                )
            )
        previous = current
    return previous[-1]


def character_accuracy(extracted: str, expected: str) -> float:
    """Fraction of expected characters recovered, 0.0-1.0 (1.0 = exact)."""

    got, want = normalize_ws(extracted), normalize_ws(expected)
    if not want:
        return 1.0 if not got else 0.0
    return max(0.0, 1.0 - levenshtein(got, want) / len(want))


def cer(extracted: str, expected: str) -> float:
    """Character error rate: normalized character edit distance / expected length."""

    got, want = normalize_ws(extracted), normalize_ws(expected)
    if not want:
        return 0.0 if not got else 1.0
    return levenshtein(got, want) / len(want)


def wer(extracted: str, expected: str) -> float:
    """Word error rate: token edit distance / expected token count."""

    got, want = normalize_ws(extracted).split(), normalize_ws(expected).split()
    if not want:
        return 0.0 if not got else 1.0
    return levenshtein_tokens(got, want) / len(want)


def word_accuracy(extracted: str, expected: str) -> float:
    return max(0.0, 1.0 - wer(extracted, expected))


def exact_match(extracted: str, expected: str) -> bool:
    return normalize_ws(extracted) == normalize_ws(expected)


# ---------------------------------------------------------------------------
# Deterministic fixture generation
# ---------------------------------------------------------------------------


def _sentences(count: int, start: int, seed: int) -> list[str]:
    rng = random.Random(seed + start)
    sentences: list[str] = []
    for _ in range(count):
        words = [rng.choice(_WORDS) for _ in range(8)]
        sentences.append(words[0].capitalize() + " " + " ".join(words[1:]) + ".")
    return sentences


def _pdf_objects(pages: list[str]) -> bytes:
    """Minimal valid PDF: one Helvetica text line per page (same style as repo tests)."""

    objects: list[bytes] = []
    page_count = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(page_count))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode())
    font_id = 3 + 2 * page_count
    for index, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * index} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def _font() -> Any:
    for candidate in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, 40)
    return ImageFont.load_default(size=40)


def _make_image(text: str) -> bytes:
    image = Image.new("RGB", (900, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 45), text, fill="black", font=_font())
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", *args],
        check=True,
        capture_output=True,
        timeout=120,
    )


def _make_video(path: Path, duration: float, segment_count: int) -> None:
    """Solid-color segments, one per second; frame content is checkable without OCR."""

    draw_filters = []
    for index in range(segment_count):
        start = index
        end = index + 1
        color = _COLORS[index % len(_COLORS)]
        hex_color = f"0x{color[0]:02x}{color[1]:02x}{color[2]:02x}"
        draw_filters.append(
            f"drawbox=x=0:y=0:w=iw:h=ih:color={hex_color}:t=fill:"
            f"enable='between(t,{start},{end})'"
        )
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"color=c=black:s=320x240:r=10:d={duration}",
        "-vf",
        ",".join(draw_filters),
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "28",
        str(path),
    )


def _make_audio(path: Path, kind: str, duration: float) -> None:
    if kind == "tone":
        _ffmpeg(
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=16000:duration={duration}",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(path),
        )
    elif kind == "silence":
        _ffmpeg(
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=16000:cl=mono:d={duration}",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(path),
        )
    elif kind == "mixed":
        _ffmpeg(
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=16000:duration=2",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=16000:cl=mono:d={duration - 2}",
            "-filter_complex",
            "[0:a][1:a]concat=n=2:v=0:a=1[a]",
            "-map",
            "[a]",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(path),
        )
    else:  # pragma: no cover - guarded by the spec table
        raise ValueError(f"unknown audio fixture kind: {kind}")


def generate_fixtures(directory: Path, seed: int = SEED) -> dict[str, Any]:
    """Write all media plus ``ground_truth.json``; return the ground truth."""

    directory.mkdir(parents=True, exist_ok=True)
    pdf_texts = _sentences(PDF_COUNT * PDF_PAGES, 0, seed)
    image_texts = _sentences(IMAGE_COUNT, PDF_COUNT * PDF_PAGES, seed)

    pdfs: list[dict[str, Any]] = []
    for index in range(PDF_COUNT):
        pages = pdf_texts[index * PDF_PAGES : (index + 1) * PDF_PAGES]
        name = f"pdf_{index + 1:02d}.pdf"
        (directory / name).write_bytes(_pdf_objects(pages))
        pdfs.append({"file": name, "pages": pages})

    images: list[dict[str, Any]] = []
    for index, text in enumerate(image_texts, 1):
        name = f"image_{index:02d}.png"
        (directory / name).write_bytes(_make_image(text))
        images.append({"file": name, "text": text})

    have_ffmpeg = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
    videos: list[dict[str, Any]] = []
    if have_ffmpeg:
        for index, (duration, segment_count) in enumerate(_VIDEO_SPECS, 1):
            name = f"video_{duration:g}s.mp4"
            _make_video(directory / name, duration, segment_count)
            segments = [
                {
                    "start": float(index * duration / segment_count),
                    "end": float((index + 1) * duration / segment_count),
                    "color": list(_COLORS[index % len(_COLORS)]),
                }
                for index in range(segment_count)
            ]
            videos.append({"file": name, "duration": duration, "segments": segments})

    audio: list[dict[str, Any]] = []
    if have_ffmpeg:
        for index, (kind, duration) in enumerate(_AUDIO_SPECS, 1):
            name = f"audio_{kind}_{duration:g}s.wav"
            _make_audio(directory / name, kind, duration)
            audio.append({"file": name, "duration": duration, "kind": kind})

    ground_truth: dict[str, Any] = {
        "seed": seed,
        "pdf_count": PDF_COUNT,
        "pdf_pages": PDF_PAGES,
        "image_count": IMAGE_COUNT,
        "pdfs": pdfs,
        "images": images,
        "videos": videos,
        "audio": audio,
        "ffmpeg": have_ffmpeg,
    }
    (directory / "ground_truth.json").write_text(json.dumps(ground_truth, indent=2) + "\n")
    return ground_truth


def _fixtures_complete(directory: Path, ground_truth: dict[str, Any]) -> bool:
    entries: Iterable[Path] = []
    for group in ("pdfs", "images", "videos", "audio"):
        entries += [directory / item["file"] for item in ground_truth.get(group, [])]
    return all(path.is_file() and path.stat().st_size > 0 for path in entries)


def ensure_fixtures(directory: Path, seed: int = SEED) -> dict[str, Any]:
    ground_truth_path = directory / "ground_truth.json"
    if ground_truth_path.is_file():
        ground_truth = json.loads(ground_truth_path.read_text())
        if _fixtures_complete(directory, ground_truth):
            return ground_truth
    return generate_fixtures(directory, seed)


# ---------------------------------------------------------------------------
# Capability runners
# ---------------------------------------------------------------------------


def _result(
    capability: str,
    metric: str,
    value: float | None,
    unit: str,
    higher_is_better: bool,
    fixture: str,
    status: str,
    reason: str | None,
) -> dict[str, Any]:
    return {
        "capability": capability,
        "metric": metric,
        "value": None if value is None else round(float(value), 4),
        "unit": unit,
        "higher_is_better": higher_is_better,
        "fixture": fixture,
        "status": status,
        "reason": reason,
    }


def _ocr_availability() -> tuple[str | None, str | None]:
    try:
        from deep_research.tools import ocr
    except Exception as exc:  # pragma: no cover - import is part of src
        return None, f"ocr module unavailable: {type(exc).__name__}: {exc}"
    engine = ocr.engine_name()
    if engine:
        return engine, None
    missing: list[str] = []
    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        missing.append("rapidocr_onnxruntime not installed")
    if importlib.util.find_spec("pytesseract") is None:
        missing.append("pytesseract not installed")
    if shutil.which("tesseract") is None:
        missing.append("tesseract binary not on PATH")
    return None, "no OCR engine available: " + "; ".join(missing)


def _transcription_availability() -> tuple[bool, str]:
    from deep_research.media.transcribe import whisper_available

    if whisper_available():
        return True, ""
    cached = Path.home() / ".cache/huggingface/hub/models--Systran--faster-whisper-base"
    if cached.is_dir():
        return False, (
            "faster-whisper is not installed; only cached model weights are present, and loading "
            "them would require installing a package (out of scope for this offline bench)"
        )
    return False, "faster-whisper is not installed and no offline ASR model is cached"


def _run_pdf_benchmark(fixtures: dict[str, Any], results: list[dict[str, Any]]) -> None:
    tool = PdfReaderTool()
    loop = asyncio.new_event_loop()
    exact_flags: list[bool] = []
    accuracies: list[float] = []
    total_ms = 0.0
    total_pages = 0
    fixture = f"{PDF_COUNT} PDFs / {PDF_COUNT * PDF_PAGES} pages with known text"
    try:
        for pdf in fixtures["pdfs"]:
            raw = (FIXTURE_DIR / pdf["file"]).read_bytes()
            url = "data:application/pdf;base64," + base64.b64encode(raw).decode()
            start = time.perf_counter()
            result = loop.run_until_complete(
                tool.execute(
                    ToolRequest(
                        tool_name="pdf_reader",
                        parameters={"pdf_data": url, "source_title": pdf["file"]},
                    )
                )
            )
            total_ms += (time.perf_counter() - start) * 1000
            if not result.success:
                raise RuntimeError(f"PDF fixture failed: {pdf['file']}: {result.error}")
            pages = result.output.get("pages") or []
            if len(pages) != len(pdf["pages"]):
                raise RuntimeError(
                    f"PDF page count mismatch for {pdf['file']}: "
                    f"got {len(pages)}, expected {len(pdf['pages'])}"
                )
            for index, (page, want) in enumerate(zip(pages, pdf["pages"], strict=True), 1):
                if page.get("page") != index:
                    raise RuntimeError(f"unexpected page label in {pdf['file']}: {page.get('page')}")
                got = str(page.get("text") or "")
                exact_flags.append(exact_match(got, want))
                accuracies.append(character_accuracy(got, want))
                total_pages += 1
    finally:
        loop.close()

    if not exact_flags:
        raise RuntimeError("no PDF pages were measured")
    results.append(
        _result(
            "pdf",
            "page_exact_match",
            sum(exact_flags) / len(exact_flags),
            "ratio",
            True,
            fixture,
            "measured",
            None,
        )
    )
    results.append(
        _result(
            "pdf",
            "char_accuracy",
            sum(accuracies) / len(accuracies),
            "ratio",
            True,
            fixture,
            "measured",
            None,
        )
    )
    results.append(
        _result(
            "pdf",
            "ms_per_page",
            total_ms / total_pages,
            "ms",
            False,
            fixture,
            "measured",
            None,
        )
    )


def _run_ocr_benchmark(fixtures: dict[str, Any], results: list[dict[str, Any]]) -> None:
    from deep_research.tools.ocr import ocr_image

    engine, reason = _ocr_availability()
    fixture = f"{IMAGE_COUNT} synthetic PNGs with known text"
    if engine is None:
        assert reason is not None
        for metric, higher in (("cer", False), ("word_accuracy", True)):
            results.append(
                _result("ocr", metric, None, "ratio", higher, fixture, "skipped", reason)
            )
        return

    cers: list[float] = []
    accuracies: list[float] = []
    times_ms: list[float] = []
    for image in fixtures["images"]:
        raw = (FIXTURE_DIR / image["file"]).read_bytes()
        start = time.perf_counter()
        ocr_result = ocr_image(raw)
        times_ms.append((time.perf_counter() - start) * 1000)
        got = ocr_result.text if ocr_result is not None else ""
        want = str(image["text"])
        cers.append(cer(got, want))
        accuracies.append(word_accuracy(got, want))
    results.append(
        _result("ocr", "cer", sum(cers) / len(cers), "ratio", False, fixture, "measured", None)
    )
    results.append(
        _result(
            "ocr",
            "word_accuracy",
            sum(accuracies) / len(accuracies),
            "ratio",
            True,
            fixture,
            "measured",
            None,
        )
    )
    results.append(
        _result(
            "ocr",
            "ms_per_image",
            sum(times_ms) / len(times_ms),
            "ms",
            False,
            fixture,
            "measured",
            None,
        )
    )


def _color_at(segments: list[dict[str, Any]], timestamp: float) -> tuple[int, int, int]:
    for segment in segments:
        if float(segment["start"]) <= timestamp < float(segment["end"]):
            return tuple(int(c) for c in segment["color"])  # type: ignore[return-value]
    return tuple(int(c) for c in segments[-1]["color"])  # type: ignore[return-value]


def _frame_matches(data: bytes, color: tuple[int, int, int]) -> bool:
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert("RGB").resize(PIXELS)
            pixels = image.tobytes()
    except Exception:
        return False
    if not pixels:
        return False
    count = len(pixels) // 3
    means = [sum(pixels[index::3]) / count for index in range(3)]
    return all(abs(mean - channel) <= COLOR_TOLERANCE for mean, channel in zip(means, color))


def _run_video_benchmark(fixtures: dict[str, Any], results: list[dict[str, Any]]) -> None:
    if frames.frame_backend() is None:
        reason = (
            "video extraction unavailable: ffmpeg/ffprobe are not on PATH and PyAV is not installed"
        )
        for metric, unit, higher in (
            ("frame_match_ratio", "ratio", True),
            ("duration_accuracy", "ratio", True),
            ("ms_per_second", "ms", False),
        ):
            results.append(_result("video", metric, None, unit, higher, "synthetic videos", "skipped", reason))
        return

    matches = 0
    expected_frames = 0
    duration_accuracies: list[float] = []
    total_ms = 0.0
    total_seconds = 0.0
    fixture = f"{len(fixtures['videos'])} synthetic videos (2/4/6 s, color-segmented)"
    for video in fixtures["videos"]:
        path = FIXTURE_DIR / video["file"]
        start = time.perf_counter()
        meta = frames.probe(path)
        times = frames.sample_times(float(meta["duration"]), len(video["segments"]))
        extracted = frames.extract_frames(path, times)
        total_ms += (time.perf_counter() - start) * 1000
        total_seconds += float(video["duration"])
        expected_frames += len(video["segments"])
        for index in range(len(video["segments"])):
            if index >= len(extracted):
                continue
            timestamp = float(times[index])
            matches += int(_frame_matches(extracted[index][1], _color_at(video["segments"], timestamp)))
        accuracy = 1.0 - abs(float(meta["duration"]) - float(video["duration"])) / float(video["duration"])
        duration_accuracies.append(max(0.0, min(1.0, accuracy)))

    if not duration_accuracies or total_seconds <= 0:
        reason = "no video fixtures were produced (ffmpeg unavailable during fixture generation)"
        for metric, unit, higher in (
            ("frame_match_ratio", "ratio", True),
            ("duration_accuracy", "ratio", True),
            ("ms_per_second", "ms", False),
        ):
            results.append(_result("video", metric, None, unit, higher, fixture, "skipped", reason))
        return

    results.append(
        _result(
            "video",
            "frame_match_ratio",
            matches / expected_frames,
            "ratio",
            True,
            fixture,
            "measured",
            None,
        )
    )
    results.append(
        _result(
            "video",
            "duration_accuracy",
            sum(duration_accuracies) / len(duration_accuracies),
            "ratio",
            True,
            fixture,
            "measured",
            None,
        )
    )
    results.append(
        _result(
            "video",
            "ms_per_second",
            total_ms / total_seconds,
            "ms",
            False,
            fixture,
            "measured",
            None,
        )
    )


def _run_audio_benchmark(fixtures: dict[str, Any], results: list[dict[str, Any]]) -> None:
    fixture = f"{len(fixtures['audio'])} synthetic audio clips (2/4/6 s, tones/silence)"
    if not fixtures["audio"]:
        reason = "no audio fixtures were produced (ffmpeg unavailable during fixture generation)"
        for metric, unit, higher in (("duration_accuracy", "ratio", True),):
            results.append(_result("audio", metric, None, unit, higher, fixture, "skipped", reason))
        _transcription_skipped_rows(fixture, results)
        return

    if frames.ffmpeg_path() is None and not frames.av_available():
        reason = "audio duration unavailable: ffmpeg/ffprobe are not on PATH and PyAV is not installed"
        results.append(_result("audio", "duration_accuracy", None, "ratio", True, fixture, "skipped", reason))
        _transcription_skipped_rows(fixture, results)
        return

    accuracies: list[float] = []
    import tempfile

    with tempfile.TemporaryDirectory(prefix="multimodal_bench_audio_") as tmp:
        root = Path(tmp)
        for audio in fixtures["audio"]:
            source = FIXTURE_DIR / audio["file"]
            converted = frames.extract_audio(source, root / Path(audio["file"]).stem)
            meta = frames.probe(converted)
            expected = float(audio["duration"])
            accuracy = 1.0 - abs(float(meta["duration"]) - expected) / expected
            accuracies.append(max(0.0, min(1.0, accuracy)))

    results.append(
        _result(
            "audio",
            "duration_accuracy",
            sum(accuracies) / len(accuracies),
            "ratio",
            True,
            fixture,
            "measured",
            None,
        )
    )
    _transcription_skipped_rows(fixture, results)


def _transcription_skipped_rows(fixture: str, results: list[dict[str, Any]]) -> None:
    available, reason = _transcription_availability()
    if available:
        return
    results.append(
        _result(
            "audio",
            "segment_accuracy",
            None,
            "ratio",
            True,
            fixture,
            "skipped",
            reason,
        )
    )
    results.append(
        _result(
            "audio",
            "transcription_wer",
            None,
            "ratio",
            False,
            fixture,
            "skipped",
            reason,
        )
    )


# ---------------------------------------------------------------------------
# Payload assembly and validation
# ---------------------------------------------------------------------------


def _git_sha() -> str:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return completed.stdout.strip() or "unknown"


def build_payload(fixtures: dict[str, Any]) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    _run_pdf_benchmark(fixtures, results)
    _run_ocr_benchmark(fixtures, results)
    _run_video_benchmark(fixtures, results)
    _run_audio_benchmark(fixtures, results)
    return {
        "suite": "multimodal",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "env": {"os": platform.platform(), "python": platform.python_version()},
        "results": results,
    }


def _validate_row(row: Any, index: int) -> None:
    where = f"results[{index}]"
    if not isinstance(row, dict):
        raise ValueError(f"{where} must be an object")
    if set(row) != _RESULT_KEYS:
        raise ValueError(f"{where} keys must be exactly {sorted(_RESULT_KEYS)}")
    _validate_row_status(row, where)
    _validate_row_types(row, where)


def _validate_row_status(row: dict[str, Any], where: str) -> None:
    if row["status"] not in {"measured", "skipped"}:
        raise ValueError(f"{where}.status must be 'measured' or 'skipped'")
    if row["status"] == "measured":
        value = row["value"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{where}.value must be numeric when status is measured")
        if row["reason"] is not None:
            raise ValueError(f"{where}.reason must be null when status is measured")
    else:
        if row["value"] is not None:
            raise ValueError(f"{where}.value must be null when status is skipped")
        if not isinstance(row["reason"], str) or not row["reason"].strip():
            raise ValueError(f"{where}.reason is required when status is skipped")


def _validate_row_types(row: dict[str, Any], where: str) -> None:
    if row["unit"] not in _VALID_UNITS:
        raise ValueError(f"{where}.unit must be one of {sorted(_VALID_UNITS)}")
    if not isinstance(row["higher_is_better"], bool):
        raise ValueError(f"{where}.higher_is_better must be a boolean")
    if not isinstance(row["fixture"], str) or not row["fixture"]:
        raise ValueError(f"{where}.fixture must be a non-empty string")


def validate_payload(payload: dict[str, Any]) -> None:
    """Validate the exact JSON shape; raises ValueError with a specific message."""

    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    if set(payload) != _TOP_KEYS:
        raise ValueError(f"top-level keys must be exactly {sorted(_TOP_KEYS)}")
    if payload["suite"] != "multimodal":
        raise ValueError("suite must be 'multimodal'")
    if not isinstance(payload["generated_at"], str) or not payload["generated_at"]:
        raise ValueError("generated_at must be a non-empty ISO8601 string")
    if not isinstance(payload["git_sha"], str) or not payload["git_sha"]:
        raise ValueError("git_sha must be a non-empty string")
    env = payload["env"]
    if not isinstance(env, dict) or set(env) != {"os", "python"}:
        raise ValueError("env must contain exactly 'os' and 'python'")
    if not isinstance(env["os"], str) or not isinstance(env["python"], str):
        raise ValueError("env.os and env.python must be strings")
    results = payload["results"]
    if not isinstance(results, list) or not results:
        raise ValueError("results must be a non-empty list")
    for index, row in enumerate(results):
        _validate_row(row, index)
    return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    global FIXTURE_DIR

    parser = argparse.ArgumentParser(description="Measure offline multimodal capabilities on generated fixtures")
    parser.add_argument("--fixtures-dir", default=str(FIXTURE_DIR))
    parser.add_argument("--out", default=str(RESULT_PATH))
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)

    FIXTURE_DIR = Path(args.fixtures_dir)
    fixtures = ensure_fixtures(FIXTURE_DIR, args.seed)
    payload = build_payload(fixtures)
    validate_payload(payload)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n")
    measured = sum(1 for row in payload["results"] if row["status"] == "measured")
    skipped = len(payload["results"]) - measured
    print(
        f"wrote {out}: {len(payload['results'])} rows ({measured} measured, {skipped} skipped) "
        f"from {FIXTURE_DIR}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
