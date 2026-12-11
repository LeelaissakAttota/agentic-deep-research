"""P5-07: deterministic, advisory grounding check for an assembled report.

Reuses the verdicts and claim-evidence artifacts already produced by the
verification, P5-06 coverage and P5-04 mapping stages. It is a pure reader:
no model, network, database or tool call; no modification of the report.
Every report claim receives exactly one machine-readable grounding status
from the documented vocabulary, plus an advisory mitigation record.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from deep_research.evidence.claim import claim_id, normalize_claim_text
from deep_research.verification.fact_check import extract_claims

SCHEMA_VERSION = "1.0"
TASK_ID = "P5-07"
STATUSES = ("supported", "weakly_supported", "contradicted", "unverified", "insufficient_evidence")
MAX_CLAIMS = 60
MAX_REFS = 6
MAX_TEXT = 240
MAX_LIMITATIONS = 6

_VERDICT_TO_STATUS = {
    "supported": "supported",
    "partially_supported": "weakly_supported",
    "contradicted": "contradicted",
    "unsupported": "unverified",
    "no_evidence": "insufficient_evidence",
    # H5: a failed judge is authoritative; evidence edges cannot re-promote it.
    "unverified": "unverified",
}


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(_text(value).split())[:limit]


def _dedupe(values: Sequence[Any]) -> list[str]:
    out: list[str] = []
    for value in values:
        text = str(value)
        if text and text not in out:
            out.append(text)
    return out


def _mapping(report: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    value = report.get(key)
    return value if isinstance(value, Mapping) else None


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _index(rows: Sequence[Mapping[str, Any]], key: str) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        text = _text(row.get(key))
        if text:
            out.setdefault(normalize_claim_text(text), row)
    return out


def _add_entry(
    entries: dict[str, dict[str, Any]],
    text: Any,
    cid: Any = None,
    section: Any = "",
    citations: Sequence[Any] = (),
) -> None:
    cleaned = _clean(text)
    key = normalize_claim_text(cleaned)
    if not key:
        return
    entry = entries.setdefault(key, {"claim_text": cleaned, "claim_id": None, "section": "", "citations": []})
    if cid and not entry["claim_id"]:
        entry["claim_id"] = str(cid)
    if section and not entry["section"]:
        entry["section"] = _text(section)
    for number in citations:
        if isinstance(number, int) and number not in entry["citations"]:
            entry["citations"].append(number)


def _claim_entries(report: Mapping[str, Any], state: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Unify every source of report claims; cited sentences are always included."""
    entries: dict[str, dict[str, Any]] = {}
    mapping = _mapping(report, "claim_evidence_map")
    for row in _rows(mapping.get("claims") if mapping else None):
        _add_entry(entries, row.get("claim_text"), row.get("claim_id"), row.get("section"))
    verification = _mapping(report, "verification")
    for row in _rows(verification.get("claims") if verification else None):
        _add_entry(entries, row.get("claim"), None, row.get("section"), row.get("citations") or ())
    for row in _rows(report.get("claims")):
        _add_entry(entries, row.get("text"), row.get("id"))
    for extracted in extract_claims(_text(report.get("content"))):
        _add_entry(entries, extracted.text, None, extracted.section, extracted.citations)

    run_id = getattr(state, "id", None) if state is not None else None
    for entry in entries.values():
        if not entry["claim_id"] and run_id is not None:
            entry["claim_id"] = str(claim_id(run_id, entry["claim_text"], entry["section"]))
    return sorted(entries.values(), key=lambda item: (item["section"], normalize_claim_text(item["claim_text"]), str(item["claim_id"])))


def _edge_signals(edges: Sequence[Mapping[str, Any]]) -> tuple[bool, bool, bool]:
    supporting = any(edge.get("relation") == "supporting" for edge in edges)
    opposing = any(edge.get("relation") == "opposing" for edge in edges)
    unavailable = any(
        edge.get("availability") in ("missing", "unavailable", "invalid") or edge.get("relation") == "insufficient_evidence"
        for edge in edges
    )
    return supporting, opposing, unavailable


