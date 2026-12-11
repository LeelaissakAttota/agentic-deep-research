"""FV-09 evaluation. WER only with a reference transcript. No fabricated scores."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from deep_research.audio_video_ingest.models import TimelineChunk, TimelineEntry

WER_SKIPPED = "skipped"
WER_MEASURED = "measured"


def normalize_ws(text: str) -> str:
    return " ".join(text.split())


def levenshtein_tokens(a: list[str], b: list[str]) -> int:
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
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (token_a != token_b)))
        previous = current
    return previous[-1]


@dataclass(frozen=True)
class WerResult:
    status: str  # measured | skipped
    wer: float | None
    reference_words: int
    hypothesis_words: int
    reference_source: str  # synthetic_ground_truth | real_human_transcript | none
    synthetic_ground_truth: bool
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "wer": self.wer,
            "reference_words": self.reference_words,
            "hypothesis_words": self.hypothesis_words,
            "reference_source": self.reference_source,
            "synthetic_ground_truth": self.synthetic_ground_truth,
            "reason": self.reason,
        }


def word_error_rate(hypothesis: str, reference: str) -> float:
    got = normalize_ws(hypothesis).split()
    want = normalize_ws(reference).split()
    if not want:
        return 0.0 if not got else 1.0
    return levenshtein_tokens(got, want) / len(want)


def compute_wer(
    hypothesis: str, reference: str | None, *, reference_source: str = "real_human_transcript", synthetic_ground_truth: bool = False
) -> WerResult:
    """WER only if a reference transcript is provided; otherwise skipped. Never invent reference."""

    hyp_words = len(normalize_ws(hypothesis).split())
    if reference is None or not normalize_ws(reference).strip():
        return WerResult(
            status=WER_SKIPPED,
            wer=None,
            reference_words=0,
            hypothesis_words=hyp_words,
            reference_source="none",
            synthetic_ground_truth=synthetic_ground_truth,
            reason="no reference transcript; WER cannot be computed",
        )
    ref_words = len(normalize_ws(reference).split())
    return WerResult(
        status=WER_MEASURED,
        wer=round(word_error_rate(hypothesis, reference), 4),
        reference_words=ref_words,
        hypothesis_words=hyp_words,
        reference_source=reference_source,
        synthetic_ground_truth=synthetic_ground_truth,
        reason=None,
    )


def synthetic_ground_truth_wer(hypothesis: str, reference: str) -> WerResult:
    """Synthetic generated-speech fixture; reference is known by construction. Labelled synthetic."""

    return compute_wer(hypothesis, reference, reference_source="synthetic_ground_truth", synthetic_ground_truth=True)


def real_human_transcript_wer(hypothesis: str, reference: str) -> WerResult:
    return compute_wer(hypothesis, reference, reference_source="real_human_transcript", synthetic_ground_truth=False)


def timestamp_alignment_error(predicted: list[tuple[float, float]], reference: list[tuple[float, float]]) -> dict[str, Any]:
    """Mean absolute boundary error in seconds; skipped if no reference."""

    if not reference:
        return {"status": WER_SKIPPED, "value": None, "reason": "no reference timestamps"}
    n = min(len(predicted), len(reference))
    if n == 0:
        return {"status": WER_SKIPPED, "value": None, "reason": "no predicted timestamps"}
    errors: list[float] = []
    for (ps, pe), (rs, re) in zip(predicted[:n], reference[:n], strict=False):
        errors.append(abs(ps - rs) + abs(pe - re))
    return {"status": "measured", "value": round(sum(errors) / (2 * n), 4), "pairs": n, "reason": None}


def frame_coverage(sampled_times: list[float], duration: float | None, total_source_frames: int | None = None) -> dict[str, Any]:
    """Fraction of recording duration covered by sampled frames; not a semantic accuracy score."""

    if duration is None or duration <= 0:
        return {"status": WER_SKIPPED, "value": None, "reason": "unknown duration"}
    if not sampled_times:
        return {"status": WER_SKIPPED, "value": None, "reason": "no frames sampled"}
    inside = [t for t in sampled_times if 0 <= t <= duration]
    span = (max(inside) - min(inside)) if len(inside) >= 2 else 0.0
    coverage = min(1.0, span / duration) if duration > 0 else 0.0
    return {
        "status": "measured",
        "value": round(coverage, 4),
        "frames_sampled": len(sampled_times),
        "total_source_frames": total_source_frames,
        "reason": None,
    }


def traceability(chunks: tuple[TimelineChunk, ...] | list[TimelineChunk]) -> dict[str, Any]:
    """Fraction of chunks carrying recording_id + exact timestamps + source_file + engine."""

    if not chunks:
        return {"status": WER_SKIPPED, "value": None, "reason": "no chunks"}
    ok = 0
    for c in chunks:
        has_id = bool(c.recording_id)
        has_ts = c.start is not None and c.end is not None and c.end >= c.start
        has_src = bool(c.source_file)
        has_engine = bool(c.engine) or bool(c.provenance.get("engine"))
        has_citation = bool(c.citation)
        if has_id and has_ts and has_src and has_engine and has_citation:
            ok += 1
    return {"status": "measured", "value": round(ok / len(chunks), 4), "chunks": len(chunks), "ok": ok, "reason": None}


def timeline_traceability(entries: tuple[TimelineEntry, ...]) -> dict[str, Any]:
    if not entries:
        return {"status": WER_SKIPPED, "value": None, "reason": "no timeline entries"}
    ok = sum(1 for e in entries if e.recording_id and e.source_file and e.end >= e.start and (e.engine or e.provenance))
    return {"status": "measured", "value": round(ok / len(entries), 4), "entries": len(entries), "ok": ok, "reason": None}
