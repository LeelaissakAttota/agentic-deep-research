"""Offline tests for deterministic provider fallback with recorded reasons (P6-04)."""

from __future__ import annotations

import pytest

from deep_research.errors.base import ModelError
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.provider_recovery import FallbackPolicy
from deep_research.models.routed_gateway import ModelRoute, RoutedModelGateway
from deep_research.runtime import (
    ExecutionHarness,
    FailureKind,
    PermanentExecutionError,
    RuntimeLimits,
    TransientExecutionError,
)
from deep_research.runtime.harness import InMemoryRuntimeObserver


class FakeGateway(ModelGateway):
    def __init__(self, name: str, failure: Exception | None = None) -> None:
        self.name = name
        self.failure = failure
        self.calls = 0

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        if self.failure is not None:
            raise self.failure
        return ModelResponse(text="ok", model_id=self.name, usage={"total_tokens": 1})

    async def health_check(self) -> bool:
        return self.failure is None


def make_harness() -> ExecutionHarness:
    limits = RuntimeLimits(
        max_research_time_seconds=10.0,
        max_model_calls_per_iteration=10,
        max_model_calls_total=20,
        max_tokens_per_call=100,
        max_tokens_total=500,
        max_model_retry_attempts=0,
    )
    harness = ExecutionHarness(limits, sleeper=_no_sleep)
    harness.start_session()
    harness.begin_iteration()
    return harness


async def _no_sleep(delay: float) -> None:
    return None


def gateway_routes(*gateways: FakeGateway) -> list[ModelRoute]:
    return [ModelRoute(gateway.name, gateway) for gateway in gateways]


def request() -> ModelRequest:
    return ModelRequest(prompt="research", parameters={"max_tokens": 1})


@pytest.mark.asyncio
async def test_explicit_chain_order_is_deterministic_and_excludes_unlisted_routes() -> None:
    harness = make_harness()
    first = FakeGateway("first")
    second = FakeGateway("second")
    third = FakeGateway("third", TransientExecutionError("down"))
    router = RoutedModelGateway(
        gateway_routes(first, second, third),
        harness,
        fallback_policy=FallbackPolicy(chain=("third", "first")),
    )

    response = await router.generate(request())

    assert response.model_id == "first"
    assert (first.calls, second.calls, third.calls) == (1, 0, 1)
    assert [f.failed_provider for f in router.last_outcome.fallbacks] == ["third"]
    assert [f.next_provider for f in router.last_outcome.fallbacks] == ["first"]


@pytest.mark.asyncio
async def test_every_fallback_records_its_failure_reason() -> None:
    harness = make_harness()
    primary = FakeGateway("primary", TransientExecutionError("primary unavailable"))
    secondary = FakeGateway("secondary", TransientExecutionError("secondary unavailable"))
    tertiary = FakeGateway("tertiary")
    router = RoutedModelGateway(gateway_routes(primary, secondary, tertiary), harness)

    response = await router.generate(request())

    assert response.model_id == "tertiary"
    fallbacks = router.last_outcome.fallbacks
    assert [record.failed_provider for record in fallbacks] == ["primary", "secondary"]
    assert [record.next_provider for record in fallbacks] == ["secondary", "tertiary"]
    assert all(record.reason for record in fallbacks)
    assert {record.failure_kind for record in fallbacks} == {FailureKind.TRANSIENT.value}
    assert router.failure_ledger.failed_providers() == ("primary", "secondary")

    observer = harness.observer
    assert isinstance(observer, InMemoryRuntimeObserver)
    events = [event for event in observer.events if event.event == "model_fallback"]
    assert len(events) == 2
    assert all(event.metadata["reason"] for event in events)
    assert events[0].metadata["next_route"] == "secondary"


@pytest.mark.asyncio
async def test_recorded_reasons_are_redacted() -> None:
    harness = make_harness()
    primary = FakeGateway("primary", PermanentExecutionError("api_key=sk-or-secretvalue12345"))
    secondary = FakeGateway("secondary")
    router = RoutedModelGateway(
        gateway_routes(primary, secondary),
        harness,
        fallback_policy=FallbackPolicy(fallback_on=frozenset({FailureKind.PERMANENT})),
    )

    await router.generate(request())

    reason = router.last_outcome.fallbacks[0].reason
    assert reason and "secretvalue12345" not in reason
    assert reason.startswith(FailureKind.PERMANENT.value)


@pytest.mark.asyncio
async def test_exhausted_chain_raises_and_never_invents_a_response() -> None:
    harness = make_harness()
    primary = FakeGateway("primary", TransientExecutionError("down"))
    secondary = FakeGateway("secondary", TransientExecutionError("down"))
    router = RoutedModelGateway(gateway_routes(primary, secondary), harness)

    with pytest.raises(ModelError, match="All eligible model routes failed") as caught:
        await router.generate(request())

    details = caught.value.details
    assert details["fallback_count"] == 1
    assert [row["route"] for row in details["routes"]] == ["primary", "secondary"]
    assert all(row["reason"] for row in details["routes"])
    assert router.last_outcome.partial is True
    assert router.last_outcome.successful_provider is None


@pytest.mark.asyncio
async def test_max_fallbacks_cap_is_respected() -> None:
    harness = make_harness()
    first = FakeGateway("first", TransientExecutionError("down"))
    second = FakeGateway("second", TransientExecutionError("down"))
    third = FakeGateway("third")
    router = RoutedModelGateway(
        gateway_routes(first, second, third),
        harness,
        fallback_policy=FallbackPolicy(max_fallbacks=1),
    )

    with pytest.raises(ModelError, match="All eligible model routes failed"):
        await router.generate(request())

    assert third.calls == 0
    assert router.last_outcome.fallbacks[0].next_provider == "second"
    assert router.last_outcome.metadata()["fallback_count"] == 1


@pytest.mark.asyncio
async def test_permanent_failure_does_not_fallback_with_default_policy() -> None:
    harness = make_harness()
    primary = FakeGateway("primary", PermanentExecutionError("invalid"))
    secondary = FakeGateway("secondary")
    router = RoutedModelGateway(gateway_routes(primary, secondary), harness)

    with pytest.raises(ModelError, match="All eligible model routes failed"):
        await router.generate(request())

    assert secondary.calls == 0


def test_invalid_fallback_policies_are_rejected() -> None:
    with pytest.raises(ValueError, match="non-blank"):
        FallbackPolicy(chain=("",))
    with pytest.raises(ValueError, match="unique"):
        FallbackPolicy(chain=("a", "a"))
    with pytest.raises(ValueError, match="non-negative"):
        FallbackPolicy(max_fallbacks=-1)
    with pytest.raises(ValueError, match="Unknown fallback chain providers"):
        RoutedModelGateway(
            gateway_routes(FakeGateway("only")),
            make_harness(),
            fallback_policy=FallbackPolicy(chain=("missing",)),
        )
