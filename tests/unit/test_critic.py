"""P8-04: deterministic, advisory-only critic. Offline, no network, no LLM."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import critic as critic_module
from deep_research.verification.critic import build_critic, critic_markdown

RUN = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
S1, S2 = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"), UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
E1, E2, E3 = (
    UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd"),
    UUID("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"),
    UUID("ffffffff-ffff-4fff-8fff-ffffffffffff"),
)
TEXT = "Gold prices may increase due to geopolitical uncertainty."


def _edge(eid=0, relation="supporting", sid=S1, verdict="supported", availability="available"):
    evidence = (E1, E2, E3)[eid] if isinstance(eid, int) and 0 <= eid < 3 else eid
    return {
        "evidence_id": evidence,
        "source_id": str(sid),
        "relation": relation,
        "verdict": verdict,
        "url": f"https://example.org/{eid}",
        "title": f"Source {eid}",
        "retrieved_at": "2026-01-15T00:00:00+00:00",
        "excerpt": TEXT,
        "availability": availability,
    }


def _record(cid=E1, text=TEXT, status="SUPPORTED", edges=None):
    return {
        "claim_id": str(cid),
        "claim_text": text,
        "section": "Findings",
        "overall_status": status,
        "evidence": edges if edges is not None else [_edge()],
    }


def _verdict_row(text=TEXT, verdict="supported", label="High"):
    return {"claim": text, "citations": [1], "verdict": verdict, "confidence": 0.9, "method": "heuristic", "rationale": "test verdict"}


def _report(records=None, verdicts=None, coverage=None, contradictions=None, scores=None, unmapped=None):
    return {
        "content": "## Findings\n\n" + TEXT + " [1].\n\n## Sources\n\n[1] Source - https://example.org/1",
        "claims": [],
        "claim_evidence_map": {
            "claims": records if records is not None else [_record()],
            "unmapped_claims": unmapped or [],
            "summary": {"total_claims": len(records or [_record()])},
        },
        "verification": {"claims": verdicts if verdicts is not None else [_verdict_row()], "counts": {}},
        "coverage": coverage or {"gaps": [], "missing_evidence": [], "limitations": []},
        "contradictions": contradictions or [],
        "claim_scores": scores if scores is not None else [{"text": TEXT, "confidence": 0.9, "label": "High"}],
    }


def _critique(report):
    return build_critic(report)


# --- 1, 2, 17 ---------------------------------------------------------------
def test_supported_claim_not_flagged_and_becomes_strongest() -> None:
    result = _critique(_report())
    assert result["weakest_claims"] == []
    assert result["strongest_conclusion"]["claim_id"] == str(E1)
    assert "supported" in result["strongest_conclusion"]["reason"]


# --- 2 ----------------------------------------------------------------------
def test_contradicted_claim_is_identified() -> None:
    records = [_record(status="CONTRADICTED", edges=[_edge(relation="opposing", verdict="contradicted")])]
    result = _critique(_report(records, [_verdict_row(verdict="contradicted")]))
    assert result["weakest_claims"][0]["status"] == "CONTRADICTED"
    assert any("contradicted" in reason for reason in result["weakest_claims"][0]["reasons"])
    assert result["recommended_human_review"] is True


# --- 3 + 11 -----------------------------------------------------------------
def test_mixed_evidence_and_labeled_hypothesis() -> None:
    edges = [_edge(eid=1, relation="supporting"), _edge(eid=2, relation="opposing", sid=S2)]
    records = [_record(status="MIXED", edges=edges)]
    result = _critique(_report(records, [_verdict_row(verdict="partially_supported")]))
    assert any("MIXED" in reason for reason in result["weakest_claims"][0]["reasons"])
    hypotheses = [c for c in result["counter_arguments"] if c["kind"] == "alternative_hypothesis"]
    assert hypotheses and all(not c["evidence_ids"] for c in hypotheses)
    assert "not verified fact" in hypotheses[0]["basis"]


# --- 4 ----------------------------------------------------------------------
def test_insufficient_evidence_identified() -> None:
    edges = [_edge(eid=3, relation="insufficient_evidence", verdict="no_evidence", availability="unavailable")]
    result = _critique(_report([_record(status="INSUFFICIENT_EVIDENCE", edges=edges)], [_verdict_row(verdict="no_evidence")]))
    assert any("INSUFFICIENT_EVIDENCE" in r or "unavailable" in r for r in result["weakest_claims"][0]["reasons"])


# --- 5 ----------------------------------------------------------------------
def test_claim_with_no_evidence_flagged() -> None:
    rec = _record(edges=[])
    result = _critique(_report([rec], [], unmapped=[{"claim_id": str(E1), "claim_text": TEXT}]))
    assert result["weakest_claims"][0]["claim_id"] == str(E1)
    assert any("mapping" in r or "supporting evidence" in r for r in result["weakest_claims"][0]["reasons"])
    assert result["evidence_gap_concerns"]


# --- 6 + 7 ------------------------------------------------------------------
def test_weakest_ranking_is_deterministic_and_transparent() -> None:
    weak = _record(cid=E1, text=TEXT, status="INSUFFICIENT_EVIDENCE", edges=[])
    strong = _record(cid=E2, text="Solar output grew strongly [1].", status="SUPPORTED", edges=[_edge(eid=2)])
    report = _report([strong, weak], [])
    first = _critique(report)
    assert first == _critique(report)
    assert first["weakest_claims"][0]["claim_id"] == str(E1)
    assert all(item["reasons"] for item in first["weakest_claims"])


# --- 8 + 9 ------------------------------------------------------------------
def test_opposing_becomes_counter_argument_with_correct_ids() -> None:
    edge = _edge(eid=2, relation="opposing", sid=S2, verdict="contradicted")
    result = _critique(_report([_record(status="MIXED", edges=[edge])]))
    counter = next(c for c in result["counter_arguments"] if c["kind"] == "opposing_evidence")
    assert counter["evidence_ids"] == [str(E3)]
    assert counter["source_ids"] == [str(S2)]
    assert str(S2) not in counter["evidence_ids"]
    assert result["summary"]["opposing_evidence_preserved"] is True


# --- C1 overconfidence ------------------------------------------------------
def test_overconfidence_indicator_uses_existing_confidence_only() -> None:
    report = _report(
        [_record(status="INSUFFICIENT_EVIDENCE", edges=[])],
        [_verdict_row(verdict="unsupported")],
        scores=[{"text": TEXT, "confidence": 0.95, "label": "High"}],
    )
    result = _critique(report)
    assert any("confidence exceeds evidence strength" in r for r in result["weakest_claims"][0]["reasons"])


# --- 12 ---------------------------------------------------------------------
def test_missing_evidence_reference_handled_safely() -> None:
    edge = _edge(eid=3, relation="insufficient_evidence", verdict="missing_evidence", availability="missing")
    result = _critique(_report([_record(status="INSUFFICIENT_EVIDENCE", edges=[edge])]))
    assert any("unavailable" in reason for reason in result["weakest_claims"][0]["reasons"])


# --- 13 ---------------------------------------------------------------------
def test_malformed_identifiers_do_not_crash() -> None:
    rec = _record(edges=[{"evidence_id": "not-a-uuid", "relation": "opposing", "source_id": None}])
    result = _critique(_report([rec]))
    assert result["schema_version"] == "1.0"
    assert result["counter_arguments"]


# --- 14 ---------------------------------------------------------------------
def test_empty_report_is_safe() -> None:
    result = build_critic({})
    assert result["summary"]["claims_reviewed"] == 0
    assert result["weakest_claims"] == [] and result["counter_arguments"] == []
    assert "## Critical Review" in critic_markdown(result)


# --- 16 ---------------------------------------------------------------------
def test_partial_report_supported() -> None:
    report = _report([], [], coverage=None)
    report["partial"] = True
    report["claim_evidence_map"] = None
    result = build_critic(report)
    assert any("partial" in item.lower() for item in result["confidence_limitations"])


# --- 17 + 18 ----------------------------------------------------------------
def test_critic_does_not_modify_any_existing_report_data() -> None:
    report = _report()
    before = deepcopy(report)
    result = build_critic(report)
    assert report == before
    assert result["advisory"] is True and result["blocking"] is False


# --- 19 ---------------------------------------------------------------------
def test_markdown_renders_structured_entries() -> None:
    result = _critique(
        _report([_record(status="MIXED", edges=[_edge(eid=1, relation="supporting"), _edge(eid=2, relation="opposing", sid=S2)])])
    )
    md = critic_markdown(result)
    for counter in result["counter_arguments"]:
        for eid in counter["evidence_ids"]:
            assert eid[:8] in md
    assert "alternative_hypothesis" in md


def _integration_report():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [E1, E2]
    state.metadata["objective"] = "What determines gold prices?"
    state.metadata["live_findings"] = [
        {
            "kind": "web",
            "section": "Findings",
            "summary": TEXT + " [1, 2].",
            "sources": [
                {
                    "source_id": str(S1),
                    "url": "https://a.org",
                    "title": "Alpha",
                    "retrieved_at": "2026-01-15T00:00:00+00:00",
                    "excerpt": TEXT,
                    "evidence_ids": [str(E1)],
                },
                {
                    "source_id": str(S2),
                    "url": "https://b.org",
                    "title": "Beta",
                    "retrieved_at": "2026-01-15T00:00:00+00:00",
                    "excerpt": TEXT,
                    "evidence_ids": [str(E2)],
                },
            ],
        }
    ]
    analysis = {
        "claims": [Claim(id=claim_id(RUN, TEXT, "Findings"), text=TEXT, supported_by=[E1, E2], confidence=0.8)],
        "summary": TEXT,
        "gaps": [],
    }
    return state, analysis


# --- 20 + 23 + 24 + 25 ------------------------------------------------------
def test_report_integration_section_placement_and_regressions() -> None:
    state, analysis = _integration_report()
    before = deepcopy(state.metadata["live_findings"])
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    content = report["content"]
    assert "## Critical Review (Advisory)" in content
    assert content.index("## Critical Review (Advisory)") < content.index("## Sources")
    assert "claim_evidence_map" in report and "coverage" in report
    assert "## Claim–Evidence Map" in content and "## Evidence Coverage Report" in content
    assert "verification" in report and "contradictions" in report
    assert state.metadata["live_findings"] == before


# --- 21 + 22 ----------------------------------------------------------------
def test_failure_is_sanitized_and_does_not_block_report(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def explode(*_args, **_kwargs):
        raise ValueError("SECRET claim text api_key=do-not-leak")

    monkeypatch.setattr(critic_module, "build_critic", explode)
    state, analysis = _integration_report()
    with caplog.at_level("WARNING"):
        report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "critic" not in report
    assert report["critic_error"] == {"operation": "critic", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
    assert "SECRET" not in report["content"]
    assert "coverage" in report and "claim_evidence_map" in report