def _status(verdict: str | None, mapped: str | None, unmapped: bool, edges: Sequence[Mapping[str, Any]]) -> str:
    supporting, opposing, unavailable = _edge_signals(edges)
    if verdict == "contradicted" or mapped == "CONTRADICTED":
        return "contradicted"
    if verdict == "no_evidence" or mapped == "INSUFFICIENT_EVIDENCE" or unmapped:
        return "insufficient_evidence"
    if verdict is None:
        return "unverified"
    if verdict == "unverified":
        return "unverified"  # failed judge: no evidence edge may promote this claim
    if verdict == "partially_supported" or mapped == "MIXED" or opposing:
        return "weakly_supported"
    if verdict == "unsupported":
        return "unverified"
    # A "supported" verdict cannot promote a claim whose evidence links are
    # missing/unavailable: check that first so it is never reported as grounded.
    if unavailable:
        return "insufficient_evidence"
    if verdict == "supported":
        return "supported"
    if mapped == "SUPPORTED" or supporting:
        return "supported"
    return "unverified"


def _reason(status_value: str, verdict: str | None, mapped: str | None, unmapped: bool, edges: Sequence[Mapping[str, Any]]) -> str:
    if status_value == "contradicted":
        return f"contradiction recorded (verdict: {verdict or 'unavailable'}; mapping: {mapped or 'unavailable'})"
    if status_value == "insufficient_evidence":
        if unmapped:
            return "claim has no evidence mapping"
        if not edges:
            return "no evidence linked to this claim"
        return "linked evidence is missing, unavailable or insufficient"
    if status_value == "weakly_supported":
        return "evidence overlap is partial or conflicting"
    if status_value == "unverified":
        if verdict == "unverified":
            return "verification failed (judge error, timeout or invalid reply); claim left unverified"
        return "claim has no usable verification verdict" if verdict is None else "verification verdict is unsupported"
    return "verification verdict is supported" + (" and evidence is linked" if edges else "")


def _mitigation(status_value: str, supporting: bool) -> str:
    if status_value == "supported":
        return "none"
    if status_value == "contradicted" and not supporting:
        return "drop"
    if status_value in ("contradicted", "insufficient_evidence", "unverified"):
        return "flag"
    return "hedge"


