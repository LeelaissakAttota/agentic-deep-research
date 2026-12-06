"""P6-05: deterministic source deduplication with contradiction preservation.

Groups citations by a stable URL/content fingerprint, retains a representative,
and reports overlap without silently merging sources that disagree. Pure,
offline, stdlib only.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Any

SCHEMA_VERSION = "1.1"
TASK_ID = "P6-05"
MAX_SOURCES = 80
_URL_NOISE = re.compile(r"^(?:https?://)?(?:www\.)?", re.I)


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


def _components(citations: Sequence[Mapping[str, Any]]) -> list[list[int]]:
    """Connected components of sources sharing any exact signal (union-find)."""
    parent = list(range(len(citations)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_key: dict[str, list[int]] = {}
    for index, row in enumerate(citations):
        for _basis, key in _signals(row):
            by_key.setdefault(key, []).append(index)
    for members in by_key.values():
        for index in members[1:]:
            union(members[0], index)

    roots: dict[int, list[int]] = {}
    for index in range(len(citations)):
        roots.setdefault(find(index), []).append(index)
    return [roots[root] for root in sorted(roots)]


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
    for component in _components(citations):
        members = sorted(
            (citations[i] for i in component),
            key=lambda m: (int(m.get("number") or 0), str(m.get("url") or "")),
        )
        signals = sorted({key for member in members for _basis, key in _signals(member)})
        primary_key, _legacy_basis = _fingerprint(members[0])
        has_url = any(signal.startswith("url:") for signal in signals)
        has_content = any(signal.startswith("content:") for signal in signals)
        basis = "url+content" if has_url and has_content else "url" if has_url else "content" if has_content else "missing"
        representative = members[0]
        ids = [str(m.get("source_id")) for m in members if m.get("source_id")]
        conflict = bool(contradicting & set(ids))
        if conflict:
            contradictory_groups += 1
        if len(members) > 1:
            duplicates += len(members) - 1
        summaries.append({
            "fingerprint": primary_key,
            "basis": basis,
            "match_signals": signals,
            "representative_number": representative.get("number"),
            "member_numbers": [m.get("number") for m in members],
            "source_ids": ids,
            "overlap_reported": len(members) > 1,
            "contradictory": conflict,
            "merged": len(members) > 1 and not conflict,
        })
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
        "## Source Deduplication (Advisory)", "",
        (f"{summary.get('citations_reviewed', 0)} citation(s) -> "
         f"{summary.get('unique_fingerprints', 0)} unique fingerprint(s); "
         f"{summary.get('duplicate_citations', 0)} duplicate(s) grouped. "
         "Contradicting sources are never silently merged."),
        "",
    ]
    for group in _rows(result.get("groups")):
        if group.get("overlap_reported"):
            lines.append(f"- Numbers {group.get('member_numbers')} share {group.get('basis')} fingerprint "
                         f"(representative: {group.get('representative_number')}, "
                         f"contradictory: {bool(group.get('contradictory'))}).")
    return "\n".join(lines)
