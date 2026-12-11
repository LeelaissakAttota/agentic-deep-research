"""FV-11: deterministic publication gate for claim-evidence-source relationships.

The gate is a pure reader of the report and the research state. It never edits a
claim, a citation or an evidence record; it attaches an additive ``publication``
object and a boolean ``verified`` flag. It never invents identifiers, evidence
or source provenance, and it never repairs a broken reference.

Fail-closed policy
------------------
* ``mode="verified"`` (default): every claim must be SUPPORTED and every
  citation valid, with no validation errors and no recorded contradiction.
  Otherwise the report is BLOCKED and ``verified`` is False.
* ``mode="draft"``: the same validation runs, but the result is always labelled
  DRAFT and never verified. Draft is an explicit lower-assurance mode; it is
  not a way to publish unsupported content as verified.

Canonical statuses
------------------
``SUPPORTED``, ``PARTIALLY_SUPPORTED``, ``UNSUPPORTED``, ``CONFLICTING``,
``NEEDS_REVIEW``. Only ``NEEDS_REVIEW`` is new to the codebase. It covers
heuristic-only (advisory) evidence and missing verification verdicts that
cannot honestly be called supported.

The gate requires an explicit chain: claim -> evidence id -> source id -> the
research run. A reference that is absent, belongs to another run, points at a
deleted/unavailable source, or disagrees with the claim's evidence chain is a
validation error, not a reason to guess.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from deep_research.demo import DEMO_BANNER
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import claim_id, normalize_claim_text
from deep_research.verification.fact_check import heuristic_verdict

SCHEMA_VERSION = "1.0"
TASK_ID = "FV-11"

STATUS_SUPPORTED = "SUPPORTED"
STATUS_PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
STATUS_UNSUPPORTED = "UNSUPPORTED"
STATUS_CONFLICTING = "CONFLICTING"
STATUS_NEEDS_REVIEW = "NEEDS_REVIEW"
STATUS_VALUES: tuple[str, ...] = (
    STATUS_SUPPORTED,
    STATUS_PARTIALLY_SUPPORTED,
    STATUS_UNSUPPORTED,
    STATUS_CONFLICTING,
    STATUS_NEEDS_REVIEW,
)

MODE_VERIFIED = "verified"
MODE_DRAFT = "draft"

PUBLICATION_VERIFIED = "verified"
PUBLICATION_BLOCKED = "blocked"
PUBLICATION_DRAFT = "draft"

MAX_CLAIMS = 200
MAX_CITATIONS = 500
MAX_ISSUES = 200
MAX_RENDER_ISSUES = 8

_SOURCE_LEVEL_CODES = frozenset({
    "evidence_not_in_run",
    "evidence_record_missing",
    "source_not_in_run",
    "source_record_missing",
    "source_unavailable",
    "source_mismatch",
    "missing_page",
    "invalid_page",
    "invalid_section",
    "invalid_timestamp",
})

_DOCUMENT_KINDS = frozenset({"attachment", "document", "pdf", "file", "report", "paper", "packet"})


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clean(value: Any, limit: int = 300) -> str:
    return " ".join(_text(value).split())[:limit]


def _mapping(value: Any) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _as_uuid(value: Any) -> str | None:
    """Parse a UUID, never treating a source id as an evidence id."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str):
        try:
            return str(UUID(value.strip()))
        except ValueError:
            return None
    return None


def _uuid_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        parsed = _as_uuid(item)
        if parsed is not None and parsed not in out:
            out.append(parsed)
    return out


def _invalid_id_strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [
        str(item).strip()
        for item in value
        if isinstance(item, str) and item.strip() and _as_uuid(item) is None
    ]


def _numbers(value: Any) -> list[int]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[int] = []
    for item in value:
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            number = item
        elif isinstance(item, str) and item.strip().isdigit():
            number = int(item.strip())
        else:
            continue
        if number > 0 and number not in out:
            out.append(number)
    return out


def _citation_number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _page_value(value: Any) -> tuple[bool, Any]:
    if value is None:
        return True, None
    if isinstance(value, bool):
        return False, None
    if isinstance(value, int):
        return value > 0, value
    if isinstance(value, float):
        return value > 0 and value.is_integer(), int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return False, None
        try:
            number = int(text)
        except ValueError:
            # Page labels such as "iv" or "S12" are valid locators.
            return True, text
        return number > 0, number
    return False, None


def _timestamp_value(value: Any) -> tuple[bool, str | None]:
    if value is None:
        return True, None
    if isinstance(value, datetime):
        return True, value.isoformat()
    if not isinstance(value, str):
        return False, None
    text = value.strip()
    if not text:
        return False, None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False, None
    return True, parsed.isoformat()


def _section_value(value: Any) -> tuple[bool, str | None]:
    if value is None:
        return True, None
    if not isinstance(value, str) or not value.strip():
        return False, None
    return True, value.strip()


def _available(row: Mapping[str, Any], excerpt: str) -> bool:
    status = _clean(row.get("status") or row.get("availability") or row.get("state"), 80).casefold()
    if status in {"deleted", "unavailable", "unreachable", "removed", "gone"}:
        return False
    if row.get("available") is False or row.get("excerpt_available") is False:
        return False
    return bool(excerpt.strip())


