"""P5-07: deterministic, advisory hallucination guard. Offline, no LLM, no network."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.evaluation.cases import CASES
from deep_research.verification import grounding_guard as guard_module
from deep_research.verification.fact_check import extract_claims, heuristic_verdict
from deep_research.verification.grounding_guard import STATUSES, build_grounding, grounding_markdown

RUN = UUID("12345678-1234-4aaa-8aaa-123456789abc")
S1, S2 = UUID("22345678-1234-4aaa-8aaa-123456789abc"), UUID("32345678-1234-4aaa-8aaa-123456789abc")
E1, E2 = UUID("42345678-1234-4aaa-8aaa-123456789abc"), UUID("52345678-1234-4aaa-8aaa-123456789abc")
TEXT = "Small modular reactors produce up to 300 MW of electricity per unit."


def _edge(eid=E1, relation="supporting", sid=S1, verdict="supported", availability="available"):
    return {
        "evidence_id": str(eid),
        "source_id": str(sid),
        "relation": relation,
        "verdict": verdict,
        "url": f"https://example.org/{eid}",
        "title": "Example source",
        "retrieved_at": "2026-01-15T00:00:00+00:00",
        "excerpt": TEXT,
        "availability": availability,
    }


def _record(text=TEXT, status="SUPPORTED", edges=None, cid=E1, section="Findings"):
    return {
        "claim_id": str(cid),
        "claim_text": text,
        "section": section,
        "overall_status": status,
        "evidence": edges if edges is not None else [_edge()],
    }


def _verdict(text=TEXT, verdict="supported", citations=(1,)):
    return {"claim": text, "verdict": verdict, "citations": list(citations), "method": "heuristic"}


def _report(records=None, verdicts=None, content=None, unmapped=None):
    records = records if records is not None else [_record()]
    return {
        "content": content or f"## Findings\n\n{TEXT} [1].\n\n## Sources\n\n[1] S - https://example.org/1",
        "claims": [],
        "claim_evidence_map": {"claims": records, "unmapped_claims": unmapped or []},
        "verification": {"claims": verdicts if verdicts is not None else [_verdict()], "counts": {}},
        "coverage": {"gaps": [], "missing_evidence": [], "limitations": ["lexical overlap limitation"]},
    }


def _guard(report, state=None):
    return build_grounding(report, state)


def _one(report):
    result = _guard(report)
    assert result["summary"]["claims_total"] == 1
    return result["claims"][0], result


# --- 1 ----------------------------------------------------------------------
def test_grounded_claim_is_supported_without_flagging() -> None:
    claim, result = _one(_report())
    assert claim["grounding_status"] == "supported"
    assert claim["mitigation"] == "none"
    assert result["summary"]["flagged"] == 0


# --- 2 ----------------------------------------------------------------------
def test_unsupported_hallucinated_figures_are_flagged() -> None:
    text = "Small modular reactors produce 900 MW of electricity per unit."
    claim, result = _one(_report([_record(text)], [_verdict(text, "unsupported")]))
    assert claim["grounding_status"] == "unverified"
    assert claim["mitigation"] == "flag"
    assert result["summary"]["flagged"] == 1


# --- 3 ----------------------------------------------------------------------
def test_insufficient_evidence_status() -> None:
    claim, _ = _one(
        _report(
            [
                _record(
                    status="INSUFFICIENT_EVIDENCE",
                    edges=[_edge(relation="insufficient_evidence", availability="unavailable", verdict="no_evidence")],
                )
            ],
            [_verdict(verdict="no_evidence")],
        )
    )
    assert claim["grounding_status"] == "insufficient_evidence"
    assert claim["mitigation"] == "flag"


# --- 4 ----------------------------------------------------------------------
def test_not_verified_differs_from_unsupported() -> None:
    claim, result = _one(_report(verdicts=[]))
    assert claim["grounding_status"] == "unverified"
    assert claim["verification"] == "not_run"
    assert claim["verdict"] is None
    assert result["summary"]["not_verified"] == 1
    unsupported, result2 = _one(_report(verdicts=[_verdict(verdict="unsupported")]))
    # A lexical/unsupported verdict is heuristic, never an LLM verification.
    assert unsupported["verification"] == "heuristic" and result2["summary"]["heuristic"] == 1
    assert result2["summary"]["verified"] == 0


# --- 5 ----------------------------------------------------------------------
def test_weakly_supported_claim_is_hedged() -> None:
    claim, _ = _one(_report([_record(status="MIXED")], [_verdict(verdict="partially_supported")]))
    assert claim["grounding_status"] == "weakly_supported"
    assert claim["mitigation"] == "hedge"


# --- 6 + 7 ------------------------------------------------------------------
def test_contradicted_claim_is_flagged_or_dropped() -> None:
    mixed_edges = [_edge(), _edge(eid=E2, relation="opposing", verdict="contradicted")]
    claim, _ = _one(_report([_record(status="CONTRADICTED", edges=mixed_edges)], [_verdict(verdict="contradicted")]))
    assert claim["grounding_status"] == "contradicted" and claim["mitigation"] == "flag"
    dropped, _ = _one(_report([_record(status="CONTRADICTED", edges=[])], [_verdict(verdict="contradicted")]))
    assert dropped["mitigation"] == "drop"


# --- 8 ----------------------------------------------------------------------
def test_missing_evidence_reference_is_not_fabricated() -> None:
    edge = _edge(relation="insufficient_evidence", availability="missing", verdict="missing_evidence")
    claim, _ = _one(_report([_record(status="INSUFFICIENT_EVIDENCE", edges=[edge])], [_verdict(verdict="no_evidence")]))
    assert claim["grounding_status"] == "insufficient_evidence"
    assert claim["evidence_ids"] == [str(E1)]
    assert claim["urls"] == ["https://example.org/" + str(E1)]


# --- 9 + 11 -----------------------------------------------------------------
def test_malformed_and_unexpected_types_are_safe() -> None:
    broken = {
        "content": None,
        "claims": [None, 42, {"text": TEXT}],
        "claim_evidence_map": {"claims": [{"claim_text": TEXT, "evidence": [object()]}], "unmapped_claims": None},
        "verification": {"claims": ["bad", {"claim": TEXT, "verdict": None}]},
        "coverage": None,
    }
    result = build_grounding(broken, None)
    assert result["summary"]["claims_total"] == 1
    assert result["claims"][0]["grounding_status"] in STATUSES


# --- 10 + 12 ----------------------------------------------------------------
def test_empty_and_duplicate_inputs_are_safe() -> None:
    empty = build_grounding({})
    assert empty["summary"]["claims_total"] == 0 and empty["claims"] == []
    duplicate = _report([_record(), _record(cid=E2)], [_verdict(), _verdict()])
    result = _guard(duplicate)
    assert result["summary"]["claims_total"] == 1


# --- 13 ---------------------------------------------------------------------
def test_all_five_statuses_and_full_claim_coverage() -> None:
    texts = [
        "Supported claim text for grounding checks.",
        "Partially supported claim text for grounding checks.",
        "Contradicted claim text for grounding checks.",
        "Unsupported claim text for grounding checks.",
        "No evidence claim text for grounding checks.",
    ]
    verdicts = ["supported", "partially_supported", "contradicted", "unsupported", "no_evidence"]
    mapped_statuses = ["SUPPORTED", "MIXED", "CONTRADICTED", "SUPPORTED", "INSUFFICIENT_EVIDENCE"]
    records = [
        _record(text=t, cid=UUID(int=100 + i), status=mapped_statuses[i], edges=[_edge()] if i < 4 else []) for i, t in enumerate(texts)
    ]
    report = {
        "content": "\n\n".join(f"## Findings\n\n{t} [1]." for t in texts),
        "claim_evidence_map": {"claims": records, "unmapped_claims": []},
        "verification": {"claims": [_verdict(t, v) for t, v in zip(texts, verdicts)], "counts": {}},
    }
    result = _guard(report)
    assert result["statuses"] == list(STATUSES)
    assert result["summary"]["claims_total"] == len(texts)
    assert {c["grounding_status"] for c in result["claims"]} == set(STATUSES)
    assert all(c["grounding_status"] in STATUSES for c in result["claims"])


# --- 14 + no fabrication -----------------------------------------------------
def test_deterministic_and_uses_only_existing_identifiers() -> None:
    report = _report()
    assert _guard(report) == _guard(report)
    claim = _guard(report)["claims"][0]
    assert claim["claim_id"] == str(E1)
    assert claim["evidence_ids"] == [str(E1)]
    assert claim["source_ids"] == [str(S1)]


# --- 15 ---------------------------------------------------------------------
def test_bundled_grounded_and_hallucinated_cases() -> None:
    def verdicts_for(name):
        case = next(c for c in CASES if c.name == name)
        rows = []
        for extracted in extract_claims(case.report):
            evidence = [case.excerpts[n] for n in extracted.citations if n in case.excerpts]
            verdict, _, _ = heuristic_verdict(extracted.text, evidence)
            rows.append({"claim": extracted.text, "verdict": verdict, "citations": extracted.citations})
        return {"content": case.report, "verification": {"claims": rows, "counts": {}}}

    grounded = _guard(verdicts_for("grounded_complete"))
    hallucinated = _guard(verdicts_for("hallucinated_figures"))
    assert all(c["grounding_status"] in ("supported", "weakly_supported") for c in grounded["claims"])
    assert any(c["grounding_status"] in ("contradicted", "unverified", "insufficient_evidence") for c in hallucinated["claims"])


# --- 16 ---------------------------------------------------------------------
def test_existing_report_artifacts_are_not_modified() -> None:
    report = _report()
    before = deepcopy(report)
    _guard(report)
    assert report == before


# --- 17 ---------------------------------------------------------------------
def test_markdown_reflects_structured_grounding() -> None:
    result = _guard(_report([_record(status="MIXED")], [_verdict(verdict="partially_supported")]))
    md = grounding_markdown(result)
    assert "## Hallucination Guard" in md
    assert "weakly_supported" in md and "hedge" in md
    assert str(E1)[:8] in md


def _integration_state():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [E1]
    state.metadata["objective"] = "What are the benefits of SMRs?"
    state.metadata["live_findings"] = [
        {
            "kind": "web",
            "section": "Findings",
            "summary": TEXT + " [1].",
            "sources": [
                {
                    "source_id": str(S1),
                    "url": "https://example.org/1",
                    "title": "Example",
                    "retrieved_at": "2026-01-15T00:00:00+00:00",
                    "excerpt": TEXT,
                    "evidence_ids": [str(E1)],
                }
            ],
        }
    ]
    analysis = {
        "claims": [Claim(id=claim_id(RUN, TEXT, "Findings"), text=TEXT, supported_by=[E1], confidence=0.8)],
        "summary": TEXT,
        "gaps": [],
    }
    return state, analysis


# --- 18 + P5-04 / P5-06 / P8-04 regression ----------------------------------
def test_report_integration_section_placement_and_regressions() -> None:
    state, analysis = _integration_state()
    findings = deepcopy(state.metadata["live_findings"])
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    content = report["content"]
    assert "## Hallucination Guard (Advisory)" in content
    assert content.index("## Hallucination Guard (Advisory)") < content.index("## Sources")
    assert report["grounding"]["summary"]["claims_total"] >= 1
    for key in ("coverage", "claim_evidence_map", "verification", "contradictions", "critic"):
        assert key in report
    for title in ("## Evidence Coverage Report", "## Claim–Evidence Map", "## Critical Review (Advisory)"):
        assert title in content
    assert state.metadata["live_findings"] == findings


# --- failure safety ----------------------------------------------------------
def test_failure_is_sanitized_and_non_blocking(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def explode(*_args, **_kwargs):
        raise ValueError("SECRET claim text api_key=do-not-leak")

    monkeypatch.setattr(guard_module, "build_grounding", explode)
    state, analysis = _integration_state()
    with caplog.at_level("WARNING"):
        report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "grounding" not in report
    assert report["grounding_error"] == {"operation": "grounding_guard", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
    assert "SECRET" not in report["content"]
    assert "coverage" in report and "claim_evidence_map" in report and "critic" in report
