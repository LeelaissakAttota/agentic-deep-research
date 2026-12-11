"""Step 3: real-LLM mode configuration, LLM report agent and its citation guard (offline fakes only)."""

from __future__ import annotations

import copy
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr

from deep_research.api.research_service import ResearchApplication
from deep_research.core.agents.llm_report_agent import SECTION_TITLE, LlmReportAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.core.provider_wiring import text_provider_name
from deep_research.domain.research.research_state import ResearchState
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.verification.llm_citation_guard import guard_llm_text

CITATIONS = [
    {
        "number": 1,
        "title": "Solid-state battery review",
        "url": "https://example.org/a",
        "excerpt": "Solid-state batteries use a solid electrolyte and promise higher energy density.",
    },
    {
        "number": 2,
        "title": "Grid storage report",
        "url": "https://example.org/b",
        "excerpt": "Lithium iron phosphate cells dominate new grid storage deployments in 2025.",
    },
]
BASE_REPORT: dict[str, Any] = {
    "title": "Battery research",
    "content": "Base content.\n\n## Sources\n1. a\n2. b",
    "claims": [{"id": "c1", "text": "Solid electrolytes raise energy density", "evidence_ids": ["e1"]}],
    "citations": CITATIONS,
    "claim_verification": {"verdicts": [{"claim": "c1", "verdict": "supported"}]},
    "citation_verification": {"summary": {"claims_checked": 1}},
}


class FakeGateway(ModelGateway):
    def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
        self.text, self.error, self.prompts = text, error, []  # type: ignore[var-annotated]

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.prompts.append(request.prompt)
        if self.error is not None:
            raise self.error
        return ModelResponse(text=self.text or "{}", model_id="fake/free-model")

    async def health_check(self) -> bool:
        return True


@pytest.fixture()
def deterministic_report(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    async def fake(self: Any, state: Any, analysis: Any, context: Any = None, plan: Any = None, plans: Any = None) -> dict[str, Any]:
        return copy.deepcopy(BASE_REPORT)

    monkeypatch.setattr(DeterministicReportAgent, "generate_report", fake)
    return BASE_REPORT


def _state() -> ResearchState:
    return ResearchState(request_id=uuid4(), status="completed")


# --- provider configuration (env key names only; nothing is called) -------------------------


def _settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, **kw)


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({}, None),
        ({"openrouter_api_key": SecretStr("k" * 20)}, "openrouter"),
        ({"local_base_url": "http://127.0.0.1:11434/v1", "local_model": "llama3"}, "local"),
        ({"local_base_url": "http://127.0.0.1:11434/v1"}, None),  # model id required too
        ({"openai_api_key": SecretStr("k" * 20), "openrouter_api_key": SecretStr("k" * 20)}, "openai"),
        ({"openrouter_api_key": SecretStr("   ")}, None),
    ],
)
def test_text_provider_name(kw: dict[str, Any], expected: str | None) -> None:
    assert text_provider_name(_settings(**kw)) == expected


@pytest.mark.parametrize(
    ("kw", "agentic"),
    [
        ({"research_mode": "offline", "openrouter_api_key": SecretStr("k" * 20)}, False),
        ({"research_mode": "live", "openrouter_api_key": SecretStr("k" * 20)}, True),
        ({"research_mode": "live", "local_base_url": "http://127.0.0.1:11434/v1", "local_model": "m"}, True),
        ({"research_mode": "live", "openai_api_key": SecretStr("k" * 20)}, False),  # paid needs explicit llm
        ({"research_mode": "live", "openai_api_key": SecretStr("k" * 20), "agent_mode": "llm"}, True),
        ({"research_mode": "live", "openrouter_api_key": SecretStr("k" * 20), "agent_mode": "deterministic"}, False),
        ({"research_mode": "live"}, False),
    ],
)
def test_agentic_requires_a_configured_provider(kw: dict[str, Any], agentic: bool) -> None:
    app = ResearchApplication(_settings(**kw), session_repository=None)
    assert app.agentic is agentic


def test_report_agent_factory_uses_llm_agent_only_with_a_gateway() -> None:
    app = ResearchApplication(_settings(), session_repository=None)
    assert app._report_agent(None, None) is DeterministicReportAgent
    agent = app._report_agent(FakeGateway(), None)(verifier=None)
    assert isinstance(agent, LlmReportAgent)