def _document_like(row: Mapping[str, Any]) -> bool:
    for key in ("kind", "source_type", "type"):
        if _clean(row.get(key), 80).casefold() in _DOCUMENT_KINDS:
            return True
    metadata = row.get("metadata")
    if isinstance(metadata, Mapping):
        if _clean(metadata.get("kind") or metadata.get("source_type"), 80).casefold() in _DOCUMENT_KINDS:
            return True
        if metadata.get("attachment") is True or metadata.get("is_attachment") is True:
            return True
    if row.get("page_count") not in (None, 0, ""):
        return True
    return False


def _row_provenance(
    row: Mapping[str, Any], default_section: str | None
) -> tuple[Any, str | None, str | None, str, str, str | None]:
    metadata = row.get("metadata")
    meta = metadata if isinstance(metadata, Mapping) else {}
    page = row.get("page", row.get("page_number"))
    if "page" in row and row.get("page") is None and "page_number" not in row:
        page = None
    section = _text(row.get("section") or default_section).strip() or None
    timestamp = row.get("timestamp") or row.get("retrieved_at") or row.get("accessed_at")
    if timestamp is not None and not isinstance(timestamp, str):
        timestamp = str(timestamp)
    method = row.get("extraction_method") or row.get("method") or row.get("extractor")
    if not method:
        method = meta.get("extraction_method") or meta.get("method") or meta.get("extractor")
    method_text = _clean(method, 120) or "unknown"
    document = _clean(row.get("title") or row.get("document") or row.get("url") or "unavailable", 300)
    url = row.get("url")
    url_text = str(url) if url is not None else None
    return page, section, timestamp, method_text, document, url_text


def _locator_issues(
    record: _SourceRecord | _EvidenceRecord, *, require_page: bool
) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    page_ok, _ = _page_value(record.page)
    if not page_ok:
        issues.append(("invalid_page", "page locator is present but not a positive page number"))
    section_ok, _ = _section_value(record.section)
    if not section_ok:
        issues.append(("invalid_section", "section locator is present but empty or not a string"))
    timestamp_ok, _ = _timestamp_value(record.timestamp)
    if not timestamp_ok:
        issues.append(("invalid_timestamp", "timestamp locator is present but not a valid ISO-8601 timestamp"))
    if require_page and record.page is None:
        issues.append(("missing_page", "document-like source has no page locator"))
    return issues


@dataclass(frozen=True)
class _SourceRecord:
    source_id: str
    document: str
    url: str | None
    page: Any = None
    section: str | None = None
    timestamp: str | None = None
    extraction_method: str = "unknown"
    available: bool = True
    evidence_ids: tuple[str, ...] = ()
    document_like: bool = False


@dataclass(frozen=True)
class _EvidenceRecord:
    evidence_id: str
    source_id: str
    document: str
    url: str | None
    page: Any = None
    section: str | None = None
    timestamp: str | None = None
    extraction_method: str = "unknown"
    excerpt: str = ""
    available: bool = True
    document_like: bool = False


@dataclass
class _Index:
    sources: dict[str, _SourceRecord]
    evidence: dict[str, _EvidenceRecord]
    run_sources: set[str]
    run_evidence: set[str]
    citations: dict[int, Mapping[str, Any]]
    citation_sources: dict[int, str | None]


