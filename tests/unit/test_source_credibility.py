"""P5-01: traceable, rubric-based source credibility (no invented scores)."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import source_credibility as module
from deep_research.verification.source_credibility import (
    build_source_credibility,
    source_credibility_markdown,
)

RUN = UUID("12345678-aaaa-4bbb-8ccc-dddddddddddd")
SID = UUID("22345678-aaaa-4bbb-8ccc-dddddddddddd")
EID = UUID("32345678-aaaa-4bbb-8ccc-dddddddddddd")
TEXT = "Solar desalination reduces freshwater scarcity in coastal regions."


def _citation(**overrides):
    row = {"number": 1, "url": "https://example.org/paper", "title": "Desalination study"}
    row.update(overrides)
    return row


def test_well_supported_with_traceable_signals() -> None:
    result = build_source_credibility(
        {
            "citations": [
                _citation(
                    primary_source=True,
                    authors=["A. Researcher", "B. Scientist"],
                    venue="Journal of Water Research",
                    year=2025,
                    kind="academic",
                )
            ]
        }
    )
    source = result["sources"][0]
    assert source["status"] == "well_supported"
    fields = {s["field"] for s in source["signals"] if s["sufficient_alone"]}
    assert {"primary_source", "authors", "venue", "kind"} <= fields
    assert all(s["source"] == "citations[1]" for s in source["signals"])


def test_single_signal_is_limited() -> None:
    result = build_source_credibility({"citations": [_citation(authors=["A. Researcher"])]})
    assert result["sources"][0]["status"] == "limited"


def test_domain_only_is_insufficient() -> None:
    result = build_source_credibility({"citations": [_citation()]})
    assert result["sources"][0]["status"] == "insufficient_metadata"
    assert result["domain_only_is_sufficient"] is False
    assert result["sources"][0]["domain_tier_context_only"] is True
    assert _no_numeric_score(result)


def test_missing_metadata_is_safe() -> None:
    result = build_source_credibility({"citations": [{"number": 1, "title": "Untitled"}]})
    assert result["sources"][0]["signals"] == []
    assert result["sources"][0]["status"] == "insufficient_metadata"


def test_malformed_citations_ignored() -> None:
    result = build_source_credibility({"citations": [None, 42, "bad", _citation()]})
    assert result["summary"]["sources_reviewed"] == 1
    assert build_source_credibility({})["summary"]["sources_reviewed"] == 0


def _no_numeric_score(obj, key="score") -> bool:
    if isinstance(obj, Mapping):
        return key not in obj and all(_no_numeric_score(v, key) for v in obj.values())
    if isinstance(obj, list):
        return all(_no_numeric_score(v, key) for v in obj)
    return True


from collections.abc import Mapping  # noqa: E402


def test_pure_deterministic_and_rubric_documented() -> None:
    report = {"citations": [_citation(primary_source=True, year=2024)]}
    before = deepcopy(report)
    first = build_source_credibility(report)
    assert report == before
    assert first == build_source_credibility(report)
    assert "Domain-tier" in first["rubric"]
    assert _no_numeric_score(first)


def test_markdown_lists_traceable_fields() -> None:
    result = build_source_credibility({"citations": [_citation(authors=["A. Researcher"], year=2024)]})
    md = source_credibility_markdown(result)
    assert "## Source Credibility (Advisory)" in md
    assert "authors" in md and "year" in md


def _integration_state():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [EID]
    state.metadata.update(
        {
            "objective": "What reduces water scarcity?",
            "live_findings": [
                {
                    "kind": "web",
                    "section": "Findings",
                    "summary": TEXT[:-1] + " [1].",
                    "sources": [
                        {
                            "source_id": str(SID),
                            "url": "https://example.org/paper",
                            "title": "Desalination study",
                            "excerpt": TEXT,
                            "primary_source": True,
                            "authors": ["A. Researcher"],
                            "year": 2025,
                            "kind": "academic",
                        }
                    ],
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


def test_report_integration_section_and_fail_safe(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    state, analysis = _integration_state()
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert report["source_credibility"]["summary"]["sources_reviewed"] == 1
    assert "## Source Credibility (Advisory)" in report["content"]
    assert report["content"].index("## Source Credibility (Advisory)") < report["content"].index("## Sources")

    def explode(*_args, **_kwargs):
        raise ValueError("SECRET api_key=do-not-leak")

    monkeypatch.setattr(module, "build_source_credibility", explode)
    with caplog.at_level("WARNING"):
        failed = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "source_credibility" not in failed
    assert failed["source_credibility_error"] == {"operation": "source_credibility", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