# --- citation guard --------------------------------------------------------------------------


def test_guard_keeps_only_relevant_cited_sentences() -> None:
    text = (
        "Solid-state batteries use a solid electrolyte [1]. "
        "Iron phosphate cells dominate grid storage [2]. "
        "This is an uncited opinion. "
        "Quantum batteries are commercial [7]. "
        "Bananas are yellow fruit [1]."
    )
    out = guard_llm_text(text, BASE_REPORT)
    assert out["status"] == "partially_verified"
    assert out["kept_sentences"] == 2 and out["citations_used"] == [1, 2]
    reasons = [d["reason"] for d in out["dropped"]]
    assert reasons == ["uncited", "unknown_citation", "irrelevant_citation"]
    assert "Bananas" not in str(out["dropped"]) and "opinion" not in str(out["dropped"])


def test_guard_with_no_valid_sentence_is_unverified() -> None:
    out = guard_llm_text("Nothing cited here. Still nothing.", BASE_REPORT)
    assert out == {
        "status": "unverified",
        "text": "",
        "kept_sentences": 0,
        "dropped": [{"sentence": 0, "reason": "uncited"}, {"sentence": 1, "reason": "uncited"}],
        "citations_used": [],
    }


# --- LLM report agent ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_llm_summary_is_inserted_only_when_verified(deterministic_report: dict[str, Any]) -> None:
    gw = FakeGateway('{"summary": "Solid-state batteries use a solid electrolyte [1]. Made-up claim [9]."}')
    report = await LlmReportAgent(gw, verifier=None).generate_report(_state(), {})
    assert report["llm_summary"]["status"] == "partially_verified"
    assert report["llm_summary"]["model_id"] == "fake/free-model"
    assert SECTION_TITLE in report["content"]
    assert "Made-up claim" not in report["content"]
    assert report["content"].index(SECTION_TITLE) < report["content"].index("## Sources")
    # Deterministic facts and H5 verdicts are untouched.
    for key in ("claims", "citations", "claim_verification", "citation_verification"):
        assert report[key] == BASE_REPORT[key]


@pytest.mark.asyncio
async def test_unverified_summary_adds_no_section(deterministic_report: dict[str, Any]) -> None:
    report = await LlmReportAgent(FakeGateway('{"summary": "Uncited text only."}'), verifier=None).generate_report(_state(), {})
    assert report["llm_summary"]["status"] == "unverified"
    assert report["content"] == BASE_REPORT["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("gateway", [FakeGateway("not json at all"), FakeGateway(error=RuntimeError("boom"))])
async def test_model_failure_keeps_the_deterministic_report(deterministic_report: dict[str, Any], gateway: FakeGateway) -> None:
    report = await LlmReportAgent(gateway, verifier=None).generate_report(_state(), {})
    assert report["llm_summary"]["status"] == "failed"
    assert {k: v for k, v in report.items() if k != "llm_summary"} == BASE_REPORT


@pytest.mark.asyncio
async def test_budget_stop_skips_the_model_call(deterministic_report: dict[str, Any]) -> None:
    gw = FakeGateway('{"summary": "x [1]."}')

    def exhausted(_operation: str) -> None:
        raise RuntimeError("budget exhausted")

    report = await LlmReportAgent(gw, verifier=None, budget_hook=exhausted).generate_report(_state(), {})
    assert gw.prompts == []
    assert report["llm_summary"] == {"status": "failed", "reason": "RuntimeError"}


@pytest.mark.asyncio
async def test_untrusted_source_text_is_fenced_in_the_prompt(deterministic_report: dict[str, Any]) -> None:
    gw = FakeGateway('{"summary": ""}')
    await LlmReportAgent(gw, verifier=None).generate_report(_state(), {})
    assert "<untrusted_content>" in gw.prompts[0] and "Solid-state batteries" in gw.prompts[0]


@pytest.mark.asyncio
async def test_report_without_citations_skips_the_model() -> None:
    gw = FakeGateway('{"summary": "x [1]."}')
    report = await LlmReportAgent(gw, verifier=None).generate_report(_state(), {"claims": [], "summary": "s"})
    assert gw.prompts == []
    assert report["llm_summary"] == {"status": "skipped", "reason": "no_citations"}
