"""Budget pause, model-call metering, and redacted exception capture."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.core.orchestration.step_gate import GateOutcome
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.routed_gateway import ModelRoute, RoutedModelGateway
from deep_research.errors.base import ModelError
from deep_research.runtime.contracts import RuntimeControlError, RuntimeLimits
from deep_research.runtime.harness import ExecutionHarness


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class _WaitGate:
    parallel_safe = False

    def __init__(self, clock: _Clock, wait: float) -> None:
        self.clock = clock
        self.wait = wait

    async def before(self, kind: str, name: str, inputs: dict[str, Any]) -> GateOutcome:
        self.clock.t += self.wait
        return GateOutcome(approved=True)

    async def after(self, outcome: GateOutcome, *, ok: bool, output: Any = None, error: str | None = None) -> None:
        return None


class _FakeGateway(ModelGateway):
    def __init__(self, response: ModelResponse) -> None:
        self.response = response
        self.calls = 0

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        return self.response

    async def health_check(self) -> bool:
        return True


def _limits(**overrides: object) -> RuntimeLimits:
    values: dict[str, object] = {
        "max_research_iterations": 2,
        "max_tool_calls_per_iteration": 5,
        "max_tool_calls_total": 10,
        "max_model_calls_per_iteration": 8,
        "max_model_calls_total": 16,
        "max_tokens_per_call": 20,
        "max_tokens_total": 40,
        "max_research_time_seconds": 10.0,
        "max_tool_call_time_seconds": 5.0,
        "max_model_call_time_seconds": 5.0,
        "max_external_api_calls": 2,
        "max_tool_retry_attempts": 0,
        "max_model_retry_attempts": 0,
    }
    values.update(overrides)
    return RuntimeLimits.model_validate(values)


@pytest.mark.asyncio
async def test_step_approval_wait_is_excluded_from_wall_clock() -> None:
    clock = _Clock()
    harness = ExecutionHarness(_limits(max_research_time_seconds=10.0), monotonic=clock)
    harness.start_session()
    orch = MasterResearchOrchestrator(
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),  # type: ignore[arg-type]
        execution_harness=harness,
        step_gate=_WaitGate(clock, wait=8.0),
    )
    orch.research_state.iteration_number = 0
    await orch._gate_phase("planning")
    remaining = harness.budget.remaining_seconds()
    assert remaining == pytest.approx(10.0)
    clock.t += 3.0
    assert harness.budget.remaining_seconds() == pytest.approx(7.0)


@pytest.mark.asyncio
async def test_nested_execute_model_counts_each_provider_generate_once() -> None:
    harness = ExecutionHarness(_limits())
    harness.start_session()
    harness.begin_iteration()
    gw = _FakeGateway(ModelResponse(text="ok", model_id="x:free"))
    router = RoutedModelGateway([ModelRoute("openrouter", gw)], harness)

    async def planning() -> ModelResponse:
        return await router.generate(ModelRequest(prompt="p", parameters={"max_tokens": 10}))

    await harness.execute_model("planning", planning, meter=False)
    assert gw.calls == 1
    assert harness.budget.snapshot().model_calls == 1


@pytest.mark.asyncio
async def test_execute_tool_records_redacted_unboundlocal_traceback() -> None:
    harness = ExecutionHarness(_limits())
    harness.start_session()
    harness.begin_iteration()
    secret = "sk-or-abcdefghijklmnopqrstuvwxyz012345"

    async def boom() -> None:
        raise UnboundLocalError(f"cannot access local variable 'hits' key={secret}")

    with pytest.raises(RuntimeControlError) as caught:
        await harness.execute_tool("research_task:demo", boom)
    details = caught.value.details
    assert details["exception_type"] == "UnboundLocalError"
    tb = str(details.get("traceback") or "")
    assert "UnboundLocalError" in tb
    assert "boom" in tb
    assert secret not in tb
    assert "[REDACTED]" in tb
    where = str(details.get("where") or "")
    assert "boom" in where


@pytest.mark.asyncio
async def test_execute_model_records_model_id_on_success() -> None:
    harness = ExecutionHarness(_limits())
    harness.start_session()
    harness.begin_iteration()
    mid = "nvidia/nemotron-3.5-lightning:free"

    async def generate() -> ModelResponse:
        return ModelResponse(text="ok", model_id=mid)

    await harness.execute_model("planning", generate)
    assert mid in harness.report().model_ids


@pytest.mark.asyncio
async def test_execute_model_records_model_id_on_failure() -> None:
    harness = ExecutionHarness(_limits(max_model_retry_attempts=0))
    harness.start_session()
    harness.begin_iteration()
    mid = "nvidia/nemotron-3.5-lightning:free"

    async def generate() -> ModelResponse:
        raise ModelError("OpenRouter network error", error_code="provider_connection_error", details={"model": mid})

    with pytest.raises(RuntimeControlError):
        await harness.execute_model("planning", generate)
    report = harness.report()
    assert mid in report.model_ids
    details = (report.last_failure or {}).get("details") or {}
    assert details.get("model_id") == mid or (details.get("exception_message") or "").find("OpenRouter") >= 0
