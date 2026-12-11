"""P5-04: claim-to-evidence mapping. Pure, offline, deterministic tests.

Covers edge-level relations, stable identities, real provenance, integrity
failures, report integration and P5-06 regression.
"""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import claim_evidence_map as cmap
from deep_research.verification.claim_evidence_map import (
    SCHEMA_VERSION,
    build_claim_evidence_map,
    claim_evidence_map_markdown,
)

RUN = UUID("11111111-1111-4111-8111-111111111111")
S1, S2 = UUID("22222222-2222-4222-8222-222222222222"), UUID("33333333-3333-4333-8333-333333333333")
E1, E2 = UUID("44444444-4444-4444-8444-444444444444"), UUID("55555555-5555-4555-8555-555555555555")
E_BAD = UUID("66666666-6666-4666-8666-666666666666")
RETRIEVED = "2026-01-15T10:30:00+00:00"
CLAIM = "Gold prices may increase due to geopolitical uncertainty."
OTHER = "Solar panels degrade slowly under heavy rain in coastal regions."
SUPPORT = "Gold prices may increase due to geopolitical uncertainty in global markets."
OPPOSE = "Gold prices did not increase due to geopolitical uncertainty last year."
UNRELATED = "Antarctic penguin colonies remained stable throughout the last summer season."


def _row(sid, eids, excerpt, url, title):
    return {
        "source_id": str(sid),
        "url": url,
        "title": title,
        "retrieved_at": RETRIEVED,
        "excerpt": excerpt,
        "evidence_ids": [str(e) for e in eids],
    }


ROWS_SUPPORT = [
    _row(S1, [E1], SUPPORT, "https://a.org", "Alpha Source"),
    _row(S2, [E2], SUPPORT, "https://b.org", "Beta Source"),
]
CITES_SUPPORT = [
    {"number": 1, "source_id": str(S1), "url": "https://a.org", "title": "Alpha Source", "excerpt": SUPPORT},
    {"number": 2, "source_id": str(S2), "url": "https://b.org", "title": "Beta Source", "excerpt": SUPPORT},
]
CONTENT = "## Findings\n\n" + CLAIM + " [1, 2].\n\n## Sources\n\n[1] Alpha Source - https://a.org\n[2] Beta Source - https://b.org"


def _state(rows=None):
    state = ResearchState(id=RUN, request_id=uuid4())
    state.metadata["live_findings"] = [{"section": "Findings", "sources": rows if rows is not None else ROWS_SUPPORT}]
    state.gathered_evidence = [E1, E2]
    return state


def _claim_row(text=CLAIM, eids=(E1, E2), section="Findings"):
    return {
        "id": str(claim_id(RUN, text, section)),
        "text": text,
        "evidence_ids": [str(e) for e in eids],
        "confidence": 0.8,
    }


def _report(content=CONTENT, claims=None, citations=None):
    return {
        "content": content,
        "claims": [_claim_row()] if claims is None else claims,
        "citations": CITES_SUPPORT if citations is None else citations,
        "verification": {"claims": [], "counts": {}},
        "contradictions": [],
    }


def _map(state=None, report=None):
    return build_claim_evidence_map(state if state is not None else _state(), {}, report if report is not None else _report())


def _only(result):
    assert result["summary"]["total_claims"] == 1
    return result["claims"][0]


# --- 1 ---------------------------------------------------------------------
def test_one_claim_with_multiple_supporting_evidence() -> None:
    result = _map()
    claim = _only(result)
    assert [edge["relation"] for edge in claim["evidence"]] == ["supporting", "supporting"]
    assert claim["overall_status"] == "SUPPORTED"
    assert result["summary"]["supported_claims"] == 1


# --- 2 ---------------------------------------------------------------------
def test_supporting_and_opposing_evidence_on_one_claim() -> None:
    rows = [
        _row(S1, [E1], SUPPORT, "https://a.org", "Alpha Source"),
        _row(S2, [E2], OPPOSE, "https://b.org", "Beta Source"),
    ]
    cites = [
        CITES_SUPPORT[0],
        {"number": 2, "source_id": str(S2), "url": "https://b.org", "title": "Beta Source", "excerpt": OPPOSE},
    ]
    claim = _only(_map(_state(rows), _report(citations=cites)))
    assert {edge["relation"] for edge in claim["evidence"]} == {"supporting", "opposing"}
    assert claim["overall_status"] == "MIXED"


