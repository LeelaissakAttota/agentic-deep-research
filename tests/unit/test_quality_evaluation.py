"""P5-05: deterministic, separately assertable quality dimensions."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import quality_evaluation as module
from deep_research.verification.quality_evaluation import (
    build_quality_evaluation,
    quality_evaluation_markdown,
)

RUN = UUID("aaaa1111-bbbb-4ccc-8ddd-eeeeeeeeeeee")
SID = UUID("bbbb1111-bbbb-4ccc-8ddd-eeeeeeeeeeee")
EID = UUID("cccc1111-bbbb-4ccc-8ddd-eeeeeeeeeeee")
TEXT = "Community solar programs lower household energy costs in pilot regions."


def _report():
    return {
        "content": TEXT,
        "citations": [{"number": n, "url": f"https://site{n}.org/a", "source_id": str(uuid4())} for n in range(1, 4)],
        "coverage": {
            "questions": [
                {"question": "q1", "status": "answered"},
                {"question": "q2", "status": "unanswered"},
            ]
        },
        "claim_evidence_map": {
            "claims": [
                {"claim_id": str(EID), "evidence": [{"evidence_id": str(EID), "relation": "supporting"}]},
            ]
        },
        "grounding": {"claims": [{"claim_id": str(EID), "mitigation": "none"}]},
        "verification": {"claims": [{"claim": TEXT, "verdict": "supported"}]},
        "critic": {"weakest_claims": []},
    }


def _dim(result, name):
    return next(d for d in result["dimensions"] if d["name"] == name)


def test_dimensions_are_individually_assertable() -> None:
    result = build_quality_evaluation(_report())
    assert {d["name"] for d in result["dimensions"]} == {
        "completeness",
        "evidence_strength",
        "source_diversity",
        "unsupported_claims",
        "reasoning_quality",
    }
    assert _dim(result, "completeness")["level"] == "medium"
    assert _dim(result, "evidence_strength")["level"] == "high"
    assert _dim(result, "source_diversity")["level"] == "high"
    assert _dim(result, "unsupported_claims")["level"] == "medium"
    assert _dim(result, "reasoning_quality")["level"] == "high"


def test_low_levels_and_unsupported_claim_ids() -> None:
    report = _report()
    report["grounding"]["claims"][0]["mitigation"] = "drop"
    report["critic"]["weakest_claims"] = [{"claim_id": str(EID), "status": "CONTRADICTED"}]
    result = build_quality_evaluation(report)
    assert _dim(result, "unsupported_claims")["level"] == "low"
    assert _dim(result, "reasoning_quality")["level"] == "low"
    assert result["unsupported_claim_ids"] == [str(EID)]


def test_unknown_levels_on_missing_data() -> None:
    result = build_quality_evaluation({})
    assert all(d["level"] == "unknown" for d in result["dimensions"])
    assert result["unsupported_claim_ids"] == []


def test_no_overall_numeric_score_and_rubric_documented() -> None:
    result = build_quality_evaluation(_report())
    assert "score" not in result
    assert all("rubric" in d and d["rubric"] for d in result["dimensions"])


def test_pure_deterministic_and_markdown() -> None:
    report = _report()
    before = deepcopy(report)
    first = build_quality_evaluation(report)
    assert report == before and first == build_quality_evaluation(report)
    md = quality_evaluation_markdown(first)
    assert "## Research Quality Evaluation (Advisory)" in md
    assert "completeness" in md and "no overall score" in md


def _integration_state():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [EID]
    state.metadata.update(
        {
            "objective": "Does community solar lower costs?",
            "live_findings": [
                {
                    "kind": "web",
                    "section": "Findings",
                    "summary": TEXT[:-1] + " [1].",
                    "sources": [{"source_id": str(SID), "url": "https://site.org/a", "title": "Solar study", "excerpt": TEXT}],
                }
            ],
        }
    )
    analysis = {
        "claims": [Claim(id=claim_id(RUN, TEXT, "Findings"), text=TEXT, supported_by=[EID], confidence=0.8)],
        "summary": TEXT,
        "gaps": [],
    }
    return state, analysis


def test_report_integration_and_fail_safe(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    state, analysis = _integration_state()
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "quality_evaluation" in report
    assert "## Research Quality Evaluation (Advisory)" in report["content"]

    def explode(*_args, **_kwargs):
        raise ValueError("SECRET api_key=do-not-leak")

    monkeypatch.setattr(module, "build_quality_evaluation", explode)
    with caplog.at_level("WARNING"):
        failed = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "quality_evaluation" not in failed
    assert failed["quality_evaluation_error"] == {"operation": "quality_evaluation", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
