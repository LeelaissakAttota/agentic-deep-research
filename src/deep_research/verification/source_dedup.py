"""P6-05: deterministic source deduplication with contradiction preservation.

Groups citations by a stable URL/content fingerprint, retains a representative,
and reports overlap without silently merging sources that disagree. Pure,
offline, stdlib only.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

SCHEMA_VERSION = "1.1"
TASK_ID = "P6-05"
MAX_SOURCES = 80
NEAR_THRESHOLD_ENV = "ADR_DEDUP_NEAR_THRESHOLD"
# Safe default: a high Jaccard bar plus the short-text guard below. It is used
# whenever the environment key is absent, non-numeric, non-finite or outside (0, 1].
DEFAULT_NEAR_THRESHOLD = 0.85
MIN_NEAR_TOKENS = 20
NEAR_SHINGLE_SIZE = 2
NEAR_SIGNAL = "near:shingle-jaccard"
_URL_NOISE = re.compile(r"^(?:https?://)?(?:www\.)?", re.I)
_WORD = re.compile(r"[a-z0-9]+")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _url_key(url: str) -> str:
    cleaned = _URL_NOISE.sub("", url.strip().lower())
    cleaned = cleaned.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    return cleaned


def _content_key(text: str) -> str:
    normalized = " ".join(text.lower().split()).strip(".,;:!?\"'")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _near_threshold() -> float:
    """Read ``ADR_DEDUP_NEAR_THRESHOLD``; invalid values fall back to the safe default."""
    raw = os.environ.get(NEAR_THRESHOLD_ENV, "").strip()
    if not raw:
        return DEFAULT_NEAR_THRESHOLD
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_NEAR_THRESHOLD
    if not math.isfinite(value) or not 0.0 < value <= 1.0:
        return DEFAULT_NEAR_THRESHOLD
    return value


def _near_shingles(row: Mapping[str, Any]) -> frozenset[tuple[str, ...]]:
    """Token bigrams of the normalized excerpt/title; short texts are guarded out."""
    text = _text(row.get("excerpt") or row.get("title"))
    tokens = _WORD.findall(text.lower())
    if len(tokens) < MIN_NEAR_TOKENS:
        return frozenset()
    return frozenset(tuple(tokens[i : i + NEAR_SHINGLE_SIZE]) for i in range(len(tokens) - NEAR_SHINGLE_SIZE + 1))


def _fingerprint(row: Mapping[str, Any]) -> tuple[str, str]:
    """Primary (legacy) fingerprint, retained for callers and stable display."""
    url = _text(row.get("url"))
    if url:
        return "url:" + _url_key(url), "url"
    excerpt = _text(row.get("excerpt") or row.get("title"))
    if excerpt:
        return "content:" + _content_key(excerpt), "content"
    return "missing:" + _text(row.get("source_id") or row.get("number") or "unknown"), "missing"


def _signals(row: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """All *exact* match signals for a source (ADR-FV-10).

    Canonical URL and normalized content hash are both evaluated, so a
    cross-domain copy of the same text is grouped even though its URL differs.
    No fuzzy/near-duplicate threshold is used: only byte-stable evidence is
    joined, which keeps reworded revisions, corrections and retractions apart.
    """
    out: list[tuple[str, str]] = []
    url = _text(row.get("url"))
    if url:
        out.append(("url", "url:" + _url_key(url)))
    excerpt = _text(row.get("excerpt") or row.get("title"))
    if excerpt:
        out.append(("content", "content:" + _content_key(excerpt)))
    if not out:
        out.append(("missing", "missing:" + _text(row.get("source_id") or row.get("number") or "unknown")))
    return tuple(out)


def _near_unions(
    citations: Sequence[Mapping[str, Any]],
    contradicting: set[str],
    union: Callable[[int, int], bool],
) -> set[tuple[int, int]]:
    """Join long, highly overlapping texts; never join contradicted sources."""
    threshold = _near_threshold()
    shingles = {index: _near_shingles(row) for index, row in enumerate(citations)}
    eligible = [index for index in sorted(shingles) if shingles[index]]
    merged: set[tuple[int, int]] = set()
    for position, left in enumerate(eligible):
        for right in eligible[position + 1 :]:
            overlap = len(shingles[left] & shingles[right])
            union_size = len(shingles[left] | shingles[right])
            if overlap / union_size < threshold:
                continue
            left_id = citations[left].get("source_id")
            right_id = citations[right].get("source_id")
            if (left_id is not None and str(left_id) in contradicting) or (right_id is not None and str(right_id) in contradicting):
                continue
            if union(left, right):
                merged.add((left, right))
    return merged


def _components(
    citations: Sequence[Mapping[str, Any]],
    contradicting: set[str] | None = None,
) -> tuple[list[list[int]], set[tuple[int, int]]]:
    """Components of sources sharing an exact signal or a guarded near match.

    Exact URL/content signals are joined first. The near layer then joins long
    texts above a validated Jaccard threshold, skipping any source linked to
    opposing/contradicted evidence. Both passes use deterministic index order.
    """
    parent = list(range(len(citations)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> bool:
        ra, rb = find(a), find(b)
        if ra == rb:
            return False
        parent[max(ra, rb)] = min(ra, rb)
        return True

    by_key: dict[str, list[int]] = {}
    for index, row in enumerate(citations):
        for _basis, key in _signals(row):
            by_key.setdefault(key, []).append(index)
    for members in by_key.values():
        for index in members[1:]:
            union(members[0], index)

    near_pairs = _near_unions(citations, contradicting or set(), union)

    roots: dict[int, list[int]] = {}
    for index in range(len(citations)):
        roots.setdefault(find(index), []).append(index)
    return [roots[root] for root in sorted(roots)], near_pairs


def _contradicting_sources(report: Mapping[str, Any]) -> set[str]:
    """Source IDs linked to opposing evidence or contradicted verdicts."""
    out: set[str] = set()
    mapping = report.get("claim_evidence_map")
    for row in _rows(mapping.get("claims") if isinstance(mapping, Mapping) else None):
        for edge in _rows(row.get("evidence")):
            if edge.get("relation") == "opposing" or _text(edge.get("verdict")) == "contradicted":
                if edge.get("source_id"):
                    out.add(str(edge["source_id"]))
    return out


def build_source_dedup(report: Mapping[str, Any]) -> dict[str, Any]:
    """Return an additive ``source_dedup`` object for the report."""
    report = report if isinstance(report, Mapping) else {}
    citations = [row for row in _rows(report.get("citations"))][:MAX_SOURCES]
    contradicting = _contradicting_sources(report)
    summaries: list[dict[str, Any]] = []
    duplicates = 0
    contradictory_groups = 0
    components, near_pairs = _components(citations, contradicting)
    for component in components:
        members = sorted(
            (citations[i] for i in component),
            key=lambda m: (int(m.get("number") or 0), str(m.get("url") or "")),
        )
        component_indices = set(component)
        near_used = any(left in component_indices and right in component_indices for left, right in near_pairs)
        signal_values = {key for member in members for _basis, key in _signals(member)}
        if near_used:
            signal_values.add(NEAR_SIGNAL)
        signals = sorted(signal_values)
        primary_key, _legacy_basis = _fingerprint(members[0])
        has_url = any(signal.startswith("url:") for signal in signals)
        has_content = any(signal.startswith("content:") for signal in signals)
        basis = (
            "near"
            if near_used
            else "url+content"
            if has_url and has_content
            else "url"
            if has_url
            else "content"
            if has_content
            else "missing"
        )
        representative = members[0]
        ids = [str(m.get("source_id")) for m in members if m.get("source_id")]
        conflict = bool(contradicting & set(ids))
        if conflict:
            contradictory_groups += 1
        if len(members) > 1:
            duplicates += len(members) - 1
        summaries.append(
            {
                "fingerprint": primary_key,
                "basis": basis,
                "match_signals": signals,
                "representative_number": representative.get("number"),
                "member_numbers": [m.get("number") for m in members],
                "source_ids": ids,
                "overlap_reported": len(members) > 1,
                "contradictory": conflict,
                "merged": len(members) > 1 and not conflict,
            }
        )
    summaries.sort(key=lambda group: int(group["representative_number"] or 0))
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "summary": {
            "citations_reviewed": len(citations),
            "unique_fingerprints": len(summaries),
            "duplicate_citations": duplicates,
            "contradictory_groups": contradictory_groups,
        },
        "groups": summaries,
    }


def source_dedup_markdown(result: Mapping[str, Any]) -> str:
    """Render the structured dedup result as one advisory Markdown section."""
    summary = result.get("summary")
    summary = summary if isinstance(summary, Mapping) else {}
    lines = [
        "## Source Deduplication (Advisory)",
        "",
        (
            f"{summary.get('citations_reviewed', 0)} citation(s) -> "
            f"{summary.get('unique_fingerprints', 0)} unique fingerprint(s); "
            f"{summary.get('duplicate_citations', 0)} duplicate(s) grouped. "
            "Contradicting sources are never silently merged."
        ),
        "",
    ]
    for group in _rows(result.get("groups")):
        if group.get("overlap_reported"):
            lines.append(
                f"- Numbers {group.get('member_numbers')} share {group.get('basis')} fingerprint "
                f"(representative: {group.get('representative_number')}, "
                f"contradictory: {bool(group.get('contradictory'))})."
            )
    return "\n".join(lines)