# --- 3 + 14 ----------------------------------------------------------------
def test_multiple_claims_share_one_evidence_and_reverse_index() -> None:
    rows = [_row(S1, [E1], SUPPORT, "https://a.org", "Alpha Source")]
    cites = [CITES_SUPPORT[0]]
    content = "## Findings\n\n" + CLAIM + " [1]. " + OTHER + " [1].\n\n## Sources\n\n[1] Alpha - https://a.org"
    claims = [_claim_row(CLAIM, [E1]), _claim_row(OTHER, [E1])]
    result = _map(_state(rows), _report(content=content, claims=claims, citations=cites))
    assert result["summary"]["total_claims"] == 2
    reverse = result["evidence_to_claims"]
    assert len(reverse) == 1
    assert reverse[0]["evidence_id"] == str(E1)
    assert len(reverse[0]["claim_ids"]) == 2


# --- 4 ---------------------------------------------------------------------
def test_insufficient_evidence_relation() -> None:
    rows = [_row(S1, [E1], UNRELATED, "https://a.org", "Alpha Source")]
    claim = _only(_map(_state(rows), _report(citations=[CITES_SUPPORT[0]])))
    assert claim["evidence"][0]["relation"] == "insufficient_evidence"
    assert claim["overall_status"] == "INSUFFICIENT_EVIDENCE"


# --- 5 ---------------------------------------------------------------------
def test_claim_with_no_evidence_is_unmapped() -> None:
    rows = [_row(S1, [E1], SUPPORT, "https://a.org", "Alpha Source")]
    report = _report(content="## Findings\n\nAn uncited sentence with no evidence at all.", claims=[_claim_row(CLAIM, [])], citations=[])
    result = _map(_state(rows), report)
    assert _only(result)["overall_status"] == "INSUFFICIENT_EVIDENCE"
    assert result["unmapped_claims"][0]["claim_text"] == CLAIM
    assert result["summary"]["unmapped_claims"] == 1


# --- 6 ---------------------------------------------------------------------
def test_missing_evidence_reference_is_reported_not_fabricated() -> None:
    rows = [_row(S1, [E1], SUPPORT, "https://a.org", "Alpha Source")]
    report = _report(claims=[_claim_row(CLAIM, [E_BAD])], citations=[])
    edge = _only(_map(_state(rows), report))["evidence"][0]
    assert edge["evidence_id"] == str(E_BAD)
    assert edge["availability"] == "missing"
    assert edge["verdict"] == "missing_evidence"
    assert edge["url"] is None and edge["source_id"] is None


# --- 7 ---------------------------------------------------------------------
def test_missing_source_reference_is_not_invented() -> None:
    rows = [{"source_id": None, "url": None, "title": "", "retrieved_at": None, "excerpt": SUPPORT, "evidence_ids": [str(E1)]}]
    cites = [{"number": 9, "source_id": str(uuid4()), "url": None, "title": None, "excerpt": SUPPORT}]
    report = _report(claims=[_claim_row(CLAIM, [E1])], citations=cites)
    claim = _only(_map(_state(rows), report))
    assert len(claim["evidence"]) == 1  # no fabricated edge from citation [9]
    assert claim["evidence"][0]["source_id"] is None


# --- 8 ---------------------------------------------------------------------
def test_duplicate_claim_evidence_relationships_are_deduplicated() -> None:
    duplicate = _claim_row(CLAIM, [E1, E1, str(E1)])
    claim = _only(_map(report=_report(claims=[duplicate])))
    assert [edge["evidence_id"] for edge in claim["evidence"]] == [str(E1)]


