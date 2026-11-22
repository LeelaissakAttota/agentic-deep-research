"""P5-04: deterministic, additive claim-to-evidence mapping for research reports.

This module is a *pure* builder: it reads identifiers and provenance that the
orchestrator, analysis agent and verifier already produce, and assembles an
explainable ``report["claim_evidence_map"]`` object. It performs no network or
model call, invents no identifier, URL, title, timestamp or excerpt, and does
not change any existing report field.

Relationships are classified on each individual claim-evidence edge with the
existing offline heuristic (``fact_check.heuristic_verdict``) against the text
actually read for that evidence record. An overall verifier verdict is never
broadcast to every edge; unresolved or malformed references are reported
explicitly as insufficient / unavailable instead of being guessed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import claim_id, normalize_claim_text
from deep_research.verification.fact_check import extract_claims, heuristic_verdict

SCHEMA_VERSION = "1.0"

REL_SUPPORTING = "supporting"
REL_OPPOSING = "opposing"
REL_INSUFFICIENT = "insufficient_evidence"

STATUS_SUPPORTED = "SUPPORTED"
STATUS_CONTRADICTED = "CONTRADICTED"
STATUS_MIXED = "MIXED"
STATUS_INSUFFICIENT = "INSUFFICIENT_EVIDENCE"

_VERDICT_TO_REL = {
    "supported": REL_SUPPORTING,
    "partially_supported": REL_SUPPORTING,
    "contradicted": REL_OPPOSING,
    "unsupported": REL_INSUFFICIENT,
    "no_evidence": REL_INSUFFICIENT,
}

_MAX_EXCERPT = 1000


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_uuid(value: Any) -> UUID | None:
    """Parse a UUID without ever converting a source id into an evidence id."""
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value.strip())
        except (ValueError, AttributeError):
            return None
    return None


def _dedupe(values: Sequence[Any]) -> list[str]:
    out: list[str] = []
    for value in values:
        text = str(value)
        if text not in out:
            out.append(text)
    return out


def _index_live_findings(
    state: ResearchState,
    evidence_by_id: dict[str, dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
) -> None:
    """Register the real evidence ids and provenance recorded during research."""
    findings = state.metadata.get("live_findings") if isinstance(state.metadata, Mapping) else None
    for finding in findings if isinstance(findings, list) else []:
        if not isinstance(finding, Mapping):
            continue
        section = _text(finding.get("section"))
        for row in finding.get("sources") or []:
            if not isinstance(row, Mapping):
                continue
            source_id = _text(row.get("source_id")) or None
            if source_id and source_id not in source_by_id:
                source_by_id[source_id] = {
                    "source_id": source_id,
                    "url": _text(row.get("url")) or None,
                    "title": _text(row.get("title")) or None,
                    "retrieved_at": _text(row.get("retrieved_at")) or None,
                    "section": section,
                }
            excerpt = _text(row.get("excerpt"))[:_MAX_EXCERPT]
            for raw in row.get("evidence_ids") or []:
                parsed = _as_uuid(raw)
                if parsed is None or str(parsed) in evidence_by_id:
                    continue
                evidence_by_id[str(parsed)] = {
                    "evidence_id": str(parsed),
                    "source_id": source_id,
                    "url": _text(row.get("url")) or None,
                    "title": _text(row.get("title")) or None,
                    "retrieved_at": _text(row.get("retrieved_at")) or None,
                    "section": section,
                    "excerpt": excerpt,
                    "availability": "available" if excerpt.strip() else "unavailable",
                }


def _enrich_from_citations(
    report: Mapping[str, Any],
    evidence_by_id: dict[str, dict[str, Any]],
    source_by_id: dict[str, dict[str, Any]],
) -> None:
    """Fill missing provenance from real citation rows (never invent an id)."""
    for row in report.get("citations") or []:
        if not isinstance(row, Mapping):
            continue
        source_id = _text(row.get("source_id")) or None
        if source_id and source_id not in source_by_id:
            source_by_id[source_id] = {
                "source_id": source_id,
                "url": _text(row.get("url")) or None,
                "title": _text(row.get("title")) or None,
                "retrieved_at": None,
                "section": "",
            }
        excerpt = _text(row.get("excerpt"))[:_MAX_EXCERPT]
        for record in evidence_by_id.values():
            if not source_id or record["source_id"] != source_id:
                continue
            if not record.get("excerpt") and excerpt:
                record["excerpt"] = excerpt
                record["availability"] = "available"
            source = source_by_id.get(source_id, {})
            record["url"] = record.get("url") or source.get("url")
            record["title"] = record.get("title") or source.get("title")
            record["retrieved_at"] = record.get("retrieved_at") or source.get("retrieved_at")


def _citation_links(
    report: Mapping[str, Any], evidence_by_id: Mapping[str, Mapping[str, Any]]
) -> dict[int, list[str]]:
    """Citation number -> evidence ids actually linked to that cited source."""
    links: dict[int, list[str]] = {}
    for row in report.get("citations") or []:
        if not isinstance(row, Mapping):
            continue
        number = row.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            continue
        source_id = _text(row.get("source_id")) or None
        links[number] = [
            eid for eid, record in evidence_by_id.items() if source_id and record["source_id"] == source_id
        ]
    return links


def _evidence_index(
    state: ResearchState, report: Mapping[str, Any]
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[int, list[str]]]:
    """Build real evidence/source provenance and citation-number links."""
    evidence_by_id: dict[str, dict[str, Any]] = {}
    source_by_id: dict[str, dict[str, Any]] = {}
    _index_live_findings(state, evidence_by_id, source_by_id)
    _enrich_from_citations(report, evidence_by_id, source_by_id)
    return evidence_by_id, source_by_id, _citation_links(report, evidence_by_id)


def _build_edge(
    raw_id: Any,
    claim_text: str,
    evidence_by_id: Mapping[str, Mapping[str, Any]],
    known_evidence_ids: set[str],
    issues: dict[str, int],
) -> dict[str, Any]:
    """One claim-evidence edge; never guesses a relation for an unknown record."""
    parsed = _as_uuid(raw_id)
    if parsed is None:
        issues["invalid_evidence_ids"] += 1
        return {
            "evidence_id": None,
            "source_id": None,
            "relation": REL_INSUFFICIENT,
            "verdict": "invalid_evidence_id",
            "url": None,
            "title": None,
            "retrieved_at": None,
            "excerpt": None,
            "availability": "invalid",
        }

    key = str(parsed)
    record = evidence_by_id.get(key)
    if record is None:
        issues["missing_evidence_refs"] += 1
        availability = "unavailable" if key in known_evidence_ids else "missing"
        if availability == "missing":
            issues["unresolvable_evidence_refs"] += 1
        return {
            "evidence_id": key,
            "source_id": None,
            "relation": REL_INSUFFICIENT,
            "verdict": "missing_evidence",
            "url": None,
            "title": None,
            "retrieved_at": None,
            "excerpt": None,
            "availability": availability,
        }

    excerpt = _text(record.get("excerpt"))
    if not excerpt.strip():
        return {
            "evidence_id": key,
            "source_id": record.get("source_id"),
            "relation": REL_INSUFFICIENT,
            "verdict": "no_evidence",
            "url": record.get("url"),
            "title": record.get("title"),
            "retrieved_at": record.get("retrieved_at"),
            "excerpt": None,
            "availability": "unavailable",
        }

    verdict, confidence, rationale = heuristic_verdict(claim_text, [excerpt])
    return {
        "evidence_id": key,
        "source_id": record.get("source_id"),
        "relation": _VERDICT_TO_REL.get(verdict, REL_INSUFFICIENT),
        "verdict": verdict,
        "url": record.get("url"),
        "title": record.get("title"),
        "retrieved_at": record.get("retrieved_at"),
        "excerpt": excerpt,
        "availability": "available",
        "confidence": round(float(confidence), 2),
        "rationale": rationale,
    }


def _overall_status(edges: Sequence[Mapping[str, Any]]) -> str:
    relations = {str(edge.get("relation")) for edge in edges}
    supporting = REL_SUPPORTING in relations
    opposing = REL_OPPOSING in relations
    if supporting and opposing:
        return STATUS_MIXED
    if opposing:
        return STATUS_CONTRADICTED
    if supporting:
        return STATUS_SUPPORTED
    return STATUS_INSUFFICIENT


def _collect_entries(state: ResearchState, report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Unify domain/report claim identities with cited sentences of the report."""
    entries: list[dict[str, Any]] = []
    by_text: dict[str, dict[str, Any]] = {}
    entry: dict[str, Any] | None
    for row in report.get("claims") or []:
        if not isinstance(row, Mapping):
            continue
        text = _text(row.get("text"))
        if not text:
            continue
        section = _text(row.get("section"))
        parsed_id = _as_uuid(row.get("id"))
        canonical = str(parsed_id) if parsed_id else str(claim_id(state.id, text, section))
        if any(item["claim_id"] == canonical for item in entries):
            continue
        entry = {
            "claim_id": canonical,
            "claim_text": text,
            "section": section,
            "_raw_evidence_ids": _dedupe(row.get("evidence_ids") or []),
            "_citations": [],
        }
        entries.append(entry)
        by_text.setdefault(normalize_claim_text(text), entry)

    for extracted in extract_claims(_text(report.get("content"))):
        key = normalize_claim_text(extracted.text)
        entry = by_text.get(key)
        if entry is None:
            canonical = str(claim_id(state.id, extracted.text, extracted.section))
            if any(item["claim_id"] == canonical for item in entries):
                continue
            entry = {
                "claim_id": canonical,
                "claim_text": extracted.text,
                "section": extracted.section,
                "_raw_evidence_ids": [],
                "_citations": [],
            }
            entries.append(entry)
            by_text[key] = entry
        for number in extracted.citations:
            if number not in entry["_citations"]:
                entry["_citations"].append(number)
    return entries


