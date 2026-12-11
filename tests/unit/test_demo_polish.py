"""Offline demo polish: fixture selection, layer consistency and CLI output.

All tests are offline and free. They pin the fail-closed behaviour while
checking that advisory layers agree with H5 instead of silently overriding it.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any
from uuid import uuid4

import pytest

from deep_research import demo
from deep_research.api.research_service import ResearchApplication, ResearchRunResponse, ResearchSubmission
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.demo.scenarios import format_markdown_report, main
from deep_research.demo.sources import demo_live_findings, fixture_sets, select_fixture_set
from deep_research.domain.research.research_state import ResearchState
from deep_research.verification.fact_check import extract_claims

RECRUITMENT = "Impact of AI on recruitment in India"


def _offline_report(objective: str) -> dict[str, Any]:
    app = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="offline",
            ephemeral_session_repository=True,
            long_term_memory="off",
            self_improvement=False,
        )
    )
    response = asyncio.run(app.submit(ResearchSubmission(objective=objective)))
    assert response.status == "completed", response.error
    assert response.report is not None
    return response.report


# ----- fixture set selection -----------------------------------------------------------------------


def test_fixture_sets_are_synthetic_and_balanced() -> None:
    sets = fixture_sets()
    assert [item.name for item in sets] == ["grid_storage", "ai_recruitment"]
    assert sets[0].is_default
    for item in sets:
        assert len(item.entries) == 4
        assert all(entry["synthetic"] is True for entry in item.entries)
        assert sum(entry.get("excerpt_available") is not False for entry in item.entries) == 3
        assert sum(entry.get("excerpt_available") is False for entry in item.entries) == 1
        assert all(str(entry["url"]).startswith("https://example.com/") for entry in item.entries)


def test_fixture_selection_is_deterministic_and_defaults() -> None:
    assert select_fixture_set(None).name == "grid_storage"  # type: ignore[union-attr]
    assert select_fixture_set("").name == "grid_storage"  # type: ignore[union-attr]
    assert select_fixture_set(RECRUITMENT).name == "ai_recruitment"
    assert select_fixture_set("Reliability of grid battery storage").name == "grid_storage"
    assert select_fixture_set("AI hiring in India", fixture_sets()).name == "ai_recruitment"
    assert demo_live_findings(RECRUITMENT)[0]["fixture_set"] == "ai_recruitment"
    assert demo_live_findings()[0]["fixture_set"] == "grid_storage"


def test_recruitment_objective_uses_recruitment_citations() -> None:
    report = _offline_report(RECRUITMENT)
    citations = report["citations"]
    assert len(citations) == 4
    assert all("example.com" in citation["url"] for citation in citations)
    assert any("ai-resume-screening-india" in citation["url"] for citation in citations)
    assert any("hiring-fairness-audit" in citation["url"] for citation in citations)
    assert report["verification"]["counts"]["supported"] == 2
    assert report["verification"]["counts"]["unsupported"] == 1
    assert report["verification"]["counts"]["no_evidence"] == 1


# ----- advisory layers agree with H5, without weakening fail-closed ---------------------------------


def test_citation_verification_agrees_with_h5_and_fails_closed() -> None:
    report = _offline_report(RECRUITMENT)
    rows = {row["verdict"]: row for row in report["citation_verification"]["claims"]}
    assert set(rows) == {"supported", "unsupported", "no_evidence"}
    assert rows["supported"]["status"] in ("verified", "unverified")
    assert not any("no mapped evidence link" in reason for reason in rows["supported"]["reasons"])
    for verdict in ("unsupported", "no_evidence"):
        assert rows[verdict]["status"] == "unverified"
    h5 = {row["verdict"]: row for row in report["verification"]["claims"]}
    # The offline heuristic is advisory: never presented as LLM-verified.
    assert h5["supported"]["verified"] is False
    assert h5["unsupported"]["verified"] is False
    assert h5["no_evidence"]["verified"] is False
    assert report["citation_verification"]["summary"]["verified"] == 0
    assert report["citation_verification"]["summary"]["unverified"] >= 2


def test_advisory_reason_is_not_reparsed_as_a_claim() -> None:
    report = _offline_report(RECRUITMENT)
    content = str(report["content"])
    assert "citation [3] is not relevant to the claim text" in content  # advisory reason is shown
    for key in ("claim_evidence_map", "grounding"):
        texts = [str(row.get("claim_text")) for row in report[key]["claims"]]
        assert not any("citation is not relevant to the claim text" in text for text in texts)
    extracted = [item.text for item in extract_claims(content)]
    assert not any("citation is not relevant to the claim text" in text for text in extracted)


# ----- freshness / quality consistency ----------------------------------------------------------------


def test_freshness_basis_matches_the_no_timestamp_branch() -> None:
    report = _offline_report(RECRUITMENT)
    assert report["freshness"]["reference_time"] == "2000-01-01T00:00:00+00:00"
    assert report["freshness"]["reference_basis"] == "fixed offline epoch (no timestamped sources)"


def test_quality_completeness_reads_the_built_coverage() -> None:
    report = _offline_report(RECRUITMENT)
    completeness = next(d for d in report["quality_evaluation"]["dimensions"] if d["name"] == "completeness")
    assert completeness["level"] == "low"
    assert "no research questions were recorded" not in completeness["reason"]
    assert len(report["coverage"]["questions"]) == 3
    assert all(q["text"] for q in report["coverage"]["questions"])
    assert len(completeness["evidence"]) == 3


# ----- CLI output -----------------------------------------------------------------------------------------


def test_format_markdown_report_prints_content_plus_three_summary_lines() -> None:
    report: dict[str, Any] = {
        "content": "**DEMO – synthetic data, not real research**\n\nFindings [1].",
        "citations": [{"number": 1, "url": "https://example.com/a"}],
        "verification": {"counts": {"supported": 1, "no_evidence": 1}},
        "synthetic": True,
        "research_mode": "offline",
    }
    rendered = format_markdown_report(report)
    lines = rendered.splitlines()
    assert lines[:3] == ["**DEMO – synthetic data, not real research**", "", "Findings [1]."]
    assert lines[-3:] == [
        "Citations: 1",
        "Verdicts: supported=1, no_evidence=1",
        "Mode: synthetic/offline",
    ]


@pytest.mark.parametrize(
    "argv,expected",
    [
        ([], "json"),
        (["--format", "markdown"], "markdown"),
    ],
)
def test_main_format_flag_keeps_json_default(
    argv: list[str],
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = {
        "content": "Demo body [1].",
        "citations": [{"number": 1, "url": "https://example.com/a"}],
        "verification": {"counts": {"supported": 1}},
        "synthetic": True,
        "research_mode": "offline",
    }
    response = ResearchRunResponse(
        session_id=uuid4(),
        request_id=uuid4(),
        status="completed",
        report=report,
        synthetic=True,
        research_mode="offline",
    )

    async def fake_run(*_args: Any, **_kwargs: Any) -> list[ResearchRunResponse]:
        return [response]

    monkeypatch.setattr(demo.scenarios, "run_demo_scenarios", fake_run)
    monkeypatch.setattr(sys, "argv", ["deep_research.demo", *argv])
    main()
    out = capsys.readouterr().out
    if expected == "json":
        payload = json.loads(out)
        assert payload[0]["report"]["content"] == "Demo body [1]."
    else:
        lines = out.splitlines()
        assert "Demo body [1]." in lines
        assert lines[-3:] == ["Citations: 1", "Verdicts: supported=1", "Mode: synthetic/offline"]


def test_report_agent_still_fails_closed_for_no_evidence() -> None:
    state = ResearchState(request_id=uuid4())
    state.metadata["live_findings"] = [
        {
            "kind": "web",
            "section": "Synthetic Demo Findings",
            "summary": "Independent auditors confirmed zero safety incidents at every monitored site [1].",
            "sources": [{"source_id": "s", "url": "https://example.com/a", "title": "Withheld"}],
        }
    ]
    report = asyncio.run(DeterministicReportAgent().generate_report(state, {"claims": []}))
    assert report["verification"]["claims"][0]["verdict"] == "no_evidence"
    assert report["citation_verification"]["claims"][0]["status"] == "unverified"
