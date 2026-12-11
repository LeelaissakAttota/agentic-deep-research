"""P8-04: deterministic, advisory-only criticism of an assembled research report.

This module is a *pure reader* of the report artifacts already produced by the
verification, P5-06 coverage and P5-04 claim-evidence-mapping stages. It never
modifies the report, claims, evidence, sources, verdicts, credibility or any
other field. It performs no model call, network access, tool call or research.

Criticism is grounded in existing records: every counter-argument that uses
evidence carries the evidence/source identifiers already present in the
claim-evidence map. Analytical content is labelled explicitly as a hypothesis
or limitation and never presented as verified evidence. No new numeric score
is invented; ordering uses transparent reason categories with stable tie
breakers.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from deep_research.evidence.claim import normalize_claim_text

SCHEMA_VERSION = "1.0"
TASK_ID = "P8-04"
MAX_CLAIMS = 8
MAX_COUNTERS = 12
MAX_GAPS = 8
MAX_TEXT = 300
MAX_IDS = 6

_OPPOSING = "opposing"
_SUPPORTING = "supporting"
_INSUFFICIENT = "insufficient_evidence"
_NEGATIVE_VERDICTS = frozenset({"contradicted", "unsupported", "no_evidence", "unverified"})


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


def _verification_index(report: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    verification = _mapping(report, "verification")
    out: dict[str, Mapping[str, Any]] = {}
    for row in _rows(verification.get("claims") if verification else None):
        text = _text(row.get("claim"))
        if text:
            out.setdefault(normalize_claim_text(text), row)
    return out


def _score_index(report: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for row in _rows(report.get("claim_scores")):
        text = _text(row.get("text"))
        if text:
            out.setdefault(normalize_claim_text(text), row)
    return out


def _claim_records(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Use the P5-04 mapping; fall back to report claims for older saved reports."""
    mapping = _mapping(report, "claim_evidence_map")
    mapped = _rows(mapping.get("claims") if mapping else None)
    if mapped:
        return mapped
    out: list[Mapping[str, Any]] = []
    for row in _rows(report.get("claims")):
        text = _text(row.get("text"))
        if not text:
            continue
        out.append(
            {
                "claim_id": _text(row.get("id")) or None,
                "claim_text": text,
                "section": "",
                "overall_status": None,
                "evidence": [{"evidence_id": str(e), "relation": None} for e in row.get("evidence_ids") or []],
            }
        )
    return out


def _unmapped_ids(report: Mapping[str, Any]) -> set[str]:
    mapping = _mapping(report, "claim_evidence_map")
    return {str(row.get("claim_id")) for row in _rows(mapping.get("unmapped_claims") if mapping else None) if row.get("claim_id")}


def _verdict(record: Mapping[str, Any], verification: Mapping[str, Mapping[str, Any]]) -> str | None:
    row = verification.get(normalize_claim_text(_text(record.get("claim_text"))))
    if row is None:
        return None
    return _text(row.get("verdict")) or None


def _score(record: Mapping[str, Any], scores: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any] | None:
    return scores.get(normalize_claim_text(_text(record.get("claim_text"))))


