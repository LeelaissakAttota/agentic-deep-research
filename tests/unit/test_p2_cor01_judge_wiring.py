from __future__ import annotations

import asyncio

import pytest

from deep_research.api.research_service import ResearchApplication
from deep_research.core.config import Settings
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.verification.claim_verification_policy import apply_claim_verification_policy
from deep_research.verification.fact_check import ClaimVerifier, ExtractedClaim
from test_fv11_publication_gate import _valid_report, _valid_state
from deep_research.verification.publication_gate import build_publication_gate


class FakeJudge(ModelGateway):
    def __init__(self, verdict: str | Exception = "supported", *, delay: float = 0.0) -> None:
        self.verdict = verdict
        self.delay = delay
        self.calls = 0

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(self.verdict, Exception):
            raise self.verdict
        return ModelResponse(
            text=('{"verdict": "%s", "confidence": 0.99, "rationale": "Directly supported"}' % self.verdict),
            model_id="fake-judge",
        )

    async def health_check(self) -> bool:
        return True


CLAIM = ExtractedClaim("Lithium battery recycling recovers valuable cathode materials efficiently.", [1])
EXCERPTS = {1: "Lithium battery recycling recovers valuable cathode materials efficiently at scale."}


async def _verified_result(verifier: ClaimVerifier) -> dict[str, object]:
    result = await verifier.verify([CLAIM], EXCERPTS)
    return apply_claim_verification_policy(result, enabled=True)


@pytest.mark.asyncio
async def test_supported_judge_verdict_passes_publication_gate() -> None:
    judge = FakeJudge()
    result = await _verified_result(ClaimVerifier(judge))

    row = result["claims"][0]
    assert row["method"] == "llm:fake-judge"
    assert row["verified"] is True
    report = _valid_report()
    report["verification"] = result
    gate = build_publication_gate(report, _valid_state())
    assert gate["verified"] is True
    assert gate["claims"][0]["status"] == "SUPPORTED"
    assert judge.calls == 1


@pytest.mark.asyncio
async def test_not_supported_judge_verdict_is_blocked_by_publication_gate() -> None:
    result = await _verified_result(ClaimVerifier(FakeJudge("unsupported")))
    report = _valid_report()
    report["verification"] = result

    gate = build_publication_gate(report, _valid_state())
    assert result["claims"][0]["verified"] is False
    assert gate["verified"] is False
    assert gate["claims"][0]["status"] == "UNSUPPORTED"


@pytest.mark.asyncio
async def test_no_judge_never_verifies_claim() -> None:
    result = await _verified_result(ClaimVerifier(None))

    assert result["claims"][0]["method"] == "heuristic"
    assert result["claims"][0]["verified"] is False
    report = _valid_report()
    report["verification"] = result
    gate = build_publication_gate(report, _valid_state())
    assert gate["verified"] is False
    assert gate["claims"][0]["status"] == "NEEDS_REVIEW"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("judge", "reason"),
    [
        (FakeJudge(delay=0.05), "timeout"),
        (FakeJudge(verdict=RuntimeError("stub failure")), "model_error"),
    ],
)
async def test_judge_failure_is_recorded_and_fails_closed(judge: FakeJudge, reason: str) -> None:
    result = await _verified_result(ClaimVerifier(judge, timeout_seconds=0.001))

    row = result["claims"][0]
    assert row["verified"] is False
    assert row["fallback_reason"] == reason
    assert row["unverified_reason"] == reason


@pytest.mark.asyncio
async def test_offline_verifier_does_not_call_judge() -> None:
    judge = FakeJudge()
    result = await _verified_result(ClaimVerifier(None))

    assert judge.calls == 0
    assert result["claims"][0]["verified"] is False


def test_offline_mode_does_not_construct_a_judge_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    application = ResearchApplication(Settings(research_mode="offline"))

    def unexpected_gateway(_capability: object) -> ModelGateway:
        raise AssertionError("offline mode must not build an LLM gateway")

    monkeypatch.setattr(application, "_bounded_gateway", unexpected_gateway)
    assert application._agent_gateway() is None


def test_live_mode_injects_the_existing_gateway_and_budget_hook() -> None:
    application = ResearchApplication(Settings(research_mode="live"))
    judge = FakeJudge()
    hook = object()

    verifier = application._claim_verifier(judge, hook)

    assert verifier.gateway is judge
    assert verifier.budget_hook is hook


def test_offline_mode_keeps_verifier_without_gateway() -> None:
    application = ResearchApplication(Settings(research_mode="offline"))
    judge = FakeJudge()

    verifier = application._claim_verifier(judge, object())

    assert verifier.gateway is None
    assert verifier.budget_hook is None
