"""Advisory honesty labels and fail-safe behaviour for optional subsystems."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from deep_research.control.service import run_variant
from deep_research.core.config import Settings
from deep_research.evidence.scoring import apply_scores, claim_scores
from deep_research.verification.charts import build_charts, charts_markdown
from deep_research.verification.grounding_guard import build_grounding
from deep_research.verification.live import live_verify

TEXT = "Solar storage improved in the field study"
CONTENT = f"## Findings\n\n{TEXT} [1].\n\n## Sources\n\n[1] S - https://example.org/1"


def _report(verdict: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "content": CONTENT,
        "claims": [],
        "claim_evidence_map": {
            "claims": [
                {
                    "claim_id": "c1",
                    "claim_text": TEXT,
                    "section": "Findings",
                    "overall_status": "SUPPORTED",
                    "evidence": edges if edges is not None else [{"evidence_id": "e1", "relation": "supporting"}],
                }
            ],
            "unmapped_claims": [],
        },
        "verification": {"claims": [verdict], "counts": {}},
    }


def test_grounding_distinguishes_heuristic_from_llm() -> None:
    heuristic = build_grounding(_report({"claim": TEXT, "verdict": "supported", "method": "heuristic"}))
    row = heuristic["claims"][0]
    assert row["verification"] == "heuristic" and row["verification_method"] == "heuristic"
    assert heuristic["summary"]["verified"] == 0 and heuristic["summary"]["heuristic"] == 1

    llm = build_grounding(_report({"claim": TEXT, "verdict": "supported", "method": "llm:gpt-4o-mini"}))
    assert llm["claims"][0]["verification"] == "verified"
    assert llm["summary"]["verified"] == 1


def test_unavailable_evidence_cannot_promote_supported_verdict() -> None:
    edges = [{"evidence_id": "e1", "relation": "supporting", "availability": "unavailable"}]
    result = build_grounding(_report({"claim": TEXT, "verdict": "supported", "method": "llm:x"}, edges))
    assert result["claims"][0]["grounding_status"] == "insufficient_evidence"
    assert result["claims"][0]["mitigation"] == "flag"


def test_verification_chart_carries_heuristic_caveat() -> None:
    charts = build_charts({"verification": {"total": 1, "counts": {"supported": 1}}})
    chart = next(c for c in charts if c["id"] == "verification")
    assert "heuristic" in chart["caveat"].lower()
    assert "heuristic" in charts_markdown(charts).lower()


def test_claim_scores_are_labelled_heuristic() -> None:
    cites = [{"number": 1, "url": "https://www.noaa.gov/a"}]
    rows = claim_scores("Reefs recover [1].\n\n[1] NOAA - https://www.noaa.gov/a", cites)
    assert rows and all(row["method"] == "heuristic" and "caveat" in row for row in rows)
    report = apply_scores({"content": "Reefs recover [1].", "citations": cites})
    assert report["claim_scores_basis"]["method"] == "heuristic"


def test_run_variant_ignores_invalid_ab_config(monkeypatch: pytest.MonkeyPatch) -> None:
    import deep_research.scale.experiments as experiments

    def explode() -> None:
        raise ValueError("invalid experiment config")

    monkeypatch.setattr(experiments, "active_experiment", explode)
    settings = Settings(_env_file=None)
    out_settings, assignment = run_variant(settings, "run-1")
    assert out_settings is settings and assignment is None


def test_live_verify_survives_failing_fetcher() -> None:
    class BrokenFetcher:
        async def execute(self, request: Any) -> Any:
            raise RuntimeError("fetcher exploded")

    report = {"content": "A claim [1].", "citations": [{"number": 1, "url": "https://example.org/a"}]}
    result = asyncio.run(live_verify(report, {}, fetcher=BrokenFetcher()))
    assert result["blocking"] is False and result["checked"] == 0
    assert result["status"] == "inconclusive"
    assert result["results"][0]["reason"] == "RuntimeError"


def test_tracing_span_survives_broken_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    import deep_research.scale.tracing as tracing

    def explode() -> bool:
        raise RuntimeError("bad tracing config")

    monkeypatch.setattr(tracing, "configure_tracing", explode)
    with tracing.span("adr.test") as active:
        assert active._span is None
        active.set("k", "v")


def test_verification_failure_does_not_destroy_report(monkeypatch: pytest.MonkeyPatch) -> None:
    from uuid import uuid4

    from deep_research.core.agents.report_agent import DeterministicReportAgent
    from deep_research.domain.research.research_state import ResearchState
    from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
    from deep_research.verification.fact_check import ClaimVerifier

    class _Gateway(ModelGateway):
        async def generate(self, request: ModelRequest) -> ModelResponse:
            return ModelResponse(text='{"verdict": "supported", "confidence": 0.9}', model_id="fake/free-model:free")

        async def health_check(self) -> bool:
            return True

    async def explode(self: Any, claims: Any, excerpts: Any) -> Any:
        raise RuntimeError("judge down")

    monkeypatch.setattr(ClaimVerifier, "verify", explode)
    state = ResearchState(request_id=uuid4())
    state.metadata["live_findings"] = [
        {
            "kind": "web",
            "section": "Findings",
            "summary": CONTENT,
            "sources": [{"source_id": "s1", "url": "https://example.org/1", "title": "S", "excerpt": TEXT}],
        }
    ]
    agent = DeterministicReportAgent(verifier=ClaimVerifier(_Gateway()), claim_verification_enabled=True)
    report = asyncio.run(agent.generate_report(state, {"claims": []}))
    assert report["verification_error"]["error_type"] == "RuntimeError"
    assert report["citations"] and "Findings" in report["content"]