def _supporting(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [e for e in _rows(record.get("evidence")) if e.get("relation") == _SUPPORTING]


def _opposing(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [e for e in _rows(record.get("evidence")) if e.get("relation") == _OPPOSING]


def _insufficient(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [e for e in _rows(record.get("evidence")) if e.get("relation") == _INSUFFICIENT]


def _refs(edges: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    return {
        "evidence_ids": _dedupe([str(e.get("evidence_id")) for e in edges if e.get("evidence_id")])[:MAX_IDS],
        "source_ids": _dedupe([str(e.get("source_id")) for e in edges if e.get("source_id")])[:MAX_IDS],
        "urls": _dedupe([str(e.get("url")) for e in edges if e.get("url")])[:MAX_IDS],
    }


def _reason_list(
    record: Mapping[str, Any],
    verdict: str | None,
    score: Mapping[str, Any] | None,
    unmapped: set[str],
    support: Sequence[Mapping[str, Any]],
    oppose: Sequence[Mapping[str, Any]],
    insufficient: Sequence[Mapping[str, Any]],
) -> list[str]:
    reasons: list[str] = []
    if verdict in _NEGATIVE_VERDICTS:
        reasons.append(f"verification verdict: {verdict}")
    status = _text(record.get("overall_status"))
    if status in ("CONTRADICTED", "INSUFFICIENT_EVIDENCE", "MIXED"):
        reasons.append(f"claim-evidence status: {status}")
    if record.get("claim_id") and str(record["claim_id"]) in unmapped:
        reasons.append("claim has no evidence mapping")
    if not support:
        reasons.append("no supporting evidence link")
    if oppose:
        reasons.append(f"{len(oppose)} opposing evidence record(s)")
    unavailable = [e for e in insufficient if e.get("availability") in ("missing", "unavailable", "invalid")]
    if unavailable:
        reasons.append(f"{len(unavailable)} evidence reference(s) unavailable")
    if verdict is None:
        reasons.append("claim verification unavailable")
    if score is not None and score.get("confidence", 0) >= 0.8 and (verdict in _NEGATIVE_VERDICTS or status == "INSUFFICIENT_EVIDENCE"):
        reasons.append("stated confidence exceeds evidence strength")
    return reasons


def _priority(record: Mapping[str, Any], verdict: str | None, reasons: Sequence[str]) -> int:
    if verdict == "contradicted" or record.get("overall_status") == "CONTRADICTED":
        return 1
    if verdict in ("no_evidence", "unsupported") or record.get("overall_status") == "INSUFFICIENT_EVIDENCE":
        return 2
    if verdict == "partially_supported" or record.get("overall_status") == "MIXED":
        return 3
    return 4 if reasons else 5


def _weakest(
    records: Sequence[Mapping[str, Any]],
    verification: Mapping[str, Mapping[str, Any]],
    scores: Mapping[str, Mapping[str, Any]],
    unmapped: set[str],
) -> list[dict[str, Any]]:
    candidates: list[tuple[int, str, dict[str, Any]]] = []
    for record in records:
        verdict = _verdict(record, verification)
        score = _score(record, scores)
        support, oppose, insufficient = _supporting(record), _opposing(record), _insufficient(record)
        reasons = _reason_list(record, verdict, score, unmapped, support, oppose, insufficient)
        if not reasons:
            continue
        refs = _refs([*support, *oppose, *insufficient])
        row = {
            "claim_id": _text(record.get("claim_id")) or None,
            "claim_text": _clean(record.get("claim_text")),
            "reasons": reasons,
            "evidence_ids": refs["evidence_ids"],
            "source_ids": refs["source_ids"],
            "verdicts": _dedupe([v for v in (verdict, _text(score.get("label")) if score else None) if v]),
            "status": _text(record.get("overall_status")) or None,
        }
        candidates.append((_priority(record, verdict, reasons), str(row["claim_id"] or row["claim_text"]), row))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in candidates[:MAX_CLAIMS]]


def _strongest(
    records: Sequence[Mapping[str, Any]],
    verification: Mapping[str, Mapping[str, Any]],
    scores: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    ranked: list[tuple[int, int, str, dict[str, Any]]] = []
    for record in records:
        verdict = _verdict(record, verification)
        support, oppose, _ = _supporting(record), _opposing(record), _insufficient(record)
        if verdict in _NEGATIVE_VERDICTS or oppose or not support:
            continue
        rank = 0 if record.get("overall_status") == "SUPPORTED" else 1
        reason = "supported verification verdict with linked evidence" if verdict == "supported" else "linked supporting evidence"
        score = _score(record, scores)
        if score and score.get("label"):
            reason += f"; confidence label {score['label']}"
        refs = _refs(support)
        row = {
            "claim_id": _text(record.get("claim_id")) or None,
            "claim_text": _clean(record.get("claim_text")),
            "reason": reason,
            "evidence_ids": refs["evidence_ids"],
        }
        ranked.append((rank, -len(support), str(row["claim_id"] or row["claim_text"]), row))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    return ranked[0][3]


def _opposing_counter(record: Mapping[str, Any], oppose: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    refs = _refs(oppose)
    basis = _dedupe([_text(e.get("verdict")) or _text(e.get("rationale")) for e in oppose])[:2]
    return {
        "claim_id": _text(record.get("claim_id")) or None,
        "kind": "opposing_evidence",
        "text": f"Opposing evidence was recorded for the conclusion: {_clean(record.get('claim_text'))}",
        "evidence_ids": refs["evidence_ids"],
        "source_ids": refs["source_ids"],
        "urls": refs["urls"],
        "basis": "; ".join(basis) if basis else "opposing relation in the claim-evidence map",
    }


def _counter_arguments(
    records: Sequence[Mapping[str, Any]],
    verification: Mapping[str, Mapping[str, Any]],
    coverage: Mapping[str, Any] | None,
    conflicts: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for record in records:
        oppose = _opposing(record)
        if not oppose:
            continue
        out.append(_opposing_counter(record, oppose))
        if record.get("overall_status") == "MIXED" or _verdict(record, verification) == "contradicted":
            out.append(
                {
                    "claim_id": _text(record.get("claim_id")) or None,
                    "kind": "alternative_hypothesis",
                    "text": "Mixed or contradicted evidence means this conclusion may hold only under some conditions.",
                    "evidence_ids": [],
                    "source_ids": [],
                    "urls": [],
                    "basis": "analytical hypothesis derived from existing opposing evidence; not verified fact",
                }
            )
        if len(out) >= MAX_COUNTERS:
            return out
    if conflicts and len(out) < MAX_COUNTERS:
        out.append(
            {
                "claim_id": None,
                "kind": "alternative_hypothesis",
                "text": "Existing contradiction report identifies disagreements that limit a single settled conclusion.",
                "evidence_ids": [],
                "source_ids": [],
                "urls": [],
                "basis": "references report['contradictions']; not a duplicate contradiction report",
            }
        )
    gap_rows: list[Any] = []
    if coverage:
        gap_rows.extend(coverage.get("gaps") or [])
        gap_rows.extend(coverage.get("missing_evidence") or [])
    gaps = _dedupe(gap_rows)[:MAX_GAPS]
    for gap in gaps:
        if len(out) >= MAX_COUNTERS:
            break
        out.append(
            {
                "claim_id": None,
                "kind": "missing_perspective",
                "text": _clean(gap),
                "evidence_ids": [],
                "source_ids": [],
                "urls": [],
                "basis": "evidence gap recorded by P5-06 coverage; not evidence of the opposite",
            }
        )
    return out


def _concerns(coverage: Mapping[str, Any] | None, unmapped: set[str]) -> list[str]:
    if not coverage:
        return []
    items = _dedupe([*(coverage.get("missing_evidence") or []), *(coverage.get("gaps") or [])])
    items.extend(sorted(f"Claim {cid} has no evidence mapping" for cid in unmapped))
    return [_clean(item) for item in items[:MAX_GAPS]]


def _limitations(coverage: Mapping[str, Any] | None, records: Sequence[Mapping[str, Any]], report: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    if coverage:
        out.extend(_dedupe([_clean(item) for item in coverage.get("limitations") or []])[:MAX_GAPS])
    if not _mapping(report, "verification"):
        out.append("Claim verification was not run for this report.")
    if not _mapping(report, "claim_evidence_map"):
        out.append("Claim-evidence mapping was not available; criticism uses report claims only.")
    if any(record.get("overall_status") is None for record in records):
        out.append("Some claim-evidence statuses were unavailable.")
    if report.get("partial"):
        out.append("The report was marked partial; conclusions may rest on incomplete research.")
    return _dedupe(out)[:MAX_GAPS]


def build_critic(report: Mapping[str, Any]) -> dict[str, Any]:
    """Build the additive ``critic`` object. Pure, deterministic, read-only."""
    report = report if isinstance(report, Mapping) else {}
    records = _claim_records(report)
    verification = _verification_index(report)
    scores = _score_index(report)
    coverage = _mapping(report, "coverage")
    conflicts = _rows(report.get("contradictions"))
    unmapped = _unmapped_ids(report)

    weakest = _weakest(records, verification, scores, unmapped)
    strongest = _strongest(records, verification, scores)
    counters = _counter_arguments(records, verification, coverage, conflicts)
    concerns = _concerns(coverage, unmapped)
    limits = _limitations(coverage, records, report)

    contradicted = sum(1 for r in records if _verdict(r, verification) == "contradicted" or r.get("overall_status") == "CONTRADICTED")
    negative = sum(1 for r in records if _verdict(r, verification) in _NEGATIVE_VERDICTS)
    opposing_ids = {str(e.get("evidence_id")) for record in records for e in _opposing(record) if e.get("evidence_id")}
    preserved_ids = {eid for item in counters if item["kind"] == "opposing_evidence" for eid in item["evidence_ids"]}

    assessment = (
        f"Advisory critique of {len(records)} claim(s): {contradicted} contradicted, "
        f"{negative} with negative verification verdicts, {len(weakest)} flagged as weak, "
        f"{len(counters)} counter-argument(s). This assessment does not change the report."
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "overall_assessment": assessment,
        "strongest_conclusion": strongest,
        "weakest_claims": weakest,
        "counter_arguments": counters,
        "evidence_gap_concerns": concerns,
        "confidence_limitations": limits,
        "recommended_human_review": bool(weakest or contradicted or counters or concerns),
        "summary": {
            "claims_reviewed": len(records),
            "weakest_claim_count": len(weakest),
            "counter_argument_count": len(counters),
            "opposing_evidence_preserved": opposing_ids.issubset(preserved_ids),
        },
    }


def critic_markdown(critic: Mapping[str, Any]) -> str:
    """Render the structured critic result as an advisory Markdown section."""
    lines = ["## Critical Review (Advisory)", "", _text(critic.get("overall_assessment")), ""]
    strongest = _mapping(critic, "strongest_conclusion")
    if strongest:
        lines += [
            "**Strongest conclusion**",
            f"- {_text(strongest.get('claim_text'))} — {_text(strongest.get('reason'))}",
            "",
        ]
    lines.append("**Weakest claims**")
    weakest = _rows(critic.get("weakest_claims"))
    if weakest:
        for claim in weakest:
            lines.append(f"- {_text(claim.get('claim_text'))} ({_text(claim.get('status')) or 'status unavailable'})")
            lines.extend(f"  - {reason}" for reason in claim.get("reasons") or [])
    else:
        lines.append("- None identified from the available verification and mapping data.")
    lines += ["", "**Counter-arguments**"]
    counters = _rows(critic.get("counter_arguments"))
    if counters:
        for item in counters:
            ids = ", ".join(str(v) for v in item.get("evidence_ids") or []) or "no evidence record"
            lines.append(f"- [{_text(item.get('kind'))}] {_text(item.get('text'))} — evidence: {ids}")
    else:
        lines.append("- No counter-arguments derived from the available evidence.")
    for key, title in (("evidence_gap_concerns", "Evidence gaps"), ("confidence_limitations", "Confidence limitations")):
        lines += ["", f"**{title}**"]
        values = _dedupe([_clean(v) for v in critic.get(key) or []])[:MAX_GAPS]
        if values:
            lines.extend(f"- {value}" for value in values)
        else:
            lines.append("- None recorded.")
    lines += ["", f"**Recommended human review:** {'yes' if critic.get('recommended_human_review') else 'no'}"]
    return "\n".join(lines)
