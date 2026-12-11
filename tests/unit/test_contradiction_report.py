"""P5-03: advisory contradiction section preserves both sides with evidence ids.

Deterministic and offline; no network, model or credentials.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim
from deep_research.verification.contradictions import (
    build_contradictions,
    contradictions_report_markdown,
)

CLAIM_A = "Small modular reactors are safe for urban grids."
CLAIM_B = "Small modular reactors are unsafe for urban grids."
EV_A = "evidence-reactor-alpha"
EV_B = "evidence-reactor-beta"


def _report() -> dict[str, object]:
    return {
        "claims": [
            {"id": "claim-a", "text": CLAIM_A, "evidence_ids": [EV_A]},
            {"id": "claim-b", "text": CLAIM_B, "evidence_ids": [EV_B]},
        ]
    }


def test_two_conflicting_claims_both_appear_with_evidence_ids() -> None:
    bundle = build_contradictions(_report())  # type: ignore[arg-type]

    assert bundle["advisory"] is True
    assert bundle["blocking"] is False
    assert bundle["summary"]["conflict_count"] == 1
    assert bundle["summary"]["both_sides_preserved"] is True
    assert bundle["summary"]["evidence_ids_preserved"] is True
    item = bundle["items"][0]
    assert item["kind"] == "cross_source"
    assert [side["claim_text"] for side in item["sides"]] == [CLAIM_A, CLAIM_B]
    assert [side["claim_id"] for side in item["sides"]] == ["claim-a", "claim-b"]
    assert [side["evidence_ids"] for side in item["sides"]] == [[EV_A], [EV_B]]

    markdown = contradictions_report_markdown(bundle)
    assert CLAIM_A in markdown and CLAIM_B in markdown
    assert EV_A in markdown and EV_B in markdown
    assert "no claim is merged or rewritten" in markdown


def test_no_contradiction_emits_no_section() -> None:
    bundle = build_contradictions({"claims": [{"id": "only", "text": CLAIM_A, "evidence_ids": [EV_A]}]})  # type: ignore[arg-type]

    assert bundle["summary"]["conflict_count"] == 0
    assert bundle["items"] == []
    assert "No contradictions detected" in contradictions_report_markdown(bundle)

    state = ResearchState(request_id=UUID(int=7))
    report = asyncio.run(
        DeterministicReportAgent().generate_report(
            state,
            {"summary": "A short summary.", "claims": [Claim(text=CLAIM_A, supported_by=[UUID(int=101)])]},
        )
    )
    assert "Contradictions and disagreements (Advisory)" not in report["content"]
    assert report["contradiction_advisory"]["summary"]["conflict_count"] == 0
    assert report["contradiction_advisory"]["markdown_inserted"] is False


def test_report_agent_emits_advisory_section_without_rewriting_claims() -> None:
    state = ResearchState(request_id=UUID(int=7))
    analysis = {
        "summary": "A short summary.",
        "claims": [
            Claim(id=UUID(int=11), text=CLAIM_A, supported_by=[UUID(int=101)]),
            Claim(id=UUID(int=12), text=CLAIM_B, supported_by=[UUID(int=102)]),
        ],
    }
    report = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))

    advisory = report["contradiction_advisory"]
    assert advisory["summary"]["conflict_count"] == 1
    assert advisory["markdown_inserted"] is True
    assert "## Contradictions and disagreements (Advisory)" in report["content"]
    assert CLAIM_A in report["content"] and CLAIM_B in report["content"]
    assert str(UUID(int=101)) in report["content"] and str(UUID(int=102)) in report["content"]


def test_contradiction_bundle_is_deterministic() -> None:
    first = build_contradictions(_report())  # type: ignore[arg-type]
    second = build_contradictions(_report())  # type: ignore[arg-type]

    assert first == second
    assert contradictions_report_markdown(first) == contradictions_report_markdown(second)

    state = ResearchState(request_id=UUID(int=7))
    analysis = {
        "summary": "A short summary.",
        "claims": [
            Claim(id=UUID(int=11), text=CLAIM_A, supported_by=[UUID(int=101)]),
            Claim(id=UUID(int=12), text=CLAIM_B, supported_by=[UUID(int=102)]),
        ],
    }
    a = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    b = asyncio.run(DeterministicReportAgent().generate_report(state, analysis))
    assert a["content"] == b["content"]