def _edges_for_entry(
    entry: Mapping[str, Any],
    citation_to_evidence: Mapping[int, list[str]],
    evidence_by_id: Mapping[str, Mapping[str, Any]],
    known_evidence_ids: set[str],
    issues: dict[str, int],
    evidence_to_claims: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build de-duplicated edges and update the reverse index for one claim."""
    evidence_ids = list(entry["_raw_evidence_ids"])
    for number in entry["_citations"]:
        for eid in citation_to_evidence.get(number, []):
            if eid not in evidence_ids:
                evidence_ids.append(eid)

    edges: list[dict[str, Any]] = []
    seen_edges: set[str] = set()
    for raw_id in evidence_ids:
        edge = _build_edge(raw_id, str(entry["claim_text"]), evidence_by_id, known_evidence_ids, issues)
        dedupe_key = str(edge.get("evidence_id")) if edge.get("evidence_id") else f"invalid:{len(edges)}"
        if dedupe_key in seen_edges:
            continue
        seen_edges.add(dedupe_key)
        edges.append(edge)
        evidence_id = edge.get("evidence_id")
        if not evidence_id:
            continue
        agg = evidence_to_claims.setdefault(
            evidence_id,
            {"evidence_id": evidence_id, "source_id": edge.get("source_id"), "claim_ids": [], "relations": []},
        )
        if entry["claim_id"] not in agg["claim_ids"]:
            agg["claim_ids"].append(entry["claim_id"])
        if edge["relation"] not in agg["relations"]:
            agg["relations"].append(edge["relation"])
    return edges


def build_claim_evidence_map(
    state: ResearchState,
    analysis_result: Mapping[str, Any] | None = None,
    report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the additive ``claim_evidence_map`` object.

    Pure and deterministic: the same inputs always produce the same structure,
    and no input is mutated.
    """
    analysis_result = analysis_result if isinstance(analysis_result, Mapping) else {}
    report = report if isinstance(report, Mapping) else {}

    evidence_by_id, source_by_id, citation_to_evidence = _evidence_index(state, report)
    known_evidence_ids = {
        str(item) for item in (state.gathered_evidence or []) if isinstance(item, UUID)
    } | set(evidence_by_id)
    known_evidence_ids |= {
        str(item)
        for item in (analysis_result.get("evidence_gathered") or [])
        if isinstance(item, UUID)
    }
    issues = {"invalid_evidence_ids": 0, "missing_evidence_refs": 0, "unresolvable_evidence_refs": 0}

    entries = _collect_entries(state, report)
    evidence_to_claims: dict[str, dict[str, Any]] = {}
    claims: list[dict[str, Any]] = []
    unmapped: list[dict[str, Any]] = []

    ordered = sorted(entries, key=lambda item: (item["section"], normalize_claim_text(item["claim_text"]), item["claim_id"]))
    for entry in ordered:
        edges = _edges_for_entry(entry, citation_to_evidence, evidence_by_id, known_evidence_ids, issues, evidence_to_claims)
        claims.append(
            {
                "claim_id": entry["claim_id"],
                "claim_text": entry["claim_text"],
                "section": entry["section"],
                "overall_status": _overall_status(edges),
                "evidence": edges,
            }
        )
        if not edges:
            unmapped.append(
                {
                    "claim_id": entry["claim_id"],
                    "claim_text": entry["claim_text"],
                    "section": entry["section"],
                    "reason": "no_evidence_link",
                }
            )

    def count(status: str) -> int:
        return sum(1 for item in claims if item["overall_status"] == status)

    summary = {
        "total_claims": len(claims),
        "supported_claims": count(STATUS_SUPPORTED),
        "contradicted_claims": count(STATUS_CONTRADICTED),
        "mixed_claims": count(STATUS_MIXED),
        "insufficient_claims": count(STATUS_INSUFFICIENT),
        "unmapped_claims": len(unmapped),
        "sources_resolved": len(source_by_id),
        **issues,
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "summary": summary,
        "claims": claims,
        "unmapped_claims": unmapped,
        "evidence_to_claims": [evidence_to_claims[key] for key in sorted(evidence_to_claims)],
    }


_RELATION_LABELS = {
    REL_SUPPORTING: "Supporting evidence",
    REL_OPPOSING: "Opposing evidence",
    REL_INSUFFICIENT: "Insufficient or unavailable evidence",
}


def _render_edge(edge: Mapping[str, Any]) -> str:
    evidence_id = _text(edge.get("evidence_id"))[:8] or "invalid id"
    source = _text(edge.get("title")) or "source unavailable"
    locator = f" — {_text(edge.get('url'))}" if edge.get("url") else " — no source locator recorded"
    retrieved = _text(edge.get("retrieved_at"))
    if retrieved:
        locator += f" (retrieved {retrieved})"
    return f"  - Evidence {evidence_id}: {source}{locator} [{_text(edge.get('verdict'))}]"


def _render_claim(claim: Mapping[str, Any]) -> list[str]:
    lines = [
        f"### {_text(claim.get('claim_id'))[:8]} — {_text(claim.get('claim_text'))}",
        "",
        f"Overall status: **{_text(claim.get('overall_status'))}**",
        "",
    ]
    edges = [edge for edge in (claim.get("evidence") or []) if isinstance(edge, Mapping)]
    emitted = 0
    for relation, label in _RELATION_LABELS.items():
        matching = [edge for edge in edges if edge.get("relation") == relation]
        if not matching:
            continue
        lines.append(f"- {label}:")
        lines.extend(_render_edge(edge) for edge in matching)
        emitted += len(matching)
    if not emitted:
        lines.append("- No evidence relationships were recorded for this claim.")
    lines.append("")
    return lines


def claim_evidence_map_markdown(mapping: Mapping[str, Any]) -> str:
    """Render the structured mapping as an advisory Markdown section."""
    raw_summary = mapping.get("summary")
    summary: Mapping[str, Any] = raw_summary if isinstance(raw_summary, Mapping) else {}
    lines = [
        "## Claim–Evidence Map",
        "",
        (
            f"**{summary.get('total_claims', 0)} key claim(s):** "
            f"{summary.get('supported_claims', 0)} supported, "
            f"{summary.get('contradicted_claims', 0)} contradicted, "
            f"{summary.get('mixed_claims', 0)} mixed, "
            f"{summary.get('insufficient_claims', 0)} insufficient evidence, "
            f"{summary.get('unmapped_claims', 0)} unmapped. Advisory only; no report field is changed."
        ),
        "",
    ]
    for claim in mapping.get("claims") or []:
        if isinstance(claim, Mapping):
            lines.extend(_render_claim(claim))

    lines.append("**Unmapped key claims**")
    unmapped = [row for row in (mapping.get("unmapped_claims") or []) if isinstance(row, Mapping)]
    if unmapped:
        lines.extend(f"- {_text(row.get('claim_text'))} ({_text(row.get('reason'))})" for row in unmapped)
    else:
        lines.append("- None.")
    return "\n".join(lines)
