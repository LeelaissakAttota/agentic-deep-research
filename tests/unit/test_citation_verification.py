"""P5-02: deterministic, advisory citation-to-evidence verification."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchRequest
from deep_research.evidence.claim import Claim, claim_id
from deep_research.persistence.contracts import ResearchSessionSnapshot
from deep_research.verification import citation_verification as module
from deep_research.verification.citation_verification import (
    build_citation_verification,
    citation_verification_markdown,
)

RUN = UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
SID = UUID("11111111-1111-4111-8111-111111111111")
EID = UUID("22222222-2222-4222-8222-222222222222")
SID2 = UUID("33333333-3333-4333-8333-333333333333")
EID2 = UUID("44444444-4444-4444-8444-444444444444")
TEXT = "Lithium battery recycling recovers valuable cathode materials efficiently."
TEXT2 = "Direct lithium extraction reduces the water needed for battery supply."


def _citation(number=1, *, source_id=SID, excerpt=TEXT, url="https://example.org/1"):
    row = {"number": number, "source_id": str(source_id) if source_id else None,
           "url": url, "title": "Battery study"}
    if excerpt is not None:
        row["excerpt"] = excerpt
    return row


def _verified_claim(text=TEXT, citations=(1,), verdict="supported"):
    return {"claim": text, "citations": list(citations), "section": "Findings", "verdict": verdict}


def _report(claims=None, citations=None, *, with_map=True):
    report = {
        "content": f"## Findings\n\n{TEXT} [1].\n\n## Sources\n\n[1] Study - https://example.org/1",
        "verification": {"claims": claims if claims is not None else [_verified_claim()], "counts": {}},
        "citations": citations if citations is not None else [_citation()],
    }
    if with_map:
        report["claim_evidence_map"] = {
            "claims": [{"claim_text": TEXT, "claim_id": str(EID),
                        "evidence": [{"evidence_id": str(EID), "relation": "supporting"}]}],
            "unmapped_claims": [],
        }
    return report


# --- 1. valid citation -------------------------------------------------------

def test_supported_claim_with_matching_relevant_citation_is_verified() -> None:
    result = build_citation_verification(_report())
    assert result["summary"]["claims_checked"] == 1
    assert result["summary"]["verified"] == 1
    assert result["claims"][0]["status"] == "verified"
    assert result["claims"][0]["matched_records"][0]["number"] == 1


# --- 2. missing matching record ---------------------------------------------

def test_citation_number_without_matching_record_is_unverified() -> None:
    result = build_citation_verification(_report([_verified_claim(citations=(7,))], [_citation(1)]))
    claim = result["claims"][0]
    assert claim["status"] == "unverified"
    assert any("no matching evidence record" in r for r in claim["reasons"])


# --- 3. missing identifier ---------------------------------------------------

def test_citation_record_without_identifier_is_unverified() -> None:
    record = _citation(source_id=None, url=None)
    result = build_citation_verification(_report([_verified_claim()], [record]))
    assert result["claims"][0]["status"] == "unverified"
    assert any("no evidence or source identifier" in r for r in result["claims"][0]["reasons"])


# --- 4. relevance ------------------------------------------------------------

def test_irrelevant_citation_is_unverified() -> None:
    record = _citation(excerpt="Totally unrelated text about marine biology and ocean currents.")
    result = build_citation_verification(_report([_verified_claim()], [record]))
    assert result["claims"][0]["status"] == "unverified"
    assert any("not relevant" in r for r in result["claims"][0]["reasons"])


# --- 5. uncited claim --------------------------------------------------------

def test_claim_without_citation_is_unverified() -> None:
    result = build_citation_verification(_report([_verified_claim(citations=())]))
    assert result["claims"][0]["status"] == "unverified"
    assert any("no citation" in r for r in result["claims"][0]["reasons"])


# --- 6. missing evidence map -------------------------------------------------

def test_claim_without_mapped_evidence_is_unverified() -> None:
    result = build_citation_verification(_report(with_map=False))
    assert result["claims"][0]["status"] == "unverified"
    assert any("no mapped evidence" in r for r in result["claims"][0]["reasons"])


# --- 7. purity and determinism ----------------------------------------------

def test_pure_and_deterministic() -> None:
    report = _report()
    before = deepcopy(report)
    first = build_citation_verification(report)
    assert report == before
    assert first == build_citation_verification(report)
    assert first["advisory"] is True and first["blocking"] is False


# --- 8. malformed input ------------------------------------------------------

def test_malformed_inputs_are_safe() -> None:
    result = build_citation_verification({
        "citations": [None, 42, {"number": "x"}],
        "verification": {"claims": [None, {"claim": TEXT, "citations": "bad"}]},
    })
    assert result["summary"]["claims_checked"] == 1
    assert result["claims"][0]["status"] == "unverified"
    assert build_citation_verification({})["summary"]["claims_checked"] == 0


# --- 9. markdown -------------------------------------------------------------

def test_markdown_reports_unverified_claims() -> None:
    result = build_citation_verification(_report([_verified_claim(citations=(9,))], [_citation(1)]))
    md = citation_verification_markdown(result)
    assert "## Citation Verification (Advisory)" in md
    assert "no matching evidence record" in md


# --- 10. report agent integration -------------------------------------------

def _integration_state():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [EID]
    state.metadata.update({"objective": "What recycles batteries?",
                           "live_findings": [{
                               "kind": "web", "section": "Findings", "summary": TEXT[:-1] + " [1].",
                               "sources": [{"source_id": str(SID), "url": "https://example.org/1",
                                            "title": "Battery study", "excerpt": TEXT}],
                           }]})
    analysis = {"claims": [Claim(id=claim_id(RUN, TEXT, "Findings"), text=TEXT,
                                 supported_by=[EID], confidence=0.8)],
                "summary": TEXT, "gaps": []}
    return state, analysis


def test_report_integration_section_and_fail_safe(monkeypatch: pytest.MonkeyPatch,
                                                   caplog: pytest.LogCaptureFixture) -> None:
    state, analysis = _integration_state()
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "citation_verification" in report
    assert "## Citation Verification (Advisory)" in report["content"]
    assert report["content"].index("## Citation Verification (Advisory)") < report["content"].index("## Sources")

    def explode(*_args, **_kwargs):
        raise ValueError("SECRET claim text api_key=do-not-leak")

    monkeypatch.setattr(module, "build_citation_verification", explode)
    with caplog.at_level("WARNING"):
        failed = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "citation_verification" not in failed
    assert failed["citation_verification_error"] == {
        "operation": "citation_verification", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text


# --- F-04: source ID / evidence ID separation ---------------------------------------


def _report_with_edges(claims, citations, edges, *, evidence_to_claims=None):
    """Report with a claim_evidence_map whose edges carry distinct source/evidence IDs."""
    return {
        "content": f"## Findings\n\n{TEXT} [1].",
        "verification": {"claims": claims, "counts": {}},
        "citations": citations,
        "claim_evidence_map": {
            "claims": [{"claim_text": claims[0]["claim"], "claim_id": str(EID),
                        "evidence": edges, "overall_status": "supported"}],
            "unmapped_claims": [],
            "evidence_to_claims": evidence_to_claims or [],
        },
    }


def _matched(result):
    return result["claims"][0]["matched_records"]


def test_matched_record_preserves_distinct_source_and_evidence_ids() -> None:
    edge = {"evidence_id": str(EID), "source_id": str(SID), "relation": "supporting",
            "availability": "available"}
    result = build_citation_verification(_report_with_edges([_verified_claim()], [_citation()], [edge]))
    assert result["claims"][0]["status"] == "verified"
    assert len(_matched(result)) == 1
    record = _matched(result)[0]
    assert record["number"] == 1
    assert record["source_id"] == str(SID)
    assert record["evidence_id"] == str(EID)
    assert record["evidence_id"] != record["source_id"]
    assert record["url"] == "https://example.org/1"


def test_source_id_is_never_used_as_evidence_id() -> None:
    """The exact defect: with no evidence record, no evidence ID may be invented."""
    report = {
        "verification": {"claims": [_verified_claim()], "counts": {}},
        "citations": [{"number": 1, "source_id": "SID-001", "url": "https://example.org/1",
                       "title": "Battery study", "excerpt": TEXT}],
    }
    record = _matched(build_citation_verification(report))[0]
    assert record["source_id"] == "SID-001"
    assert record["evidence_id"] is None
    assert record["evidence_ids"] == []


def test_missing_evidence_reference_is_handled_explicitly() -> None:
    edge = {"evidence_id": None, "source_id": str(SID), "relation": "insufficient",
            "availability": "invalid"}
    record = _matched(build_citation_verification(
        _report_with_edges([_verified_claim()], [_citation()], [edge])))[0]
    assert record["source_id"] == str(SID)
    assert record["evidence_id"] is None
    assert record["evidence_ids"] == []


def test_invalid_and_unavailable_evidence_references_are_ignored() -> None:
    edges = [
        {"evidence_id": "not-a-uuid", "source_id": str(SID), "availability": "invalid"},
        {"evidence_id": str(EID), "source_id": str(SID), "availability": "missing"},
        {"evidence_id": str(EID2), "source_id": str(SID), "availability": "unavailable"},
    ]
    record = _matched(build_citation_verification(
        _report_with_edges([_verified_claim()], [_citation()], edges)))[0]
    assert record["source_id"] == str(SID)
    assert record["evidence_id"] is None
    assert record["evidence_ids"] == []


def test_multiple_sources_and_evidence_records_are_mapped() -> None:
    claims = [_verified_claim(TEXT, citations=(1,)), _verified_claim(TEXT2, citations=(2,))]
    citations = [_citation(1, source_id=SID, excerpt=TEXT, url="https://example.org/1"),
                 _citation(2, source_id=SID2, excerpt=TEXT2, url="https://example.org/2")]
    edges = [
        {"evidence_id": str(EID), "source_id": str(SID), "availability": "available"},
        {"evidence_id": str(EID2), "source_id": str(SID2), "availability": "available"},
    ]
    results = build_citation_verification(_report_with_edges(claims, citations, edges))["claims"]
    first = results[0]["matched_records"][0]
    second = results[1]["matched_records"][0]
    assert (first["source_id"], first["evidence_id"]) == (str(SID), str(EID))
    assert (second["source_id"], second["evidence_id"]) == (str(SID2), str(EID2))
    assert first["evidence_id"] != second["evidence_id"]


def test_citation_uses_evidence_records_linked_to_its_source() -> None:
    edges = [
        {"evidence_id": str(EID), "source_id": str(SID), "availability": "available"},
        {"evidence_id": str(EID2), "source_id": str(SID), "availability": "available"},
        {"evidence_id": str(EID2), "source_id": str(SID2), "availability": "available"},
    ]
    record = _matched(build_citation_verification(
        _report_with_edges([_verified_claim()], [_citation()], edges)))[0]
    assert record["evidence_id"] == str(EID)
    assert record["evidence_ids"] == [str(EID), str(EID2)]
    assert str(SID) not in record["evidence_ids"]


def test_evidence_to_claims_alone_does_not_supply_evidence_id() -> None:
    """A reverse index entry is not proof of an available evidence record."""
    report = _report_with_edges(
        [_verified_claim()], [_citation()], [],
        evidence_to_claims=[{"evidence_id": str(EID), "source_id": str(SID),
                             "claim_ids": [], "relations": []}])
    record = _matched(build_citation_verification(report))[0]
    assert record["source_id"] == str(SID)
    assert record["evidence_id"] is None
    assert record["evidence_ids"] == []


def test_unavailable_evidence_is_not_mirrored_from_reverse_index() -> None:
    """Real reports mirror every edge; an unavailable edge must stay unavailable."""
    edges = [{"evidence_id": str(EID), "source_id": str(SID), "availability": "unavailable"}]
    report = _report_with_edges(
        [_verified_claim()], [_citation()], edges,
        evidence_to_claims=[{"evidence_id": str(EID), "source_id": str(SID),
                             "claim_ids": [], "relations": []}])
    record = _matched(build_citation_verification(report))[0]
    assert record["source_id"] == str(SID)
    assert record["evidence_id"] is None
    assert record["evidence_ids"] == []


def test_available_evidence_with_reverse_index_is_deduplicated() -> None:
    edges = [{"evidence_id": str(EID), "source_id": str(SID), "availability": "available"}]
    report = _report_with_edges(
        [_verified_claim()], [_citation()], edges,
        evidence_to_claims=[{"evidence_id": str(EID), "source_id": str(SID),
                             "claim_ids": [], "relations": []}])
    record = _matched(build_citation_verification(report))[0]
    assert record["evidence_id"] == str(EID)
    assert record["evidence_ids"] == [str(EID)]


def test_citation_ids_survive_snapshot_round_trip() -> None:
    edges = [{"evidence_id": str(EID), "source_id": str(SID), "availability": "available"}]
    report = _report_with_edges([_verified_claim()], [_citation()], edges)
    result = build_citation_verification(report)
    state, _ = _integration_state()
    request = ResearchRequest(id=state.request_id, objective=str(state.metadata["objective"]))
    snapshot = ResearchSessionSnapshot(request=request, state=state,
                                       report_metadata={"citation_verification": result})
    restored = ResearchSessionSnapshot.model_validate_json(snapshot.model_dump_json())
    record = restored.report_metadata["citation_verification"]["claims"][0]["matched_records"][0]
    assert record["source_id"] == str(SID)
    assert record["evidence_id"] == str(EID)
