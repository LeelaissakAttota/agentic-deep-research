"""P5-02: deterministic, advisory citation-to-evidence verification.

Checks that every verified report claim cites evidence records that actually
exist, carry a stable evidence/source identifier, and are relevant to the claim
text. A citation with no matching record is reported as unverified — never
silently accepted. Pure reader: no network, model, database or report mutation.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from deep_research.evidence.claim import normalize_claim_text
from deep_research.verification.text import content_terms

SCHEMA_VERSION = "1.0"
TASK_ID = "P5-02"
MAX_CLAIMS = 60
MAX_REASONS = 6


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clean(value: Any, limit: int = 240) -> str:
    return " ".join(_text(value).split())[:limit]


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _citation_index(report: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    index: dict[int, Mapping[str, Any]] = {}
    for row in _rows(report.get("citations")):
        value = row.get("number")
        if not isinstance(value, (int, str)):
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in index:
            index[number] = row
    return index


def _source_evidence_index(report: Mapping[str, Any]) -> dict[str, list[str]]:
    """Map a source ID to the evidence IDs of records actually linked to it.

    ``claim_evidence_map`` is the only report structure that ties an evidence ID
    to its source ID (``Evidence.source_id``). Report citation rows carry only a
    ``source_id``. References marked invalid, missing or unavailable are ignored:
    a source identifier is never promoted into an evidence identifier.
    """
    mapping = report.get("claim_evidence_map")
    index: dict[str, list[str]] = {}
    if not isinstance(mapping, Mapping):
        return index

    accepted: set[tuple[str, str]] = set()

    def add(source_id: Any, evidence_id: Any, availability: Any = None) -> None:
        source = _text(source_id)
        evidence = _text(evidence_id)
        if not source or not evidence:
            return
        if availability is not None and availability != "available":
            return
        ids = index.setdefault(source, [])
        if evidence not in ids:
            ids.append(evidence)
        accepted.add((source, evidence))

    for row in _rows(mapping.get("claims")):
        for edge in _rows(row.get("evidence")):
            add(edge.get("source_id"), edge.get("evidence_id"), edge.get("availability"))
    # The reverse index is built from every edge, including unavailable ones, so
    # it cannot vouch for an evidence record on its own. Mirror only pairs that a
    # claim edge already accepted; never emit an unverified reference here.
    for entry in _rows(mapping.get("evidence_to_claims")):
        source = _text(entry.get("source_id"))
        evidence = _text(entry.get("evidence_id"))
        if (source, evidence) in accepted and evidence not in index[source]:
            index[source].append(evidence)
    return index


def _claim_has_evidence(report: Mapping[str, Any], claim: str) -> bool:
    key = normalize_claim_text(claim)
    mapping = report.get("claim_evidence_map")
    rows = _rows(mapping.get("claims") if isinstance(mapping, Mapping) else None)
    for row in rows:
        if normalize_claim_text(_text(row.get("claim_text"))) != key:
            continue
        links = [e for e in _rows(row.get("evidence")) if e.get("evidence_id")]
        if links:
            return True
        ids = row.get("evidence_ids")
        return bool(ids) if isinstance(ids, list) else False
    return False


def _relevant(claim: str, citation: Mapping[str, Any]) -> bool:
    """Check relevance against the cited evidence content, not just a title."""
    terms = content_terms(claim)
    if not terms:
        return False
    excerpt = _text(citation.get("excerpt"))
    evidence = " ".join((excerpt, _text(citation.get("url"))))
    if not excerpt:
        evidence = " ".join((evidence, _text(citation.get("title"))))
    return bool(terms & content_terms(evidence))


def _numbers(value: Any) -> list[int]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[int] = []
    for item in value:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in out:
            out.append(number)
    return out


def _h5_unverified_reason(
    row: Mapping[str, Any],
    *,
    report: Mapping[str, Any],
    claim: str,
    cited: list[int],
    matched: list[dict[str, Any]],
) -> str | None:
    """Return the first fail-closed reason for this H5 row, if any."""
    h5_verdict = _text(row.get("verdict")).strip().casefold()
    h5_method = _text(row.get("method")).strip().casefold()
    if h5_verdict in {"unsupported", "no_evidence", "unverified"} or row.get("verified") is False:
        return f"verification verdict is {h5_verdict or 'unverified'}; claim stays unverified"
    if h5_method and not h5_method.startswith("llm:"):
        # Fail closed: heuristic/lexical verdicts never count as verified.
        return f"verification method is {h5_method}; claim stays unverified (requires LLM verification)"
    if not cited:
        return "claim has no citation"
    if not _claim_has_evidence(report, claim) and matched:
        return "claim has no mapped evidence link"
    return None


def build_citation_verification(report: Mapping[str, Any]) -> dict[str, Any]:
    """Return an additive ``citation_verification`` object for the report."""
    report = report if isinstance(report, Mapping) else {}
    citations = _citation_index(report)
    source_evidence = _source_evidence_index(report)
    verification = report.get("verification")
    rows = _rows(verification.get("claims") if isinstance(verification, Mapping) else None)

    results: list[dict[str, Any]] = []
    for row in rows[:MAX_CLAIMS]:
        claim = _text(row.get("claim"))
        if not claim:
            continue
        cited = _numbers(row.get("citations"))
        reasons: list[str] = []
        matched: list[dict[str, Any]] = []
        for number in cited:
            record = citations.get(number)
            if record is None:
                reasons.append(f"citation [{number}] has no matching evidence record")
                continue
            if not record.get("source_id") and not record.get("url"):
                reasons.append(f"citation [{number}] has no evidence or source identifier")
                continue
            if not _relevant(claim, record):
                reasons.append(f"citation [{number}] is not relevant to the claim text")
                continue
            source_id = _text(record.get("source_id")) or None
            evidence_ids = list(source_evidence.get(source_id, [])) if source_id else []
            matched.append(
                {
                    "number": number,
                    "source_id": source_id,
                    "evidence_id": evidence_ids[0] if evidence_ids else None,
                    "evidence_ids": evidence_ids,
                    "url": _text(record.get("url")) or None,
                }
            )
        # H5 is authoritative: a mapped evidence edge must never promote a
        # claim whose verifier verdict is negative (fail closed, like grounding).
        h5_reason = _h5_unverified_reason(row, report=report, claim=claim, cited=cited, matched=matched)
        if h5_reason:
            reasons.append(h5_reason)
        status = "verified" if not reasons else "unverified"
        results.append(
            {
                "claim": _clean(claim),
                "section": _text(row.get("section")) or "Findings",
                "verdict": _text(row.get("verdict")) or None,
                "status": status,
                "citations": cited,
                "matched_records": matched,
                "reasons": reasons[:MAX_REASONS],
            }
        )

    counts = {status: sum(1 for item in results if item["status"] == status) for status in ("verified", "unverified")}
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "summary": {
            "claims_checked": len(results),
            "citations_available": len(citations),
            **counts,
        },
        "claims": results,
        "unverified_claims": [item["claim"] for item in results if item["status"] == "unverified"],
    }


def citation_verification_markdown(result: Mapping[str, Any]) -> str:
    """Render the structured result as one advisory Markdown section."""
    summary_value = result.get("summary")
    summary: Mapping[str, Any] = summary_value if isinstance(summary_value, Mapping) else {}
    lines = [
        "## Citation Verification (Advisory)",
        "",
        (
            f"**{summary.get('claims_checked', 0)} verified claim(s):** "
            f"{summary.get('verified', 0)} citation-backed, "
            f"{summary.get('unverified', 0)} not fully verified. "
            "Unverified citations are reported, never silently accepted. Advisory only."
        ),
        "",
    ]
    rows = _rows(result.get("claims"))
    unverified = [item for item in rows if item.get("status") == "unverified"]
    if not unverified:
        lines.append("- No citation gaps identified from the available verification data.")
    else:
        for item in unverified:
            lines.append(f"- {_text(item.get('claim'))}")
            for reason in item.get("reasons") or []:
                lines.append(f"  - {_text(reason)}")
    return "\n".join(lines)
