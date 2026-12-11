"""A-13 / A-16 engineering regressions: report scores and share-link defaults.

All tests are offline and deterministic; no network, model or credentials.
"""

from __future__ import annotations

import asyncio
import warnings
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from deep_research.assistant.store import AssistantStore
from deep_research.control.api import _FRAGMENT_BOOTSTRAP, build_control_app
from deep_research.control.service import DeepResearchControl
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim
from deep_research.evidence.scoring import apply_scores, claim_scores
from deep_research.rag.chunking import chunk_report
from deep_research.scale.graphrag import report_input
from tests.unit.test_p1_control_hardening import seed_stored_run

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}
REPORT: dict[str, Any] = {
    "title": "Tea",
    "content": "# Tea\n\n## Findings\nGreen tea has catechins [1].\n\n## Sources\n1. A - https://a.example\n",
    "citations": [{"number": 1, "title": "A", "url": "https://nih.gov/tea"}],
}


# ----- A-13: scores on every report -----------------------------------------------------------


def _state(*, live_findings: list[dict[str, Any]] | None = None) -> ResearchState:
    state = ResearchState(id=uuid4(), request_id=uuid4(), status="completed", iteration_number=2)
    state.metadata = {"objective": "Assess tea catechins"}
    if live_findings is not None:
        state.metadata["live_findings"] = live_findings
    return state


def test_offline_report_carries_claim_scores_key_and_keeps_existing_fields() -> None:
    state = _state()
    claim = Claim(text="Tea contains catechins.", supported_by=[uuid4()], confidence=0.9)
    report = asyncio.run(DeterministicReportAgent().generate_report(state, {"claims": [claim], "summary": "Plain offline summary."}))

    # Base and advisory fields are unchanged in shape; scores are additive.
    body = str(report["content"]).split("\n\n", 1)[-1]
    assert body.startswith("Plain offline summary.")
    assert report["title"].startswith("Research Report:")
    assert report["claims"][0]["text"] == claim.text
    assert report["iteration_count"] == 2 and report["status"] == "completed"
    for key in (
        "citation_verification",
        "source_credibility",
        "quality_evaluation",
        "freshness",
        "source_dedup",
        "coverage",
        "claim_evidence_map",
        "grounding",
        "critic",
        "contradiction_advisory",
    ):
        assert key in report, key
    assert isinstance(report["claim_scores"], list)
    assert report["citations"] == []


def test_live_report_scores_are_idempotent_and_visible_to_rag_and_graphrag() -> None:
    findings = [
        {
            "section": "Findings",
            "summary": "Green tea catechins act as antioxidants [1].",
            "sources": [{"url": "https://nih.gov/tea", "title": "NIH tea study", "excerpt": "Catechins in green tea act as antioxidants."}],
            "model_id": "offline-test-model",
        }
    ]
    state = _state(live_findings=findings)
    agent = DeterministicReportAgent()
    analysis = {"claims": [], "summary": "unused when live findings exist"}
    report = asyncio.run(agent.generate_report(state, analysis))

    scores = report["claim_scores"]
    assert scores and scores[0]["citations"] == [1]
    assert "NIH" in scores[0]["text"] or "catechins" in scores[0]["text"].lower()
    assert isinstance(report["citations"][0].get("credibility"), dict)

    # Re-running is idempotent: a second generation and an extra apply_scores
    # call do not duplicate or mutate the scores.
    again = asyncio.run(agent.generate_report(state, analysis))
    assert again["claim_scores"] == scores
    apply_scores(again)
    assert again["claim_scores"] == scores

    # The artifacts RAG chunking and GraphRAG consume are no longer empty.
    assert any(c.kind == "claim" for c in chunk_report("r1", report))
    assert report_input("r1", report)["claims"][0]["text"] == scores[0]["text"]


def test_apply_scores_reuses_existing_claim_scores_on_saved_reports() -> None:
    saved = {
        "content": "A cited statement [1].",
        "citations": [{"number": 1, "url": "https://nih.gov/tea"}],
        "claim_scores": [{"text": "Curated score", "citations": [1], "confidence": 0.9}],
    }
    out = apply_scores(saved)
    assert out is saved
    assert out["claim_scores"] == [{"text": "Curated score", "citations": [1], "confidence": 0.9}]
    assert out["citations"][0]["credibility"]["score"] > 0
    assert claim_scores("No citations here.", []) == []


# ----- A-16: fragment URL default and safer bootstrap -----------------------------------------


@pytest.fixture()
def share_client(tmp_path: Path) -> tuple[TestClient, DeepResearchControl]:
    control = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path / "cfg", assistant_db=tmp_path / "a.db")
    app = build_control_app(
        control.manager,
        control.secrets,
        admin_token=TOKEN,
        title="t",
        assistant=AssistantStore(tmp_path / "a.db"),
    )
    # SEC-07: shares now come from the report stored on an owned run.
    seed_stored_run(control, REPORT, "r1")
    return TestClient(app), control


def test_create_share_defaults_to_fragment_path_with_legacy_compat_key(
    share_client: tuple[TestClient, DeepResearchControl],
) -> None:
    client, _ = share_client
    resp = client.post("/control/runs/r1/shares", json={"report": REPORT}, headers=H)
    assert resp.status_code == 201
    data = resp.json()
    token = data["path"].split("#token=")[1]

    assert data["path"] == f"/share/{data['id']}?frag=1#token={token}"
    assert "?token=" not in data["path"]
    assert data["fragment_path"] == data["path"]
    assert data["legacy_path"] == f"/share/{data['id']}?token={token}"

    # Both forms remain viewable, but the default form serves the bootstrap
    # first so the token stays out of server logs.
    bootstrap = client.get(data["path"])
    assert bootstrap.status_code == 200 and "Opening shared report" in bootstrap.text
    assert "Green tea has catechins" not in bootstrap.text

    view = client.get(f"/share/{data['id']}?view=1", headers={"X-Share-Token": token})
    assert view.status_code == 200 and "Green tea has catechins" in view.text

    legacy = client.get(data["legacy_path"])
    assert legacy.status_code == 200 and "Green tea has catechins" in legacy.text


def test_fragment_bootstrap_uses_dom_replacement_not_document_write() -> None:
    assert "location.hash.slice(1)" in _FRAGMENT_BOOTSTRAP
    assert "X-Share-Token" in _FRAGMENT_BOOTSTRAP
    assert "?view=1" in _FRAGMENT_BOOTSTRAP
    assert "document.write" not in _FRAGMENT_BOOTSTRAP
    assert "document.open" not in _FRAGMENT_BOOTSTRAP
    assert "DOMParser" in _FRAGMENT_BOOTSTRAP
    assert "replaceChildren" in _FRAGMENT_BOOTSTRAP
    assert "textContent" in _FRAGMENT_BOOTSTRAP