# --- 9 ---------------------------------------------------------------------
def test_malformed_evidence_identifiers_are_rejected_safely() -> None:
    broken = _claim_row(CLAIM, ["not-a-uuid", "", E1])
    result = _map(report=_report(claims=[broken]))
    edges = _only(result)["evidence"]
    assert [edge["availability"] for edge in edges] == ["invalid", "invalid", "available"]
    assert edges[0]["evidence_id"] is None and edges[0]["relation"] == "insufficient_evidence"
    assert result["summary"]["invalid_evidence_ids"] == 2


# --- 10 + 11 ---------------------------------------------------------------
def test_stable_and_distinct_claim_identifiers() -> None:
    first = _only(_map())
    second = _only(_map())
    assert first["claim_id"] == second["claim_id"] == str(claim_id(RUN, CLAIM, "Findings"))
    other = _only(_map(report=_report(claims=[_claim_row(OTHER, [E1])], content="## Findings\n\n" + OTHER + " [1].")))
    assert other["claim_id"] != first["claim_id"]


# --- 12 + 13 ---------------------------------------------------------------
def test_source_provenance_and_retrieval_timestamp_preserved() -> None:
    edge = _only(_map())["evidence"][0]
    assert edge["url"] == "https://a.org"
    assert edge["title"] == "Alpha Source"
    assert edge["retrieved_at"] == RETRIEVED
    assert edge["source_id"] == str(S1)


# --- 15 --------------------------------------------------------------------
def test_deterministic_output() -> None:
    assert _map() == _map()
    assert _map()["schema_version"] == SCHEMA_VERSION


# --- 16 + 17 + 19 + 20 -----------------------------------------------------
def test_report_integration_markdown_placement_and_p5_06_regression() -> None:
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [E1, E2]
    state.metadata["objective"] = "What determines gold prices?"
    state.metadata["live_findings"] = [
        {"kind": "web", "section": "Findings", "summary": CLAIM + " [1, 2].", "sources": ROWS_SUPPORT},
    ]
    analysis = {
        "claims": [Claim(id=claim_id(RUN, CLAIM, "Findings"), text=CLAIM, supported_by=[E1, E2], confidence=0.8)],
        "summary": CLAIM,
        "gaps": [],
    }
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))

    mapping = report["claim_evidence_map"]
    assert mapping["summary"]["total_claims"] >= 1
    assert mapping["claims"][0]["evidence"]

    content = report["content"]
    assert "## Claim–Evidence Map" in content
    assert content.index("## Claim–Evidence Map") < content.index("## Sources")
    assert "## Evidence Coverage Report" in content  # P5-06 preserved
    assert isinstance(report["coverage"]["question_counts"], dict)

    for key in (
        "title",
        "content",
        "claims",
        "evidence_gathered",
        "sources_consulted",
        "citations",
        "sources",
        "claim_scores",
        "verification",
        "contradictions",
        "coverage",
    ):
        assert key in report


# --- 18 --------------------------------------------------------------------
def test_sanitized_failure_handling(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def explode(*_args, **_kwargs):
        raise ValueError("SECRET claim text api_key=do-not-leak")

    monkeypatch.setattr(cmap, "build_claim_evidence_map", explode)
    state = ResearchState(id=RUN, request_id=uuid4())
    state.metadata["live_findings"] = [
        {"kind": "web", "section": "Findings", "summary": CLAIM + " [1].", "sources": [ROWS_SUPPORT[0]]},
    ]
    with caplog.at_level("WARNING"):
        report = asyncio.run(DeterministicReportAgent().generate_report(state, {"claims": [], "summary": CLAIM}))

    assert "claim_evidence_map" not in report
    assert report["claim_evidence_map_error"] == {
        "operation": "claim_evidence_map",
        "error_type": "ValueError",
    }
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
    assert "SECRET" not in report["content"]


# --- presentation contract -------------------------------------------------
def test_markdown_rows_match_structured_entries() -> None:
    result = _map()
    md = claim_evidence_map_markdown(result)
    for edge in result["claims"][0]["evidence"]:
        assert edge["evidence_id"][:8] in md
    assert "Overall status: **SUPPORTED**" in md
