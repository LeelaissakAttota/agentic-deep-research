"""P6-05: deterministic source deduplication."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id
from deep_research.verification import source_dedup as module
from deep_research.verification.source_dedup import build_source_dedup, source_dedup_markdown

RUN = UUID("11118888-bbbb-4ccc-8ddd-eeeeeeeeeeee")
SID = UUID("22228888-bbbb-4ccc-8ddd-eeeeeeeeeeee")
EID = UUID("33338888-bbbb-4ccc-8ddd-eeeeeeeeeeee")
TEXT = "Wind power capacity grew steadily across the region during the pilot programme."


def test_identical_urls_group_with_representative_retained() -> None:
    report = {
        "citations": [
            {"number": 1, "url": "https://www.example.org/a?x=1#top", "source_id": str(SID)},
            {"number": 2, "url": "http://example.org/a", "source_id": str(SID)},
        ]
    }
    result = build_source_dedup(report)
    group = result["groups"][0]
    assert result["summary"]["duplicate_citations"] == 1
    assert group["member_numbers"] == [1, 2]
    assert group["representative_number"] == 1
    assert group["merged"] is True


def test_cross_domain_copy_groups_by_content_without_merging_distinct_sources() -> None:
    """ADR-FV-10: same content under different URLs is grouped; rewordings are not."""
    report = {
        "citations": [
            {
                "number": 1,
                "url": "https://notes.example.test/a",
                "excerpt": "Pilot solar output rose by twelve percent.",
                "source_id": "s1",
            },
            {
                "number": 2,
                "url": "https://archive.example.test/copy",
                "excerpt": "Pilot solar output rose by twelve percent.",
                "source_id": "s2",
            },
            # A reworded but distinct source must NOT be merged (no fuzzy threshold).
            {
                "number": 3,
                "url": "https://weekly.example.test/issue-9",
                "excerpt": "Solar generation increased by twelve percent during the pilot.",
                "source_id": "s3",
            },
        ]
    }
    result = build_source_dedup(report)
    assert result["summary"]["unique_fingerprints"] == 2
    assert result["summary"]["duplicate_citations"] == 1
    grouped = next(group for group in result["groups"] if group["overlap_reported"])
    assert grouped["member_numbers"] == [1, 2]
    assert sorted(grouped["match_signals"]) == sorted(
        {
            "url:notes.example.test/a",
            "url:archive.example.test/copy",
            "content:" + module._content_key("Pilot solar output rose by twelve percent."),
        }
    )
    assert all(3 not in group["member_numbers"] for group in result["groups"] if group["overlap_reported"])


def test_content_fingerprint_for_urlless_sources() -> None:
    report = {
        "citations": [
            {"number": 1, "excerpt": "Same   source text with spacing."},
            {"number": 2, "excerpt": "same source text with spacing"},
        ]
    }
    result = build_source_dedup(report)
    assert result["summary"]["unique_fingerprints"] == 1
    assert result["groups"][0]["basis"] == "content"


def test_contradicting_sources_are_not_silently_merged() -> None:
    report = {
        "citations": [
            {"number": 1, "url": "https://example.org/a", "source_id": str(SID)},
            {"number": 2, "url": "http://example.org/a", "source_id": str(SID)},
        ],
        "claim_evidence_map": {
            "claims": [
                {
                    "claim_id": str(EID),
                    "evidence": [{"source_id": str(SID), "relation": "opposing"}],
                }
            ]
        },
    }
    group = build_source_dedup(report)["groups"][0]
    assert group["contradictory"] is True
    assert group["overlap_reported"] is True
    assert group["merged"] is False


def test_deterministic_pure_empty_and_markdown() -> None:
    report = {"citations": [{"number": 1, "url": "https://example.org/a"}, {"number": 2, "url": "https://other.org/b"}]}
    before = deepcopy(report)
    first = build_source_dedup(report)
    assert report == before
    assert first == build_source_dedup(report)
    assert build_source_dedup({})["summary"]["citations_reviewed"] == 0
    md = source_dedup_markdown(first)
    assert "## Source Deduplication (Advisory)" in md


def _integration_state():
    state = ResearchState(id=RUN, request_id=uuid4())
    state.gathered_evidence = [EID]
    state.metadata.update(
        {
            "objective": "How did wind capacity change?",
            "live_findings": [
                {
                    "kind": "web",
                    "section": "Findings",
                    "summary": TEXT[:-1] + " [1].",
                    "sources": [{"source_id": str(SID), "url": "https://example.org/a", "title": "Wind report", "excerpt": TEXT}],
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
    assert "source_dedup" in report and "## Source Deduplication (Advisory)" in report["content"]

    def explode(*_args, **_kwargs):
        raise ValueError("SECRET api_key=do-not-leak")

    monkeypatch.setattr(module, "build_source_dedup", explode)
    with caplog.at_level("WARNING"):
        failed = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert "source_dedup" not in failed
    assert failed["source_dedup_error"] == {"operation": "source_dedup", "error_type": "ValueError"}
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
