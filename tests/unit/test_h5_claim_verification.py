"""H5: claim verification is on by default and fails closed (mocks only, no network)."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.domain.research.research_state import ResearchState
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.verification.fact_check import ClaimVerifier, extract_claims, verification_markdown

EVIDENCE = "Small modular reactors produce up to 300 MW of electricity per unit."
CONTENT = "Small modular reactors produce up to 300 MW per unit [1]."


class FakeGateway(ModelGateway):
    """Deterministic, offline gateway: replies are canned strings or exceptions."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.prompts.append(request.prompt)
        reply = self.replies.pop(0) if self.replies else '{"verdict": "supported", "confidence": 0.9}'
        if isinstance(reply, BaseException):
            raise reply
        return ModelResponse(text=reply, model_id="fake/free-model:free")

    async def health_check(self) -> bool:
        return True


def _report(gateway: FakeGateway, *, enabled: bool | None = True) -> dict[str, Any]:
    state = ResearchState(request_id=uuid4())
    state.metadata["live_findings"] = [
        {
            "kind": "web",
            "section": "Fundamentals",
            "summary": CONTENT,
            "sources": [{"source_id": "s1", "url": "https://example.org/smr", "title": "SMR", "excerpt": EVIDENCE}],
        }
    ]
    agent = DeterministicReportAgent(
        verifier=ClaimVerifier(gateway),
        claim_verification_enabled=enabled,
    )
    return asyncio.run(agent.generate_report(state, {"claims": []}))


def _row(report: dict[str, Any]) -> dict[str, Any]:
    rows = report["verification"]["claims"]
    assert len(rows) == 1
    return rows[0]


def test_batch_verifier_judges_five_claims_in_one_call() -> None:
    reply = json.dumps({"results": [{"verdict": "supported", "confidence": 0.9, "rationale": "ok"} for _ in range(5)]})
    gateway = FakeGateway(reply)
    claims = extract_claims(
        "Alpha result is confirmed here [1].\nBeta result is confirmed here [1].\n"
        "Gamma result is confirmed here [1].\nDelta result is confirmed here [1].\n"
        "Epsilon result is confirmed here [1]."
    )
    result = asyncio.run(ClaimVerifier(gateway, batch_size=5, max_llm_claims=60).verify(claims, {1: EVIDENCE}))
    assert len(gateway.prompts) == 1
    assert len(result["claims"]) == 5
    assert all(row["method"].startswith("llm:") for row in result["claims"])
    assert result["counts"]["supported"] == 5


def test_h5_config_defaults_on_and_env_can_disable(monkeypatch: Any) -> None:
    assert Settings(_env_file=None).claim_verification_enabled is True
    monkeypatch.setenv("DEEP_RESEARCH_CLAIM_VERIFICATION_ENABLED", "false")
    assert Settings(_env_file=None).claim_verification_enabled is False


def test_verified_claim_is_marked_verified() -> None:
    report = _report(FakeGateway('{"verdict": "supported", "confidence": 0.9, "rationale": "stated"}'))
    row = _row(report)
    assert row["verdict"] == "supported"
    assert row["verified"] is True
    assert "✅ supported" in verification_markdown(report["verification"])


def test_unverified_claim_is_marked_unverified_never_verified() -> None:
    report = _report(FakeGateway('{"verdict": "unsupported", "confidence": 0.8, "rationale": "absent"}'))
    row = _row(report)
    assert row["verdict"] == "unsupported"
    assert row["verified"] is False
    assert report["verification"]["counts"]["unsupported"] == 1
    md = verification_markdown(report["verification"])
    assert "⚪ unsupported" in md and "✅ supported" not in md


def test_verifier_error_is_unverified_and_never_crashes() -> None:
    report = _report(FakeGateway(RuntimeError("judge down")))
    row = _row(report)
    assert row["verdict"] != "unverified"
    assert row["verified"] is False and row["advisory_only"] is True
    assert row["fallback_reason"] in ("model_error", "RuntimeError")
    assert row["unverified_reason"] == row["fallback_reason"]
    assert report["verification"]["counts"]["unverified"] == 0
    md = verification_markdown(report["verification"])
    assert "heuristic" in md.lower()


def test_verifier_timeout_is_unverified_and_never_crashes() -> None:
    report = _report(FakeGateway(asyncio.TimeoutError()))
    row = _row(report)
    assert row["verdict"] != "unverified"
    assert row["verified"] is False and row["advisory_only"] is True
    assert row["fallback_reason"] in ("timeout", "TimeoutError")
    assert row["unverified_reason"] == row["fallback_reason"]


def test_config_off_keeps_legacy_advisory_fallback() -> None:
    report = _report(FakeGateway(RuntimeError("judge down")), enabled=False)
    row = _row(report)
    assert row["verdict"] != "unverified"
    assert "verified" not in row  # legacy advisory result: no verified claim is asserted
    assert report["verification"]["verification_policy"]["enabled"] is False


def test_dashboard_badge_for_unverified_claim() -> None:
    from deep_research.dashboard.core import verification_rows

    report = _report(FakeGateway(RuntimeError("judge down")))
    rows = verification_rows(report)["rows"]
    assert len(rows) == 1 and rows[0]["label"] in ("Supported", "Unsupported")
    assert rows[0]["css"] in ("b-ok", "b-off")