def _refs(edges: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    return {
        "evidence_ids": _dedupe([str(e.get("evidence_id")) for e in edges if e.get("evidence_id")])[:MAX_REFS],
        "source_ids": _dedupe([str(e.get("source_id")) for e in edges if e.get("source_id")])[:MAX_REFS],
        "urls": _dedupe([str(e.get("url")) for e in edges if e.get("url")])[:MAX_REFS],
    }


def _limitations(report: Mapping[str, Any], coverage: Mapping[str, Any] | None) -> list[str]:
    out: list[str] = []
    if coverage:
        out.extend(_clean(item) for item in coverage.get("limitations") or [])
    if _mapping(report, "verification") is None:
        out.append("Claim verification was not available for this report.")
    if _mapping(report, "claim_evidence_map") is None:
        out.append("Claim-evidence mapping was not available; evidence links could not be checked.")
    return _dedupe(out)[:MAX_LIMITATIONS]


def build_grounding(
    report: Mapping[str, Any],
    state: Any | None = None,
) -> dict[str, Any]:
    """Build the additive ``grounding`` object. Pure and deterministic."""
    report = report if isinstance(report, Mapping) else {}
    entries = _claim_entries(report, state)
    verification = _mapping(report, "verification")
    mapping = _mapping(report, "claim_evidence_map")
    coverage = _mapping(report, "coverage")

    verdicts = _index(_rows(verification.get("claims") if verification else None), "claim")
    mapped = _index(_rows(mapping.get("claims") if mapping else None), "claim_text")
    unmapped_ids = {str(row.get("claim_id")) for row in _rows(mapping.get("unmapped_claims") if mapping else None) if row.get("claim_id")}

    claims: list[dict[str, Any]] = []
    for entry in entries[:MAX_CLAIMS]:
        key = normalize_claim_text(entry["claim_text"])
        verdict_row = verdicts.get(key)
        map_row = mapped.get(key)
        verdict = _text(verdict_row.get("verdict")) or None if verdict_row is not None else None
        # fact_check records the judge method ("heuristic" vs "llm:<model>");
        # a lexical verdict must never be presented as LLM verification.
        verdict_method = _text(verdict_row.get("method")) or None if verdict_row is not None else None
        mapped_status = _text(map_row.get("overall_status")) or None if map_row is not None else None
        edges = _rows(map_row.get("evidence") if map_row is not None else None)
        unmapped = bool(entry["claim_id"] and entry["claim_id"] in unmapped_ids)
        status_value = _status(verdict, mapped_status, unmapped, edges)
        supporting, _, _ = _edge_signals(edges)
        refs = _refs(edges)
        claims.append(
            {
                "claim_id": entry["claim_id"],
                "claim_text": entry["claim_text"],
                "section": entry["section"],
                "grounding_status": status_value,
                "verification": (
                    "failed"
                    if verdict == "unverified"
                    else "verified"
                    if verdict_method and verdict_method.startswith("llm:")
                    else "heuristic"
                    if verdict is not None
                    else "not_run"
                ),
                "verification_method": verdict_method,
                "verdict": verdict,
                "support_status": mapped_status,
                "reason": _reason(status_value, verdict, mapped_status, unmapped, edges),
                "mitigation": _mitigation(status_value, supporting),
                "evidence_ids": refs["evidence_ids"],
                "source_ids": refs["source_ids"],
                "urls": refs["urls"],
                "citations": list(entry["citations"]),
            }
        )

    counts = {status: sum(1 for claim in claims if claim["grounding_status"] == status) for status in STATUSES}
    flagged = [claim for claim in claims if claim["mitigation"] in ("flag", "drop")]
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "statuses": list(STATUSES),
        "summary": {
            "claims_total": len(claims),
            **counts,
            "verified": sum(1 for claim in claims if claim["verification"] == "verified"),
            "heuristic": sum(1 for claim in claims if claim["verification"] == "heuristic"),
            "not_verified": sum(1 for claim in claims if claim["verification"] in ("not_run", "failed", "heuristic")),
            "flagged": len(flagged),
        },
        "claims": claims,
        "flagged_claims": [
            {
                "claim_id": claim["claim_id"],
                "claim_text": claim["claim_text"],
                "grounding_status": claim["grounding_status"],
                "mitigation": claim["mitigation"],
            }
            for claim in flagged
        ],
        "limitations": _limitations(report, coverage),
    }


def grounding_markdown(grounding: Mapping[str, Any]) -> str:
    """Render the grounding result as one advisory Markdown section."""
    summary = _mapping(grounding, "summary") or {}
    lines = [
        "## Hallucination Guard (Advisory)",
        "",
        (
            f"**{summary.get('claims_total', 0)} report claim(s):** "
            + ", ".join(f"{counts}: {summary.get(counts, 0)}" for counts in STATUSES)
            + f". {summary.get('flagged', 0)} flagged for human attention. Advisory only; no claim was changed."
        ),
        "",
    ]
    if summary.get("heuristic"):
        lines.append(f"_{summary['heuristic']} claim(s) were judged by the offline heuristic; they are not LLM-verified._")
        lines.append("")
    for claim in _rows(grounding.get("claims")):
        lines.append(
            f"- [{claim.get('grounding_status')}] {_clean(claim.get('claim_text'))} "
            f"— mitigation: {claim.get('mitigation')} ({claim.get('reason')})"
        )
        refs = _dedupe([str(value) for value in claim.get("evidence_ids") or []])[:MAX_REFS]
        if refs:
            lines.append(f"  - Evidence: {', '.join(refs)}")
    limitations = _dedupe([_clean(item) for item in grounding.get("limitations") or []])[:MAX_LIMITATIONS]
    if limitations:
        lines += ["", "**Limitations**"] + [f"- {item}" for item in limitations]
    return "\n".join(lines)