def _build_index(state: ResearchState, report: Mapping[str, Any]) -> _Index:  # noqa: C901 - independent lookup branches
    run_sources = {str(item) for item in state.consulted_sources if isinstance(item, UUID)}
    run_evidence = {str(item) for item in state.gathered_evidence if isinstance(item, UUID)}
    sources: dict[str, _SourceRecord] = {}
    evidence: dict[str, _EvidenceRecord] = {}

    findings = state.metadata.get("live_findings") if isinstance(state.metadata, Mapping) else None
    for finding in findings if isinstance(findings, list) else []:
        if not isinstance(finding, Mapping):
            continue
        finding_section = _text(finding.get("section")).strip() or None
        for row in _rows(finding.get("sources")):
            sid = _as_uuid(row.get("source_id"))
            if sid is None:
                continue
            # live_findings are provenance, not run membership: the authoritative
            # sets are consulted_sources/gathered_evidence. A finding that lists
            # an id the run never gathered is a broken chain, not an implicit add.
            eids = _uuid_list(row.get("evidence_ids")) + _uuid_list(row.get("evidence_id"))
            excerpt = _text(row.get("excerpt") or row.get("text"))
            available = _available(row, excerpt)
            page, section, timestamp, method, document, url = _row_provenance(row, finding_section)
            doc_like = _document_like(row)
            existing = sources.get(sid)
            if existing is None:
                sources[sid] = _SourceRecord(
                    sid, document, url, page, section, timestamp, method, available, tuple(eids), doc_like
                )
            else:
                sources[sid] = _SourceRecord(
                    sid,
                    existing.document if existing.document != "unavailable" else document,
                    existing.url or url,
                    existing.page if existing.page is not None else page,
                    existing.section or section,
                    existing.timestamp or timestamp,
                    existing.extraction_method if existing.extraction_method != "unknown" else method,
                    existing.available and available,
                    tuple(dict.fromkeys((*existing.evidence_ids, *eids))),
                    existing.document_like or doc_like,
                )
            for eid in eids:
                evidence[eid] = _EvidenceRecord(
                    eid, sid, document, url, page, section, timestamp, method, excerpt, available, doc_like
                )

    # A citation row may fill in provenance for evidence ids the run already
    # knows about. It never creates a new run membership: an unknown id stays invalid.
    for row in _rows(report.get("citations")):
        explicit = _uuid_list(row.get("evidence_ids")) + _uuid_list(row.get("evidence_id"))
        if not explicit:
            continue
        sid = _as_uuid(row.get("source_id"))
        if sid is None or sid not in run_sources:
            continue
        known = [eid for eid in explicit if eid in run_evidence]
        if not known:
            continue
        excerpt = _text(row.get("excerpt") or row.get("text"))
        page, section, timestamp, method, document, url = _row_provenance(row, None)
        available = _available(row, excerpt)
        doc_like = _document_like(row)
        for eid in known:
            if eid not in evidence:
                evidence[eid] = _EvidenceRecord(
                    eid, sid, document, url, page, section, timestamp, method, excerpt, available, doc_like
                )
        existing = sources.get(sid)
        if existing is None:
            sources[sid] = _SourceRecord(
                sid, document, url, page, section, timestamp, method, available, tuple(known), doc_like
            )
        else:
            sources[sid] = _SourceRecord(
                sid,
                existing.document if existing.document != "unavailable" else document,
                existing.url or url,
                existing.page if existing.page is not None else page,
                existing.section or section,
                existing.timestamp or timestamp,
                existing.extraction_method if existing.extraction_method != "unknown" else method,
                existing.available and available,
                tuple(dict.fromkeys((*existing.evidence_ids, *known))),
                existing.document_like or doc_like,
            )

    citations: dict[int, Mapping[str, Any]] = {}
    citation_sources: dict[int, str | None] = {}
    for row in _rows(report.get("citations")):
        number = _citation_number(row.get("number"))
        if number is None or number in citations:
            continue
        citations[number] = row
        citation_sources[number] = _as_uuid(row.get("source_id"))

    return _Index(sources, evidence, run_sources, run_evidence, citations, citation_sources)


def _match_verification(  # noqa: C901 - exact and similarity fallback are both required
    index: _Index,
    rows: Sequence[Mapping[str, Any]],
    text: str,
    evidence_ids: Sequence[str],
) -> Mapping[str, Any] | None:
    """Find the H5 row for a claim without inventing a cross-claim match."""
    target = normalize_claim_text(text)
    if not target:
        return None
    exact = [row for row in rows if normalize_claim_text(_text(row.get("claim"))) == target]
    if exact:
        return exact[0]

    claim_sources = {
        index.evidence[eid].source_id for eid in evidence_ids if eid in index.evidence
    }
    if not claim_sources:
        return None
    target_words = set(re.findall(r"[a-z0-9]+", target))
    if not target_words:
        return None
    scored: list[tuple[float, str, Mapping[str, Any]]] = []
    for row in rows:
        cited = {
            index.citation_sources[number]
            for number in _numbers(row.get("citations"))
            if number in index.citation_sources
        }
        cited.discard(None)
        if not cited or not cited <= claim_sources:
            continue
        row_text = normalize_claim_text(_text(row.get("claim")))
        row_words = set(re.findall(r"[a-z0-9]+", row_text))
        if not row_words:
            continue
        union = target_words | row_words
        if not union:
            continue
        jaccard = len(target_words & row_words) / len(union)
        if jaccard >= 0.7:
            scored.append((jaccard, _text(row.get("claim")), row))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[0][2]


def _edge_assessment(text: str, record: _EvidenceRecord) -> tuple[str, float, str]:
    if not record.excerpt.strip():
        return "insufficient_evidence", 0.0, "no extractable source text"
    verdict, confidence, rationale = heuristic_verdict(text, [record.excerpt])
    if verdict == "supported":
        return "supporting", confidence, rationale
    if verdict == "partially_supported":
        return "partially_supported", confidence, rationale
    if verdict == "contradicted":
        return "opposing", confidence, rationale
    return "insufficient_evidence", confidence, rationale


def _new_issue(code: str, message: str, **extra: Any) -> dict[str, Any]:
    issue: dict[str, Any] = {"code": code, "message": message}
    issue.update(extra)
    return issue


