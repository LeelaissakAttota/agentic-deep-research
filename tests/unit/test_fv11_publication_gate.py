"""FV-11: publication gate tests for the claim -> evidence -> source chain.

These are pure unit tests (no database, no network). They cover the required
cases: valid support, missing citation, invalid/cross-run evidence, wrong
source, missing/invalid locators, conflicts, deleted sources, partial evidence,
empty reports, publication-time failures and determinism.
"""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import publication_gate as gate_module
from deep_research.verification.publication_gate import (
    apply_publication_gate,
    build_publication_gate,
)

RUN = uuid4()
SID = uuid4()
SID2 = uuid4()
EID = uuid4()
EID2 = uuid4()
TIMESTAMP = "2026-01-15T10:30:00+00:00"
TEXT = "Lithium battery recycling recovers valuable cathode materials efficiently."
SUPPORT = "Lithium battery recycling recovers valuable cathode materials efficiently at scale."
OPPOSE = "Lithium battery recycling did not recover valuable cathode materials efficiently."
PARTIAL = "Lithium battery recovery is important for cathode materials."


def _row(
    sid: object,
    eid: object,
    excerpt: str,
    *,
    page: object = 1,
    timestamp: object = TIMESTAMP,
    available: bool = True,
    kind: str | None = None,
    extraction: str = "pdf_text_extraction",
    **extra: object,
) -> dict[str, object]:
    row: dict[str, object] = {
        "source_id": str(sid),
        "url": "https://example.org/1",
        "title": "Study",
        "excerpt": excerpt,
        "evidence_ids": [str(eid)],
        "page": page,
        "section": "Findings",
        "retrieved_at": timestamp,
        "extraction_method": extraction,
    }
    if not available:
        row["available"] = False
    if kind is not None:
        row["kind"] = kind
    row.update(extra)
    return row


def _state(
    rows: list[dict[str, object]],
    evidence: list[object],
    sources: list[object],
) -> ResearchState:
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [item for item in evidence if isinstance(item, UUID)]
    state.consulted_sources = [item for item in sources if isinstance(item, UUID)]
    state.metadata["live_findings"] = [{"section": "Findings", "sources": rows}]
    return state


def _citation(number: int, sid: object, excerpt: str, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "number": number,
        "source_id": str(sid),
        "url": "https://example.org/1",
        "title": "Study",
        "excerpt": excerpt,
    }
    row.update(overrides)
    return row


def _claim(text: str, evidence_ids: list[object], *, section: str = "Findings") -> dict[str, object]:
    return {
        "id": str(claim_id(RUN, text, section)),
        "text": text,
        "evidence_ids": [str(item) for item in evidence_ids],
        "section": section,
        "confidence": 0.9,
    }


def _report(
    text: str,
    evidence_ids: list[object],
    citations: list[dict[str, object]],
    verification: list[dict[str, object]],
    *,
    content: str | None = None,
) -> dict[str, object]:
    return {
        "content": content or f"## Findings\n\n{text} [1].\n\n## Sources\n\n[1] Study",
        "claims": [_claim(text, evidence_ids)],
        "citations": citations,
        "verification": {"claims": verification},
    }


def _vrow(
    text: str,
    citations: list[int],
    verdict: str,
    *,
    method: str = "llm:test",
    verified: bool | None = True,
) -> dict[str, object]:
    row: dict[str, object] = {
        "claim": text,
        "citations": citations,
        "verdict": verdict,
        "method": method,
    }
    if verified is not None:
        row["verified"] = verified
    return row


def _valid_state() -> ResearchState:
    return _state(
        [_row(SID, EID, SUPPORT)],
        [EID],
        [SID],
    )


def _valid_report() -> dict[str, object]:
    return _report(TEXT, [EID], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [1], "supported")])


def _codes(gate: dict[str, object]) -> set[str]:
    return {str(item["code"]) for item in gate["errors"]}


# --- 1. valid supported claim ------------------------------------------------


def test_valid_supported_claim_passes_and_is_traceable() -> None:
    state = _valid_state()
    gate = build_publication_gate(_valid_report(), state)

    assert gate["status"] == "verified"
    assert gate["verified"] is True
    assert gate["claims"][0]["status"] == "SUPPORTED"
    citation = gate["citations"][0]
    assert citation["status"] == "valid"
    assert citation["document"] == "Study"
    assert citation["source_id"] == str(SID)
    assert citation["evidence_id"] == str(EID)
    assert citation["evidence_ids"] == [str(EID)]
    assert citation["page"] == 1
    assert citation["section"] == "Findings"
    assert citation["timestamp"] == TIMESTAMP
    assert citation["extraction_method"] == "pdf_text_extraction"
    assert citation["research_run"] == str(RUN)