def test_no_evidence_keeps_its_verdict_and_stays_out_of_support_score() -> None:
    from deep_research.verification.claim_verification_policy import apply_claim_verification_policy

    result: dict[str, Any] = {
        "claims": [{"claim": "Uncheckable", "verdict": "no_evidence", "fallback_reason": "no_evidence"}],
        "counts": {},
        "total": 1,
    }
    apply_claim_verification_policy(result, enabled=True)
    row = result["claims"][0]
    assert row["verdict"] == "no_evidence" and row["verified"] is False
    assert result["counts"]["no_evidence"] == 1
    assert result["counts"]["unverified"] == 0
    assert result["support_score"] == 0.0


def test_unverified_is_visible_in_charts_coverage_critic_and_run_labels() -> None:
    from deep_research.dashboard.core import verdict_label
    from deep_research.verification.charts import build_charts
    from deep_research.verification.coverage import _UNVERIFIED_VERDICTS, _unverified_claims
    from deep_research.verification.critic import _NEGATIVE_VERDICTS

    report = _report(FakeGateway(RuntimeError("judge down")))
    chart = next(c for c in build_charts(report) if c["id"] == "verification")
    assert any(d["label"] in ("Supported", "Unsupported") and d["value"] == 1 for d in chart["data"])
    assert verdict_label(report["verification"]["counts"])
    assert "unverified" in _UNVERIFIED_VERDICTS and "unverified" in _NEGATIVE_VERDICTS
    assert _unverified_claims(report) == []
    assert _row(report)["advisory_only"] is True


def test_h5_with_pr22_live_search_citations_is_labelled_everywhere() -> None:
    """Mocked live-search finding: #22 provider provenance plus H5 fail-closed verdict."""
    from deep_research.dashboard.core import verdict_label
    from deep_research.verification.charts import build_charts
    from deep_research.verification.coverage import _unverified_claims
    from deep_research.verification.critic import build_critic, critic_markdown
    from deep_research.verification.grounding_guard import build_grounding, grounding_markdown

    state = ResearchState(request_id=uuid4())
    state.metadata["live_findings"] = [
        {
            "objective": "Solar storage reliability",
            "summary": "Solar storage reliability improved in the field study [1].",
            "provider": "tavily",
            "search_providers": ["tavily", "duckduckgo"],
            "sources": [
                {
                    "source_id": "s1",
                    "url": "https://study.example.org/a",
                    "title": "Study",
                    "provider": "tavily",
                    "tool": "live_web_search",
                    "excerpt": EVIDENCE,
                }
            ],
        }
    ]
    agent = DeterministicReportAgent(verifier=ClaimVerifier(FakeGateway(RuntimeError("judge down"))))
    report = asyncio.run(agent.generate_report(state, {"claims": [], "summary": "x"}))

    # #22 behaviour survives the merge: provenance comes from the rendered citation.
    assert report["citations"][0]["provider"] == "tavily"
    assert "via tavily" in report["content"]
    assert report["metadata"]["search_providers"] == ["tavily"]

    row = _row(report)
    assert row["verdict"] != "unverified" and row["verified"] is False
    assert row["advisory_only"] is True
    assert "heuristic" in verification_markdown(report["verification"]).lower()
    charts = build_charts(report)
    assert any(d["value"] == 1 for c in charts if c["id"] == "verification" for d in c["data"])
    assert _unverified_claims(report)[0]["verdict"] == row["verdict"]
    assert verdict_label(report["verification"]["counts"])

    report["claim_evidence_map"] = {
        "claims": [
            {
                "claim_id": "c1",
                "claim_text": row["claim"],
                "section": "Findings",
                "overall_status": "SUPPORTED",
                "evidence": [{"evidence_id": "e1", "relation": "supporting"}],
            }
        ],
        "unmapped_claims": [],
        "summary": {"total_claims": 1},
    }
    critic = build_critic(report)
    assert critic["weakest_claims"]
    assert critic_markdown(critic)

    # A supporting evidence edge must never turn a non-LLM verdict into a verified one.
    grounding = build_grounding(report, state)
    item = next(c for c in grounding["claims"] if c["claim_text"] == row["claim"])
    assert item["verification"] != "verified"
    assert grounding["advisory"] is True
    assert "Hallucination Guard" in grounding_markdown(grounding)


def test_m5_unique_violation_sqlstate_is_409() -> None:
    """PR #24 already maps SQLSTATE 23505; confirm the shared handler still does."""
    from fastapi import FastAPI

    from deep_research.api.error_handlers import install_error_handlers, persistence_error_status
    from deep_research.persistence.contracts import PersistenceError

    exc = PersistenceError("duplicate", error_code="persistence_write_failed", details={"sqlstate": "23505"})
    assert persistence_error_status(exc) == (409, "conflict with current research state")

    app = FastAPI()
    install_error_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise exc

    with TestClient(app) as client:
        assert client.get("/boom").status_code == 409


def test_m5_conflict_does_not_leak_driver_text() -> None:
    from fastapi import FastAPI

    from deep_research.api.error_handlers import install_error_handlers
    from deep_research.persistence.contracts import PersistenceError

    marker = "never-echo-this-driver-text"
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise PersistenceError(
            f"duplicate {marker}",
            error_code="persistence_write_failed",
            details={"sqlstate": "23505"},
        )

    with TestClient(app) as client:
        response = client.get("/boom")
    assert response.status_code == 409 and marker not in response.text


def test_h5_config_rejects_non_boolean_value() -> None:
    try:
        Settings(_env_file=None, claim_verification_enabled="not-a-bool")
    except ValidationError:
        return
    raise AssertionError("non-boolean claim_verification_enabled must be rejected")
