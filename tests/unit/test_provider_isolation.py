"""Offline fault-injection tests for provider isolation (P6-06)."""

from __future__ import annotations

import pytest

from deep_research.errors.base import ModelError
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.provider_recovery import (
    FailureLedger,
    IsolationResult,
    failure_reason,
    run_isolated,
)
from deep_research.models.routed_gateway import ModelRoute, RoutedModelGateway
from deep_research.runtime import (
    ExecutionHarness,
    FailureKind,
    PermanentExecutionError,
    RuntimeControlError,
    RuntimeLimits,
    TransientExecutionError,
)
from deep_research.runtime.harness import InMemoryRuntimeObserver


class FakeGateway(ModelGateway):
    def __init__(self, name: str, failure: Exception | None = None) -> None:
        self.name = name
        self.failure = failure

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if self.failure is not None:
            raise self.failure
        return ModelResponse(text="ok", model_id=self.name)

    async def health_check(self) -> bool:
        return self.failure is None


def make_harness() -> ExecutionHarness:
    harness = ExecutionHarness(
        RuntimeLimits(
            max_research_time_seconds=10.0,
            max_model_calls_per_iteration=10,
            max_model_calls_total=20,
            max_tokens_per_call=100,
            max_tokens_total=500,
            max_model_retry_attempts=0,
        ),
        sleeper=_no_sleep,
    )
    harness.start_session()
    harness.begin_iteration()
    return harness


async def _no_sleep(delay: float) -> None:
    return None


@pytest.mark.asyncio
async def test_single_provider_failure_is_contained_and_results_are_marked_partial() -> None:
    calls: list[str] = []

    async def ok_provider() -> str:
        calls.append("ok")
        return "first-result"

    async def broken_provider() -> str:
        calls.append("broken")
        raise PermanentExecutionError("provider down")

    async def other_provider() -> str:
        calls.append("other")
        return "second-result"

    result: IsolationResult[str] = await run_isolated(
        {"ok": ok_provider, "broken": broken_provider, "other": other_provider},
        tool="search",
    )

    assert calls == ["ok", "broken", "other"]
    assert result.results == {"ok": "first-result", "other": "second-result"}
    assert result.partial is True
    assert result.failed_providers == ("broken",)
    assert result.failures[0].tool == "search"
    metadata = result.metadata()
    assert metadata["partial"] is True
    assert metadata["successful_providers"] == ["ok", "other"]
    assert metadata["failure_count"] == 1


@pytest.mark.asyncio
async def test_isolation_records_normalized_runtime_failure_details() -> None:
    ledger = FailureLedger()
    error = RuntimeControlError(
        "provider timed out",
        failure_kind=FailureKind.TIMEOUT,
        operation="model:primary",
        attempts=3,
        details={"exception_message": "api_key=sk-or-topsecret12345"},
    )

    async def failing() -> str:
        raise error

    result = await run_isolated({"primary": failing}, ledger=ledger)

    assert result.partial is True
    assert result.failures[0].failure_kind == FailureKind.TIMEOUT.value
    assert result.failures[0].attempts == 3
    assert "topsecret12345" not in result.failures[0].reason
    assert ledger.failures == result.failures


def test_failure_ledger_is_bounded_structured_and_clearable() -> None:
    ledger = FailureLedger(max_records=2)
    ledger.record("a", failure_kind="timeout", reason="slow", attempts=2, tool="fetch")
    ledger.record("b", failure_kind="blocked", reason="captcha", tool="search")
    ledger.record("c", failure_kind="permanent", reason="bad", tool="search")

    assert ledger.failed_providers() == ("b", "c")
    assert len(ledger.failures) == 2
    assert ledger.failures[0].tool == "search"
    assert ledger.metadata(successful_providers=["d"])["partial"] is True
    assert all(isinstance(item, dict) for item in ledger.metadata()["failures"])
    ledger.clear()
    assert ledger.failures == ()
    assert ledger.metadata()["partial"] is False


def test_failure_reason_falls_back_to_exception_type() -> None:
    kind, reason, attempts = failure_reason(ValueError("bad response"))
    assert kind == FailureKind.PERMANENT.value
    assert "bad response" in reason
    assert attempts == 0


@pytest.mark.asyncio
async def test_routed_gateway_marks_recovered_run_as_partial() -> None:
    harness = make_harness()
    primary = FakeGateway("primary", TransientExecutionError("temporary"))
    secondary = FakeGateway("secondary")
    router = RoutedModelGateway(
        [ModelRoute("primary", primary), ModelRoute("secondary", secondary)],
        harness,
    )

    response = await router.generate(ModelRequest(prompt="research", parameters={"max_tokens": 1}))

    assert response.model_id == "secondary"
    assert router.last_outcome.partial is True
    assert router.last_outcome.successful_provider == "secondary"
    metadata = router.last_outcome.metadata()
    assert metadata["partial"] is True
    assert metadata["failed_providers"] == ["primary"]

    observer = harness.observer
    assert isinstance(observer, InMemoryRuntimeObserver)
    partial_events = [event for event in observer.events if event.event == "model_partial_result"]
    assert len(partial_events) == 1
    assert partial_events[0].metadata["partial"] is True


@pytest.mark.asyncio
async def test_all_providers_failing_has_no_success_and_no_invented_response() -> None:
    harness = make_harness()
    primary = FakeGateway("primary", TransientExecutionError("down"))
    secondary = FakeGateway("secondary", TransientExecutionError("down"))
    router = RoutedModelGateway(
        [ModelRoute("primary", primary), ModelRoute("secondary", secondary)],
        harness,
    )

    with pytest.raises(ModelError, match="All eligible model routes failed"):
        await router.generate(ModelRequest(prompt="research"))

    assert router.last_outcome.partial is True
    assert router.last_outcome.successful_provider is None
    assert router.last_outcome.metadata()["failure_count"] == 2