def test_apply_publication_gate_marks_a_verified_report() -> None:
    state = _valid_state()
    report = _valid_report()
    before = str(report["content"])
    gate = apply_publication_gate(report, state)  # type: ignore[arg-type]

    assert gate["verified"] is True
    assert report["verified"] is True
    assert report["publication_status"] == "verified"
    assert str(report["content"]) == before
    assert "## Evidence Publication Gate" not in str(report["content"])


def test_blocked_report_gets_visible_notice() -> None:
    state = _valid_state()
    report = _report(TEXT, ["not-a-uuid"], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [1], "supported")])
    gate = apply_publication_gate(report, state)  # type: ignore[arg-type]

    assert gate["status"] == "blocked"
    assert "## Evidence Publication Gate" in str(report["content"])
    assert "must not be presented as verified" in str(report["content"])


# --- 2. missing citation ------------------------------------------------------


def test_missing_citation_blocks_and_is_unsupported() -> None:
    state = _valid_state()
    report = _report(TEXT, [EID], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [99], "supported")])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["verified"] is False
    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "citation_missing" in _codes(gate)


# --- 3. invalid / cross-run evidence ------------------------------------------


def test_invalid_evidence_id_is_blocked() -> None:
    state = _valid_state()
    report = _report(TEXT, ["not-a-uuid"], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [1], "supported")])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "invalid_evidence_id" in _codes(gate)


def test_cross_run_evidence_is_blocked() -> None:
    state = _valid_state()
    other_evidence = uuid4()
    report = _report(TEXT, [other_evidence], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [1], "supported")])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "evidence_not_in_run" in _codes(gate)


