"""P6-03: deterministic freshness and timestamp validation."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import freshness as module
from deep_research.verification.freshness import build_freshness, freshness_markdown

RUN = UUID("11119999-bbbb-4ccc-8ddd-eeeeeeeeeeee")
SID = UUID("22229999-bbbb-4ccc-8ddd-eeeeeeeeeeee")
EID = UUID("33339999-bbbb-4ccc-8ddd-eeeeeeeeeeee")
TEXT = "Urban tree canopy expansion lowers summer temperatures in pilot districts."


def _citation(**extra):
    row = {"number": 1, "url": "https://city.org/study", "title": "Urban study",
           "published_at": "2025-01-15T00:00:00+00:00"}
    row.update(extra)
    return row


def test_undated_source_is_flagged() -> None:
    result = build_freshness({"citations": [{"number": 1, "title": "Undated"}]})
    assert result["sources"][0]["label"] == "undated"
    assert result["flagged"] == [1]
    assert result["sources"][0]["timestamp"] is None


def test_stale_source_uses_documented_reference() -> None:
    result = build_freshness({"citations": [_citation()]}, reference_time="2026-06-01T00:00:00+00:00",
                             stale_days=100)
    assert result["sources"][0]["label"] == "stale"
    assert result["sources"][0]["age_days"] > 100
    assert result["reference_basis"] == "caller-supplied"
    assert result["stale_after_days"] == 100


def test_fresh_and_time_sensitive_labels() -> None:
    fresh = build_freshness({"citations": [_citation(published_at="2026-05-01T00:00:00+00:00")]},
                            reference_time="2026-05-20T00:00:00+00:00")
    assert fresh["sources"][0]["label"] == "fresh"
    sensitive = build_freshness({"citations": [_citation(kind="news", published_at="2026-05-19T00:00:00+00:00")]},
                                reference_time="2026-05-20T00:00:00+00:00")
    assert sensitive["sources"][0]["label"] == "time_sensitive"


def test_year_only_timestamp_and_malformed_fields() -> None:
    result = build_freshness({"citations": [_citation(published_at="not-a-date", year="2024")]},
                             reference_time="2026-01-01T00:00:00+00:00")
    assert result["sources"][0]["timestamp_field"] == "year"
    assert result["sources"][0]["label"] == "stale"


def test_default_reference_is_deterministic() -> None:
    report = {"citations": [_citation(), {"number": 2, "published_at": "2026-03-01T00:00:00+00:00"}]}
    first = build_freshness(report)
    assert first == build_freshness(report)
    assert first["reference_basis"] == "newest report timestamp (offline default)"
    assert first["reference_time"].startswith("2026-03-01")


def test_pure_empty_and_markdown() -> None:
    report = {"citations": [_citation()]}
    before = deepcopy(report)
    result = build_freshness(report)
    assert report == before
    assert build_freshness({})["summary"]["sources_reviewed"] == 0
    md = freshness_markdown(result)
    assert "## Data Freshness (Advisory)" in md and "Reference time" in md


def _integration_state():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [EID]
    state.metadata.update({"objective": "Does urban tree canopy cool districts?",
                           "live_findings": [{"kind": "web", "section": "Findings",
                                              "summary": TEXT[:-1] + " [1].",
                                              "sources": [{"source_id": str(SID), "url": "https://city.org/study",
                                                           "title": "Urban study", "excerpt": TEXT,
                                                           "retrieved_at": "2026-05-01T00:00:00+00:00"}]}]})
    analysis = {"claims": [Claim(id=claim_id(RUN, TEXT, "Findings"), text=TEXT,
                                 supported_by=[EID], confidence=0.8)],
                "summary": TEXT, "gaps": []}
    return state, analysis


def test_report_integration_and_fail_safe(monkeypatch: pytest.MonkeyPatch,
                                          caplog: pytest.LogCaptureFixture) -> None:
    state, analysis = _integration_state()
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "freshness" in report and "## Data Freshness (Advisory)" in report["content"]

    def explode(*_args, **_kwargs):
        raise ValueError("SECRET api_key=do-not-leak")

    monkeypatch.setattr(module, "build_freshness", explode)
    with caplog.at_level("WARNING"):
        failed = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "freshness" not in failed
    assert failed["freshness_error"] == {"operation": "freshness", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
