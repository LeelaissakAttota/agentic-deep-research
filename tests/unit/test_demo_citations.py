"""Offline demo: synthetic fixture citations with working, fail-closed H5 checks.

Everything here is offline and free: no search provider, model or live URL is
contacted. The demo banner and the synthetic labels are part of the contract.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from uuid import uuid4

from deep_research.api.research_service import ResearchApplication, ResearchSubmission
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.demo import DEMO_BANNER
from deep_research.demo.scenarios import run_demo_scenarios
from deep_research.demo.sources import (
    demo_live_findings,
    fixture_directory,
    load_demo_sources,
)
from deep_research.domain.research.research_state import ResearchState
from deep_research.verification.grounding_guard import build_grounding

ROOT = Path(__file__).resolve().parents[2]


def _offline_report(objective: str = "Assess reliability of grid-scale storage") -> dict[str, Any]:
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
    assert response.synthetic is True
    assert response.research_mode == "offline"
    assert response.report is not None
    return response.report


# ----- fixtures -----------------------------------------------------------------------------------


def test_fixture_directory_and_sources_are_synthetic_and_labelled() -> None:
    assert fixture_directory() == ROOT / "examples" / "demo_sources"
    sources = load_demo_sources()
    assert len(sources) >= 3
    for entry in sources:
        assert entry["synthetic"] is True
        assert "DEMO" in str(entry["notice"]).upper()
        assert all(isinstance(entry[key], str) and entry[key].strip() for key in ("title", "url", "snippet", "claim"))
        assert entry["url"].startswith("https://example.com/")
        assert "SYNTHETIC DEMO DATA" in entry["snippet"]
    assert any(entry.get("excerpt_available") is False for entry in sources)


def test_demo_findings_number_claims_and_keep_stable_ids() -> None:
    findings = demo_live_findings()
    assert len(findings) == 1
    finding = findings[0]
    assert finding["notice"] == DEMO_BANNER
    assert finding["research_mode"] == "offline"
    sources = finding["sources"]
    assert len(sources) == len(load_demo_sources())
    assert len({source["source_id"] for source in sources}) == len(sources)
    for number, source in enumerate(sources, start=1):
        assert source["url"].startswith("https://example.com/")
        assert len(source["evidence_ids"]) == 1
        assert f"[{number}]" in finding["summary"]
    # One fixture deliberately withholds its excerpt: fail-closed demo case.
    assert any("excerpt" not in source for source in sources)


# ----- end-to-end offline path ---------------------------------------------------------------------


def test_offline_report_has_citations_with_urls_and_mixed_h5_verdicts() -> None:
    report = _offline_report()
    citations = report["citations"]
    assert len(citations) > 0
    assert all(citation["url"].startswith("https://example.com/") for citation in citations)
    assert all(citation["title"] for citation in citations)
    assert str(report["content"]).startswith(f"**{DEMO_BANNER}**")
    assert report["synthetic"] is True and report["research_mode"] == "offline"
    # Provenance comes from the rendered synthetic citations, never a live provider.
    assert report["metadata"]["search_providers"] == ["demo_synthetic"]

    counts = report["verification"]["counts"]
    assert counts["supported"] >= 1
    assert counts["unsupported"] + counts["no_evidence"] >= 1
    assert counts["unverified"] == 0  # offline heuristic is not a failed judge
    assert report["grounding"]["summary"]["supported"] >= 1
    assert report["grounding"]["summary"]["insufficient_evidence"] >= 1
    assert report["claim_evidence_map"]["summary"]["sources_resolved"] >= 1
    # The nine placeholder claims stay honest: they still have no real evidence.
    assert report["claim_evidence_map"]["summary"]["missing_evidence_refs"] >= 1


def test_demo_scenarios_each_carry_citations() -> None:
    settings = Settings(
        _env_file=None,
        research_mode="offline",
        ephemeral_session_repository=True,
        long_term_memory="off",
        self_improvement=False,
    )
    responses = asyncio.run(
        run_demo_scenarios(
            [
                "Reliability of grid-scale battery storage",
                "Evidence needs for responsible multimodal research",
            ],
            settings=settings,
        )
    )
    assert len(responses) == 2
    for response in responses:
        assert response.status == "completed", response.error
        assert response.report is not None
        assert len(response.report["citations"]) > 0


# ----- H5 fail-closed -----------------------------------------------------------------------------


def test_h5_no_evidence_claim_fails_closed() -> None:
    """A cited claim whose source has no excerpt stays insufficient, never supported."""
    state = ResearchState(request_id=uuid4())
    state.metadata["live_findings"] = [
        {
            "kind": "web",
            "section": "Synthetic Demo Findings",
            "summary": "Independent auditors confirmed zero safety incidents at every monitored site [1].",
            "sources": [
                {
                    "source_id": "demo-source-without-excerpt",
                    "url": "https://example.com/records/safety-audit-register-2025",
                    "title": "Safety audit register (synthetic, excerpt withheld)",
                }
            ],
        }
    ]
    report = asyncio.run(DeterministicReportAgent().generate_report(state, {"claims": []}))
    row = report["verification"]["claims"][0]
    assert row["verdict"] == "no_evidence"
    assert row["verified"] is False
    assert report["verification"]["counts"]["no_evidence"] == 1
    assert report["verification"]["support_score"] == 0.0
    grounding = build_grounding(report, state)
    item = next(c for c in grounding["claims"] if c["claim_text"] == row["claim"])
    assert item["grounding_status"] == "insufficient_evidence"
    assert item["mitigation"] == "flag"


# ----- launcher health probe -----------------------------------------------------------------------


def test_start_dashboard_health_probe_uses_control_health() -> None:
    script = (ROOT / "scripts" / "start-dashboard.ps1").read_text(encoding="utf-8")
    assert "function Test-ControlHealth" in script
    assert "function Wait-ControlHealth" in script
    assert '"http://127.0.0.1:$Port/control/health"' in script
    assert "if (-not (Wait-ControlHealth $ApiPort))" in script
    assert 'Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health"' not in script
    assert "Write-Host $env:DEEP_RESEARCH_CONTROL_TOKEN" not in script