def test_cross_run_source_is_blocked() -> None:
    state = _valid_state()
    other_source = uuid4()
    report = _report(
        TEXT,
        [EID],
        [_citation(1, other_source, SUPPORT)],
        [_vrow(TEXT, [1], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert "source_not_in_run" in _codes(gate)


def test_wrong_source_is_blocked() -> None:
    state = _state(
        [_row(SID, EID, SUPPORT), _row(SID2, EID2, SUPPORT)],
        [EID, EID2],
        [SID, SID2],
    )
    report = _report(
        TEXT,
        [EID],
        [_citation(1, SID2, SUPPORT)],
        [_vrow(TEXT, [1], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "source_mismatch" in _codes(gate)


def test_citation_without_evidence_is_blocked() -> None:
    state = _state(
        [{"source_id": str(SID), "url": "https://example.org/1", "title": "Study"}],
        [EID],
        [SID],
    )
    report = _report(TEXT, [EID], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [1], "supported")])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert "missing_evidence" in _codes(gate)


def test_invalid_citation_evidence_id_is_blocked() -> None:
    state = _valid_state()
    citation = _citation(1, SID, SUPPORT)
    citation["evidence_ids"] = ["not-a-uuid"]
    report = _report(TEXT, [EID], [citation], [_vrow(TEXT, [1], "supported")])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert "invalid_evidence_id" in _codes(gate)


# --- 4. locators --------------------------------------------------------------


@pytest.mark.parametrize(
    ("row_overrides", "citation_overrides", "expected_code"),
    [
        ({"page": None, "kind": "attachment"}, {"page": None, "kind": "attachment"}, "missing_page"),
        ({"page": 0}, {"page": 0}, "invalid_page"),
        ({"retrieved_at": "not-a-date"}, {}, "invalid_timestamp"),
    ],
)
def test_invalid_locators_are_blocked(
    row_overrides: dict[str, object],
    citation_overrides: dict[str, object],
    expected_code: str,
) -> None:
    state = _state([_row(SID, EID, SUPPORT, **row_overrides)], [EID], [SID])
    report = _report(
        TEXT,
        [EID],
        [_citation(1, SID, SUPPORT, **citation_overrides)],
        [_vrow(TEXT, [1], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert expected_code in _codes(gate)


# --- 5. conflict / deletion / partial -----------------------------------------


def test_conflicting_evidence_is_conflicting() -> None:
    state = _state(
        [_row(SID, EID, SUPPORT), _row(SID, EID2, OPPOSE)],
        [EID, EID2],
        [SID],
    )
    report = _report(
        TEXT,
        [EID, EID2],
        [_citation(1, SID, SUPPORT), _citation(2, SID, OPPOSE)],
        [_vrow(TEXT, [1, 2], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "CONFLICTING"
    assert gate["counts"]["claims_conflicting"] == 1


def test_deleted_source_is_unsupported_and_explicit() -> None:
    state = _state([_row(SID, EID, "", available=False)], [EID], [SID])
    report = _report(TEXT, [EID], [_citation(1, SID, "")], [_vrow(TEXT, [1], "supported")])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "source_unavailable" in _codes(gate)


def test_partial_evidence_is_partially_supported() -> None:
    state = _state(
        [_row(SID, EID, SUPPORT), _row(SID, EID2, PARTIAL)],
        [EID, EID2],
        [SID],
    )
    report = _report(
        TEXT,
        [EID, EID2],
        [_citation(1, SID, SUPPORT), _citation(2, SID, PARTIAL)],
        [_vrow(TEXT, [1, 2], "partially_supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "PARTIALLY_SUPPORTED"


# --- 6. empty / unverified inputs ---------------------------------------------


def test_empty_report_is_blocked() -> None:
    state = _state([], [], [])
    gate = build_publication_gate(
        {"content": "", "claims": [], "citations": [], "verification": {"claims": []}},
        state,
    )

    assert gate["status"] == "blocked"
    assert gate["verified"] is False
    assert "empty_report" in _codes(gate)


def test_content_without_claim_records_is_blocked() -> None:
    state = _state([], [], [])
    report = {
        "content": "Some body text.",
        "claims": [],
        "citations": [_citation(1, uuid4(), SUPPORT)],
        "verification": {"claims": []},
    }
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert "no_claim_records" in _codes(gate)


def test_missing_verification_is_needs_review_not_supported() -> None:
    state = _valid_state()
    report = _report(TEXT, [EID], [_citation(1, SID, SUPPORT)], [])
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "NEEDS_REVIEW"
    assert any(warning["code"] == "verification_not_found" for warning in gate["warnings"])


def test_heuristic_verdict_is_needs_review() -> None:
    state = _valid_state()
    report = _report(
        TEXT,
        [EID],
        [_citation(1, SID, SUPPORT)],
        [_vrow(TEXT, [1], "supported", method="heuristic", verified=False)],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["claims"][0]["status"] == "NEEDS_REVIEW"
    assert any(warning["code"] == "heuristic_verdict" for warning in gate["warnings"])


@pytest.mark.parametrize(
    ("verdict", "method", "verified", "expected"),
    [
        ("supported", "llm:test", True, "SUPPORTED"),
        ("partially_supported", "llm:test", True, "PARTIALLY_SUPPORTED"),
        ("unsupported", "llm:test", True, "UNSUPPORTED"),
        ("no_evidence", "llm:test", True, "UNSUPPORTED"),
        ("contradicted", "llm:test", True, "CONFLICTING"),
        ("supported", "heuristic", False, "NEEDS_REVIEW"),
    ],
)
def test_status_mapping(
    verdict: str,
    method: str,
    verified: bool,
    expected: str,
) -> None:
    state = _valid_state()
    report = _report(TEXT, [EID], [_citation(1, SID, SUPPORT)], [_vrow(TEXT, [1], verdict, method=method, verified=verified)])
    gate = build_publication_gate(report, state)

    assert gate["claims"][0]["status"] == expected


# --- 7. unreferenced invalid citation -----------------------------------------


def test_unreferenced_invalid_citation_still_blocks() -> None:
    state = _valid_state()
    other_source = uuid4()
    report = _report(
        TEXT,
        [EID],
        [_citation(1, SID, SUPPORT), _citation(2, other_source, SUPPORT)],
        [_vrow(TEXT, [1], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert "source_not_in_run" in _codes(gate)


# --- 8. draft mode and determinism --------------------------------------------


def test_draft_mode_is_never_verified() -> None:
    state = _valid_state()
    report = _valid_report()
    gate = build_publication_gate(report, state, mode="draft")  # type: ignore[arg-type]

    assert gate["status"] == "draft"
    assert gate["verified"] is False
    assert gate["mode"] == "draft"

    applied = _valid_report()
    apply_publication_gate(applied, state, mode="draft")  # type: ignore[arg-type]
    assert applied["verified"] is False
    assert "draft — evidence-gated" in str(applied["content"])


def test_gate_is_deterministic() -> None:
    state = _valid_state()
    report = _valid_report()
    assert build_publication_gate(report, state) == build_publication_gate(report, state)


def test_gate_does_not_mutate_its_input() -> None:
    from copy import deepcopy

    state = _valid_state()
    report = _valid_report()
    before = deepcopy(report)
    build_publication_gate(report, state)
    assert report == before


# --- 9. publication-time failure stays fail-closed -----------------------------


def test_publication_gate_failure_blocks_the_report(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    state = _valid_state()
    analysis = {
        "claims": [Claim(id=claim_id(RUN, TEXT, "Findings"), text=TEXT, supported_by=[EID], confidence=0.9)],
        "summary": TEXT,
        "gaps": [],
    }

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("SECRET api_key=do-not-leak")

    monkeypatch.setattr(gate_module, "apply_publication_gate", explode)
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))  # type: ignore[arg-type]

    assert report["verified"] is False
    assert report["publication_status"] == "blocked"
    assert report["publication_gate_error"] == {
        "operation": "publication_gate",
        "error_type": "RuntimeError",
    }
    assert "SECRET" not in str(report["content"])
    assert "SECRET" not in caplog.text
    assert "## Evidence Publication Gate" in str(report["content"])
    assert "NOT verified" in str(report["content"])


# --- 10. fail-closed status edges -------------------------------------------


def test_missing_verification_with_partial_edge_is_needs_review() -> None:
    """A partial excerpt without an H5 row must not become PARTIALLY_SUPPORTED."""
    state = _state([_row(SID, EID, PARTIAL)], [EID], [SID])
    report = _report(TEXT, [EID], [_citation(1, SID, PARTIAL)], [])
    gate = build_publication_gate(report, state)

    assert gate["claims"][0]["status"] == "NEEDS_REVIEW"
    assert gate["status"] == "blocked"
    assert any(warning["code"] == "verification_not_found" for warning in gate["warnings"])


def test_supported_verdict_without_explicit_verified_is_needs_review() -> None:
    """An LLM-looking row without ``verified=true`` is not proof of support."""
    state = _valid_state()
    report = _report(
        TEXT,
        [EID],
        [_citation(1, SID, SUPPORT)],
        [_vrow(TEXT, [1], "supported", method="llm:test", verified=None)],
    )
    gate = build_publication_gate(report, state)

    assert gate["claims"][0]["status"] == "NEEDS_REVIEW"
    assert any(warning["code"] == "unverified_verdict" for warning in gate["warnings"])


def test_h5_row_missing_claim_evidence_source_is_blocked() -> None:
    """Every source in the claim's evidence chain must be covered by H5 citations."""
    state = _state(
        [_row(SID, EID, SUPPORT), _row(SID2, EID2, SUPPORT)],
        [EID, EID2],
        [SID, SID2],
    )
    report = _report(
        TEXT,
        [EID, EID2],
        [_citation(1, SID, SUPPORT), _citation(2, SID2, SUPPORT)],
        [_vrow(TEXT, [1], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "evidence_not_cited" in _codes(gate)


def test_evidence_in_findings_but_not_run_is_blocked() -> None:
    """A finding is provenance, not run membership: gathered_evidence is authoritative."""
    state = _state([_row(SID, EID2, SUPPORT)], [EID], [SID])
    report = _report(
        TEXT,
        [EID2],
        [_citation(1, SID, SUPPORT)],
        [_vrow(TEXT, [1], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["claims"][0]["status"] == "UNSUPPORTED"
    assert "evidence_not_in_run" in _codes(gate)


def test_supported_verdict_with_partial_edge_is_partially_supported() -> None:
    """An LLM supported verdict cannot outvote a partial evidence edge."""
    state = _state(
        [_row(SID, EID, SUPPORT), _row(SID, EID2, PARTIAL)],
        [EID, EID2],
        [SID],
    )
    report = _report(
        TEXT,
        [EID, EID2],
        [_citation(1, SID, SUPPORT), _citation(2, SID, PARTIAL)],
        [_vrow(TEXT, [1, 2], "supported")],
    )
    gate = build_publication_gate(report, state)

    assert gate["claims"][0]["status"] == "PARTIALLY_SUPPORTED"
    assert gate["status"] == "blocked"


def test_empty_synthetic_report_is_blocked() -> None:
    """An empty synthetic report is not a demo publication."""
    state = _state([], [], [])
    report = {
        "content": "",
        "claims": [],
        "citations": [],
        "verification": {"claims": []},
        "synthetic": True,
    }
    gate = build_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["verified"] is False
    assert "empty_report" in _codes(gate)
