"""P5-02: deterministic, advisory citation-to-evidence verification."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import citation_verification as module
from deep_research.verification.citation_verification import (
    build_citation_verification,
    citation_verification_markdown,
)

RUN = UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
SID = UUID("11111111-1111-4111-8111-111111111111")
EID = UUID("22222222-2222-4222-8222-222222222222")
TEXT = "Lithium battery recycling recovers valuable cathode materials efficiently."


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