def _validate_evidence_edge(
    text: str, eid: str, index: _Index, run_id: str | None
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    record = index.evidence.get(eid)
    edge_errors: list[dict[str, Any]] = []
    hard = False
    if eid not in index.run_evidence:
        edge_errors.append(
            _new_issue("evidence_not_in_run", "evidence id is not part of this research run", evidence_id=eid)
        )
        hard = True
    elif record is None:
        edge_errors.append(
            _new_issue(
                "evidence_record_missing",
                "evidence id has no source/excerpt provenance in the run",
                evidence_id=eid,
            )
        )
        hard = True
    else:
        if record.source_id not in index.run_sources:
            edge_errors.append(
                _new_issue(
                    "source_not_in_run",
                    "source id is not part of this research run",
                    evidence_id=eid,
                    source_id=record.source_id,
                )
            )
            hard = True
        if not record.available:
            edge_errors.append(
                _new_issue(
                    "source_unavailable",
                    "source is deleted, unavailable or has no extractable text",
                    evidence_id=eid,
                    source_id=record.source_id,
                )
            )
            hard = True
        for code, message in _locator_issues(record, require_page=record.document_like):
            edge_errors.append(
                _new_issue(code, message, evidence_id=eid, source_id=record.source_id)
            )
            if code in {"missing_page", "invalid_page", "invalid_section", "invalid_timestamp"}:
                hard = True

    relation, confidence, rationale = (
        _edge_assessment(text, record)
        if record is not None and record.available and record.excerpt.strip()
        else ("insufficient_evidence", 0.0, "no usable source text")
    )
    edge = {
        "evidence_id": eid,
        "source_id": record.source_id if record is not None else None,
        "document": record.document if record is not None else "unavailable",
        "page": record.page if record is not None else None,
        "section": record.section if record is not None else None,
        "timestamp": record.timestamp if record is not None else None,
        "extraction_method": record.extraction_method if record is not None else "unknown",
        "research_run": run_id,
        "url": record.url if record is not None else None,
        "available": bool(record is not None and record.available),
        "relation": relation,
        "verdict": relation,
        "confidence": round(float(confidence), 2),
        "rationale": rationale,
        "reasons": [f"{item['code']}: {item['message']}" for item in edge_errors],
    }
    return edge, edge_errors, hard


def _check_verification_link(
    verification: Mapping[str, Any] | None,
    evidence_ids: Sequence[str],
    index: _Index,
    claim_id_value: str | None,
) -> tuple[list[int], list[dict[str, Any]], bool]:
    citation_numbers = _numbers(verification.get("citations")) if verification is not None else []
    errors: list[dict[str, Any]] = []
    hard = False
    if verification is None:
        return citation_numbers, errors, hard
    if not citation_numbers:
        errors.append(
            _new_issue("claim_without_citation", "verification row has no citation numbers", claim_id=claim_id_value)
        )
        hard = True
    for number in citation_numbers:
        citation = index.citations.get(number)
        if citation is None:
            errors.append(
                _new_issue(
                    "citation_missing",
                    f"citation [{number}] has no matching report citation",
                    claim_id=claim_id_value,
                    citation_number=number,
                )
            )
            hard = True
            continue
        cited_source = index.citation_sources.get(number)
        if cited_source is None:
            errors.append(
                _new_issue(
                    "citation_without_source",
                    f"citation [{number}] has no source id",
                    claim_id=claim_id_value,
                    citation_number=number,
                )
            )
            hard = True
            continue
        if evidence_ids:
            claim_sources = {index.evidence[eid].source_id for eid in evidence_ids if eid in index.evidence}
            if cited_source not in claim_sources:
                errors.append(
                    _new_issue(
                        "source_mismatch",
                        f"citation [{number}] points to {cited_source}, which is not in the claim's evidence chain",
                        claim_id=claim_id_value,
                        citation_number=number,
                        source_id=cited_source,
                    )
                )
                hard = True
    claim_sources = {index.evidence[eid].source_id for eid in evidence_ids if eid in index.evidence}
    cited_sources = {
        index.citation_sources[number]
        for number in citation_numbers
        if number in index.citation_sources
    }
    if claim_sources and citation_numbers and not claim_sources <= cited_sources:
        missing = sorted(claim_sources - cited_sources)
        errors.append(
            _new_issue(
                "evidence_not_cited",
                "claim evidence source(s) "
                + ", ".join(missing[:3])
                + (" ..." if len(missing) > 3 else "")
                + " are not cited by the H5 verification row",
                claim_id=claim_id_value,
                source_id=missing[0],
            )
        )
        hard = True
    return citation_numbers, errors, hard


def _validate_claim(  # noqa: C901 - one branch per validation failure mode
    row: Mapping[str, Any],
    index: _Index,
    verification_rows: Sequence[Mapping[str, Any]],
    run_id: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    text = _text(row.get("text"))
    section = _text(row.get("section")).strip() or None
    claim_id_value = _as_uuid(row.get("id"))
    if claim_id_value is None and text:
        claim_id_value = str(claim_id(run_id or "", text, section or ""))
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    hard = False
    opposing = False
    partial = False
    insufficient = False
    evidence_ids = _uuid_list(row.get("evidence_ids"))
    raw_evidence = row.get("evidence_ids")
    for value in _invalid_id_strings(raw_evidence):
        errors.append(
            _new_issue("invalid_evidence_id", f"evidence id {value} is not a UUID", evidence_id=value)
        )
        hard = True
    if not evidence_ids and (not isinstance(raw_evidence, list) or not raw_evidence):
        errors.append(_new_issue("claim_without_evidence", "claim has no evidence id"))
        hard = True

    for eid in evidence_ids:
        edge, edge_errors, edge_hard = _validate_evidence_edge(text, eid, index, run_id)
        edges.append(edge)
        errors.extend(edge_errors)
        hard = hard or edge_hard
        relation = str(edge["relation"])
        if relation == "opposing":
            opposing = True
        elif relation == "partially_supported":
            partial = True
        elif relation == "insufficient_evidence":
            insufficient = True

    verification = _match_verification(index, verification_rows, text, evidence_ids)
    citation_numbers, link_errors, link_hard = _check_verification_link(
        verification, evidence_ids, index, claim_id_value
    )
    errors.extend(link_errors)
    hard = hard or link_hard
    if verification is None:
        warnings.append(
            _new_issue(
                "verification_not_found",
                "no H5 verification row matches this claim; status is NEEDS_REVIEW, never SUPPORTED",
                claim_id=claim_id_value,
            )
        )

    verdict = _text(verification.get("verdict")).casefold() if verification is not None else ""
    method = _text(verification.get("method")).casefold() if verification is not None else ""
    verified_flag = verification.get("verified") if verification is not None else None
    if hard:
        status = STATUS_UNSUPPORTED
    elif opposing or verdict == "contradicted":
        status = STATUS_CONFLICTING
    elif verification is None:
        # No usable H5 row: the edge heuristic may show partial or opposing
        # text, but it cannot promote or downgrade a claim to a verified state.
        status = STATUS_NEEDS_REVIEW
    elif verdict in {"unsupported", "no_evidence", "unverified"}:
        status = STATUS_UNSUPPORTED
    elif partial or insufficient or verdict == "partially_supported":
        status = STATUS_PARTIALLY_SUPPORTED
    elif verdict == "supported" and method.startswith("llm:") and verified_flag is True:
        status = STATUS_SUPPORTED
    elif verdict == "supported":
        status = STATUS_NEEDS_REVIEW
        if method.startswith("llm:"):
            warnings.append(
                _new_issue(
                    "unverified_verdict",
                    "supported verdict lacks verified=true; an LLM verdict must explicitly verify the claim",
                    claim_id=claim_id_value,
                )
            )
        else:
            warnings.append(
                _new_issue(
                    "heuristic_verdict",
                    "verification is heuristic-only; a supported heuristic verdict is NEEDS_REVIEW, never SUPPORTED",
                    claim_id=claim_id_value,
                )
            )
    else:
        status = STATUS_NEEDS_REVIEW
        if not any(warning["code"] == "verification_not_found" for warning in warnings):
            warnings.append(
                _new_issue(
                    "verification_missing",
                    "no usable verification verdict for this claim",
                    claim_id=claim_id_value,
                )
            )

    reasons = [f"{item['code']}: {item['message']}" for item in errors]
    reasons.extend(f"warning: {item['code']}: {item['message']}" for item in warnings)
    claim = {
        "claim_id": claim_id_value,
        "claim_text": text,
        "section": section,
        "status": status,
        "evidence": edges,
        "errors": errors,
        "warnings": warnings,
        "reasons": reasons,
    }
    return claim, errors, warnings


def _citation_issues(  # noqa: C901 - each evidence/reference failure is explicit
    resolved_source: str | None,
    resolved: list[str],
    index: _Index,
) -> tuple[list[dict[str, Any]], _SourceRecord | None, _EvidenceRecord | None]:
    issues: list[dict[str, Any]] = []
    if resolved_source is None:
        issues.append(_new_issue("citation_without_source", "citation has no source id or resolvable evidence source"))
    elif resolved_source not in index.run_sources:
        issues.append(
            _new_issue(
                "source_not_in_run",
                "source id is not part of this research run",
                source_id=resolved_source,
            )
        )
    source_record = index.sources.get(resolved_source) if resolved_source is not None else None
    if resolved_source is not None and source_record is None:
        issues.append(
            _new_issue(
                "source_record_missing",
                "source id has no provenance record in the run",
                source_id=resolved_source,
            )
        )
    if not resolved:
        issues.append(_new_issue("missing_evidence", "citation has no resolvable evidence id"))

    for eid in resolved:
        if eid not in index.run_evidence:
            issues.append(
                _new_issue(
                    "evidence_not_in_run",
                    "evidence id is not part of this research run",
                    evidence_id=eid,
                )
            )
            continue
        record = index.evidence.get(eid)
        if record is None:
            issues.append(
                _new_issue(
                    "evidence_record_missing",
                    "evidence id has no source/excerpt provenance in the run",
                    evidence_id=eid,
                )
            )
            continue
        if resolved_source is not None and record.source_id != resolved_source:
            issues.append(
                _new_issue(
                    "source_mismatch",
                    f"evidence {eid} belongs to {record.source_id}, not citation source {resolved_source}",
                    evidence_id=eid,
                    source_id=record.source_id,
                )
            )
        if not record.available:
            issues.append(
                _new_issue(
                    "source_unavailable",
                    "source is deleted, unavailable or has no extractable text",
                    evidence_id=eid,
                    source_id=record.source_id,
                )
            )
        for code, message in _locator_issues(record, require_page=record.document_like):
            issues.append(_new_issue(code, message, evidence_id=eid, source_id=record.source_id))

    primary = next((index.evidence[eid] for eid in resolved if eid in index.evidence), None)
    return issues, source_record, primary


def _validate_citations(  # noqa: C901 - citation-level and claim-level checks are independent
    index: _Index, run_id: str | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    outputs: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for number in sorted(index.citations):
        row = index.citations[number]
        declared_source = index.citation_sources.get(number)
        explicit = _uuid_list(row.get("evidence_ids")) + _uuid_list(row.get("evidence_id"))
        resolved = list(explicit)
        if declared_source is not None:
            source_record = index.sources.get(declared_source)
            if source_record is not None:
                for eid in source_record.evidence_ids:
                    if eid not in resolved:
                        resolved.append(eid)
        resolved_source = declared_source
        if resolved_source is None and resolved:
            source_ids = {index.evidence[eid].source_id for eid in resolved if eid in index.evidence}
            if len(source_ids) == 1:
                resolved_source = next(iter(source_ids))
            elif len(source_ids) > 1:
                errors.append(
                    _new_issue(
                        "source_ambiguous",
                        f"citation [{number}] has evidence ids from multiple sources and no source_id",
                        citation_number=number,
                    )
                )
        issues, source_record, primary = _citation_issues(resolved_source, resolved, index)
        for value in _invalid_id_strings(row.get("evidence_ids")) + _invalid_id_strings(row.get("evidence_id")):
            issues.append(
                _new_issue("invalid_evidence_id", f"evidence id {value} is not a UUID", evidence_id=value)
            )

        # De-duplicate identical codes while preserving the first message.
        unique: dict[tuple[str, str | None, str | None], dict[str, Any]] = {}
        for issue in issues:
            key = (str(issue["code"]), issue.get("evidence_id"), issue.get("source_id"))
            unique.setdefault(key, issue)
        unique_issues = list(unique.values())
        status = "valid" if not unique_issues else "invalid"
        document = (
            primary.document
            if primary is not None
            else (source_record.document if source_record is not None else "unavailable")
        )
        outputs.append(
            {
                "number": number,
                "document": document,
                "source_id": resolved_source,
                "evidence_id": resolved[0] if resolved else None,
                "evidence_ids": resolved,
                "page": primary.page if primary is not None else (source_record.page if source_record is not None else None),
                "section": primary.section if primary is not None else (source_record.section if source_record is not None else None),
                "timestamp": primary.timestamp if primary is not None else (source_record.timestamp if source_record is not None else None),
                "extraction_method": (
                    primary.extraction_method
                    if primary is not None
                    else (source_record.extraction_method if source_record is not None else "unknown")
                ),
                "research_run": run_id,
                "url": primary.url if primary is not None else (source_record.url if source_record is not None else None),
                "status": status,
                "reasons": [f"{item['code']}: {item['message']}" for item in unique_issues],
            }
        )
        for issue in unique_issues:
            errors.append(
                _new_issue(
                    str(issue["code"]),
                    str(issue["message"]),
                    citation_number=number,
                    evidence_id=issue.get("evidence_id"),
                    source_id=issue.get("source_id"),
                )
            )
    return outputs, errors


def _contradiction_count(report: Mapping[str, Any]) -> int:
    advisory = _mapping(report.get("contradiction_advisory"))
    if advisory is not None:
        return len(_rows(advisory.get("items")))
    live = report.get("contradictions")
    return len(live) if isinstance(live, list) else 0


def _cap(items: Sequence[Mapping[str, Any]], limit: int) -> tuple[list[dict[str, Any]], bool]:
    rows = [dict(item) for item in items[:limit]]
    return rows, len(items) > limit


def _dedupe_issues(issues: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Remove the same defect reported once by a claim and once by its citation."""
    seen: set[tuple[Any, ...]] = set()
    out: list[dict[str, Any]] = []
    for issue in issues:
        code = issue.get("code")
        if code in _SOURCE_LEVEL_CODES:
            # A source/evidence defect is one defect no matter how many
            # citations point at it; the citation check would otherwise
            # duplicate every claim-level finding.
            key: tuple[Any, ...] = (code, issue.get("evidence_id"), issue.get("source_id"))
        else:
            key = (
                code,
                issue.get("claim_id"),
                issue.get("citation_number"),
                issue.get("evidence_id"),
                issue.get("source_id"),
            )
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(issue))
    return out


def _is_demo_report(report: Mapping[str, Any]) -> bool:
    """True for an explicitly synthetic report with no claim records.

    The deterministic agent labels offline/demo reports with ``synthetic=True``
    and prepends the DEMO banner. Such a report has no claim records to gate and
    is not a real publication; a synthetic report that does carry claims still
    goes through the full validation path. An empty synthetic report is not a
    demo publication either: it must fail as an empty report.
    """
    if _rows(report.get("claims")):
        return False
    if not _text(report.get("content")).strip():
        return False
    if report.get("synthetic") is True:
        return True
    return _text(report.get("content")).startswith(f"**{DEMO_BANNER}**")


def _demo_publication_gate(mode: str) -> dict[str, Any]:
    """Gate result for an explicitly synthetic report with no claim records."""
    if mode == MODE_DRAFT:
        status = PUBLICATION_DRAFT
        verified = False
    else:
        status = PUBLICATION_VERIFIED
        verified = True
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "mode": mode,
        "status": status,
        "verified": verified,
        "skipped": True,
        "reason": "demo_synthetic_report",
        "policy": {
            "default_mode": MODE_VERIFIED,
            "verified_requires": {
                "all_claims_status": STATUS_SUPPORTED,
                "all_citations_status": "valid",
                "no_validation_errors": True,
                "no_contradictions": True,
            },
            "on_failure": "block" if mode == MODE_VERIFIED else "draft_labelled",
            "draft_never_verified": True,
        },
        "counts": {
            "claims_total": 0,
            "claims_supported": 0,
            "claims_partially_supported": 0,
            "claims_unsupported": 0,
            "claims_conflicting": 0,
            "claims_needs_review": 0,
            "citations_total": 0,
            "citations_valid": 0,
            "citations_invalid": 0,
            "contradictions": 0,
            "errors": 0,
            "warnings": 1,
        },
        "claims": [],
        "citations": [],
        "contradiction_count": 0,
        "errors": [],
        "warnings": [_new_issue("demo_synthetic_report", "synthetic demo report; publication gate skipped")],
        "truncated": False,
    }


def build_publication_gate(
    report: Mapping[str, Any], state: ResearchState, *, mode: str = MODE_VERIFIED
) -> dict[str, Any]:
    """Validate every claim and citation and return the additive publication object."""
    if mode not in (MODE_VERIFIED, MODE_DRAFT):
        mode = MODE_VERIFIED
    report = report if isinstance(report, Mapping) else {}
    if report.get("partial") is True:
        reason = _text(report.get("partial_reason")) or "partial report"
        return {
            "schema_version": SCHEMA_VERSION,
            "task": TASK_ID,
            "mode": mode,
            "status": PUBLICATION_BLOCKED,
            "verified": False,
            "policy": {
                "default_mode": MODE_VERIFIED,
                "verified_requires": {
                    "all_claims_status": STATUS_SUPPORTED,
                    "all_citations_status": "valid",
                    "no_validation_errors": True,
                    "no_contradictions": True,
                    "complete_report": True,
                },
                "on_failure": "block",
                "draft_never_verified": True,
            },
            "counts": {"claims_total": 0, "claims_supported": 0, "claims_partially_supported": 0,
                       "claims_unsupported": 0, "claims_conflicting": 0, "claims_needs_review": 0,
                       "citations_total": 0, "citations_valid": 0, "citations_invalid": 0,
                       "contradictions": 0, "errors": 1, "warnings": 0},
            "claims": [], "citations": [], "contradiction_count": 0,
            "errors": [_new_issue("partial_report", f"partial report cannot be published: {reason}")],
            "warnings": [], "truncated": False,
        }
    if _is_demo_report(report) and not _rows(report.get("claims")):
        return _demo_publication_gate(mode)
    run_id = str(state.id)
    index = _build_index(state, report)
    verification_block = _mapping(report.get("verification"))
    verification_rows = _rows(verification_block.get("claims")) if verification_block is not None else []

    claim_rows = _rows(report.get("claims"))[:MAX_CLAIMS]
    citation_outputs, citation_errors = _validate_citations(index, run_id)

    claims: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = list(citation_errors)
    warnings: list[dict[str, Any]] = []
    for row in claim_rows:
        claim, claim_errors, claim_warnings = _validate_claim(row, index, verification_rows, run_id)
        claims.append(claim)
        errors.extend(claim_errors)
        warnings.extend(claim_warnings)

    if not claim_rows:
        has_evidence = bool(index.sources) or bool(index.evidence)
        offline_report = not citation_outputs and not has_evidence and bool(_text(report.get("content")).strip())
        if offline_report:
            # An offline/no-research report has no claim records and no
            # evidence at all. There is nothing to gate; mark it verified
            # with an explicit warning instead of inventing a failure.
            warnings.append(
                _new_issue(
                    "no_claim_records",
                    "report has no claim records and no in-run evidence; nothing to gate",
                )
            )
        else:
            errors.append(
                _new_issue(
                    "empty_report" if not _text(report.get("content")).strip() else "no_claim_records",
                    "report contains no claim records; nothing can be verified",
                )
            )

    # Keep the published object bounded while preserving counts.
    errors = _dedupe_issues(errors)
    warnings = _dedupe_issues(warnings)
    errors, errors_truncated = _cap(errors, MAX_ISSUES)
    warnings, warnings_truncated = _cap(warnings, MAX_ISSUES)
    claim_outputs, claims_truncated = _cap(claims, MAX_CLAIMS)
    citation_outputs, citations_truncated = _cap(citation_outputs, MAX_CITATIONS)
    truncated = errors_truncated or warnings_truncated or claims_truncated or citations_truncated

    counts = {
        status: sum(1 for claim in claim_outputs if claim["status"] == status) for status in STATUS_VALUES
    }
    citation_valid = sum(1 for item in citation_outputs if item["status"] == "valid")
    contradiction_count = _contradiction_count(report)
    invalid_citations = len(citation_outputs) - citation_valid
    non_supported = any(claim["status"] != STATUS_SUPPORTED for claim in claim_outputs)
    hard_errors = bool(errors) or invalid_citations > 0
    if mode == MODE_DRAFT:
        status = PUBLICATION_DRAFT
        verified = False
    elif hard_errors or non_supported or contradiction_count > 0:
        status = PUBLICATION_BLOCKED
        verified = False
    else:
        status = PUBLICATION_VERIFIED
        verified = True

    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "mode": mode,
        "status": status,
        "verified": verified,
        "policy": {
            "default_mode": MODE_VERIFIED,
            "verified_requires": {
                "all_claims_status": STATUS_SUPPORTED,
                "all_citations_status": "valid",
                "no_validation_errors": True,
                "no_contradictions": True,
            },
            "on_failure": "block" if mode == MODE_VERIFIED else "draft_labelled",
            "draft_never_verified": True,
        },
        "counts": {
            "claims_total": len(claim_outputs),
            "claims_supported": counts[STATUS_SUPPORTED],
            "claims_partially_supported": counts[STATUS_PARTIALLY_SUPPORTED],
            "claims_unsupported": counts[STATUS_UNSUPPORTED],
            "claims_conflicting": counts[STATUS_CONFLICTING],
            "claims_needs_review": counts[STATUS_NEEDS_REVIEW],
            "citations_total": len(citation_outputs),
            "citations_valid": citation_valid,
            "citations_invalid": invalid_citations,
            "contradictions": contradiction_count,
            "errors": len(errors),
            "warnings": len(warnings),
        },
        "claims": claim_outputs,
        "citations": citation_outputs,
        "contradiction_count": contradiction_count,
        "errors": errors,
        "warnings": warnings,
        "truncated": truncated,
    }


def _publication_notice(gate: Mapping[str, Any]) -> str:
    status = _text(gate.get("status")) or PUBLICATION_BLOCKED
    counts = _mapping(gate.get("counts")) or {}
    if status == PUBLICATION_VERIFIED:
        headline = "**Status: verified — all claims SUPPORTED and all citations valid.**"
    elif status == PUBLICATION_DRAFT:
        headline = "**Status: draft — evidence-gated, but this report is NOT verified.**"
    else:
        headline = "**Status: blocked — this report is NOT verified.**"
    lines = [
        "## Evidence Publication Gate",
        "",
        headline,
        "",
        (
            f"Claims: {counts.get('claims_supported', 0)} supported, "
            f"{counts.get('claims_partially_supported', 0)} partially supported, "
            f"{counts.get('claims_unsupported', 0)} unsupported, "
            f"{counts.get('claims_conflicting', 0)} conflicting, "
            f"{counts.get('claims_needs_review', 0)} needs review. "
            f"Citations: {counts.get('citations_valid', 0)} valid, "
            f"{counts.get('citations_invalid', 0)} invalid. "
            f"Contradictions: {counts.get('contradictions', 0)}."
        ),
        "",
    ]
    issues = list(gate.get("errors") or [])
    warnings = list(gate.get("warnings") or [])
    rendered: list[str] = []
    for issue in issues[:MAX_RENDER_ISSUES]:
        claim_id = _text(issue.get("claim_id"))
        citation_number = issue.get("citation_number")
        locator = f" [{citation_number}]" if citation_number is not None else ""
        if claim_id:
            locator += f" ({str(claim_id)[:8]})"
        rendered.append(f"- {issue.get('code')}{locator}: {issue.get('message')}")
    if not rendered:
        for warning in warnings[:MAX_RENDER_ISSUES]:
            rendered.append(f"- warning: {warning.get('code')}: {warning.get('message')}")
    if rendered:
        lines.extend(rendered)
    remaining = len(issues) - min(len(issues), MAX_RENDER_ISSUES)
    if remaining > 0:
        lines.append(f"- … and {remaining} more issue(s).")
    if status != PUBLICATION_VERIFIED:
        lines.extend(
            [
                "",
                "This report must not be presented as verified. Full details: `report[\"publication\"]`.",
            ]
        )
    return "\n".join(lines)


def _insert_section(report: dict[str, Any], section: str) -> None:
    content = str(report.get("content") or "")
    marker = "\n\n## Sources\n"
    if marker in content:
        head, tail = content.split(marker, 1)
        report["content"] = f"{head}\n\n{section}{marker}{tail}"
    else:
        report["content"] = f"{content}\n\n{section}" if content else section


def apply_publication_gate(
    report: dict[str, Any], state: ResearchState, *, mode: str = MODE_VERIFIED
) -> dict[str, Any]:
    """Attach the gate to a report and return the publication object.

    The report mapping is mutated in place (the existing report-building pattern).
    A verified report keeps its content byte-for-byte unchanged. A blocked or
    draft-labelled report also receives a visible notice so the block cannot be
    missed. A gate that cannot run still leaves the report explicitly unverified;
    it never returns a verified report on error.
    """
    gate = build_publication_gate(report, state, mode=mode)
    report["publication"] = gate
    report["publication_status"] = gate["status"]
    report["verified"] = gate["verified"]
    if gate["status"] != PUBLICATION_VERIFIED:
        _insert_section(report, _publication_notice(gate))
    return gate
