"""Bounded parallel model-call execution (P2-05) with deterministic mocks only."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from deep_research.errors.base import ModelError
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.parallel import BoundedModelGateway


class FakeGateway(ModelGateway):
    def __init__(self, *, delay: float = 0.02, fail_on: str | None = None) -> None:
        self.delay = delay
        self.fail_on = fail_on
        self.active = 0
        self.peak = 0
        self.calls = 0
        self.seen: list[str] = []
        self.health_calls = 0
        self.transcribe_calls = 0

    async def _call(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        self.seen.append(request.prompt)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
            if self.fail_on is not None and self.fail_on in request.prompt:
                raise ModelError("provider rejected", error_code="provider_client_error")
            return ModelResponse(text=request.prompt.upper(), model_id="fake")
        finally:
            self.active -= 1

    async def generate(self, request: ModelRequest) -> ModelResponse:
        return await self._call(request)

    async def transcribe(self, request: ModelRequest) -> ModelResponse:
        self.transcribe_calls += 1
        return await self._call(request)

    async def health_check(self) -> bool:
        self.health_calls += 1
        return True


def _request(name: str) -> ModelRequest:
    return ModelRequest(prompt=f"request-{name}")


def test_cap_limits_concurrency_and_preserves_order() -> None:
    inner = FakeGateway()
    bounded = BoundedModelGateway(inner, max_concurrent=2)

    async def run() -> list[ModelResponse]:
        requests = [_request(str(i)) for i in range(6)]
        return await asyncio.gather(*(bounded.generate(request) for request in requests))

    results = asyncio.run(run())
    assert [r.text for r in results] == [f"REQUEST-{i}" for i in range(6)]
    assert inner.peak == 2 and inner.calls == 6
    assert inner.seen == [f"request-{i}" for i in range(6)]


def test_single_call_limit_is_sequential() -> None:
    inner = FakeGateway(delay=0.005)
    bounded = BoundedModelGateway(inner, max_concurrent=1)

    async def run() -> None:
        await asyncio.gather(*(bounded.generate(_request(str(i))) for i in range(4)))

    asyncio.run(run())
    assert inner.peak == 1


def test_shared_limiter_across_wrappers() -> None:
    inner = FakeGateway()
    limiter = asyncio.Semaphore(2)
    first = BoundedModelGateway(inner, limiter=limiter)
    second = BoundedModelGateway(inner, limiter=limiter)

    async def run() -> None:
        await asyncio.gather(
            *(gateway.generate(_request(f"{label}-{i}")) for label, gateway in (("a", first), ("b", second)) for i in range(3))
        )

    asyncio.run(run())
    assert inner.peak == 2 and inner.calls == 6


def test_failure_semantics_and_single_delegation() -> None:
    inner = FakeGateway(delay=0, fail_on="bad")
    bounded = BoundedModelGateway(inner, max_concurrent=2)

    async def run() -> Any:
        return await asyncio.gather(
            bounded.generate(_request("good")),
            bounded.generate(_request("bad")),
            return_exceptions=True,
        )

    results = asyncio.run(run())
    assert results[0].text == "REQUEST-GOOD"
    assert isinstance(results[1], ModelError) and results[1].error_code == "provider_client_error"
    assert inner.calls == 2  # no retry, no duplicate charge


def test_transcribe_and_health_delegate() -> None:
    inner = FakeGateway()
    bounded = BoundedModelGateway(inner, max_concurrent=2)

    async def run() -> None:
        assert await bounded.health_check() is True
        response = await bounded.transcribe(_request("audio"))
        assert response.text == "REQUEST-AUDIO"

    asyncio.run(run())
    assert inner.health_calls == 1 and inner.transcribe_calls == 1


def test_invalid_limit_rejected() -> None:
    with pytest.raises(ValueError):
        BoundedModelGateway(FakeGateway(), max_concurrent=0)


def test_setting_default_and_bounds() -> None:
    from deep_research.core.config import Settings

    settings = Settings(_env_file=None)
    assert settings.agent_max_parallel_model_calls == 2
    with pytest.raises(ValueError):
        Settings(_env_file=None, agent_max_parallel_model_calls=0)  # type: ignore[arg-type]


def test_application_uses_one_shared_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from deep_research.api.research_service import ResearchApplication
    from deep_research.core.config import Settings
    from deep_research.core.free_model_guard import ModelCapability
    from deep_research.models.parallel import BoundedModelGateway

    app = ResearchApplication(Settings(_env_file=None, agent_max_parallel_model_calls=3))
    app._model_limiter = asyncio.Semaphore(3)
    built: list[Any] = []
    monkeypatch.setattr(
        "deep_research.core.provider_wiring.build_provider_gateway",
        lambda settings, **kw: FakeGateway(),
    )
    first = app._bounded_gateway(ModelCapability.TEXT_GENERATION)
    second = app._bounded_gateway(ModelCapability.VISION)
    built.extend([first, second])
    assert all(isinstance(gateway, BoundedModelGateway) for gateway in built)
    assert all(gateway._limiter is app._model_limiter for gateway in built)  # type: ignore[attr-defined]


def test_cancelled_call_frees_slot_and_leaves_sibling_unaffected() -> None:
    """Cancellation must release the semaphore slot without cancelling other calls."""
    inner = FakeGateway(delay=0.02)
    bounded = BoundedModelGateway(inner, max_concurrent=1)

    async def run() -> None:
        slow = asyncio.create_task(bounded.generate(_request("slow")))
        await asyncio.sleep(0.005)  # let the first call acquire the single slot
        slow.cancel()
        with pytest.raises(asyncio.CancelledError):
            await slow
        sibling = await asyncio.wait_for(bounded.generate(_request("sibling")), timeout=1.0)
        assert sibling.text == "REQUEST-SIBLING"

    asyncio.run(run())
    assert inner.active == 0  # no leaked in-flight call
    assert inner.calls == 2  # one real attempt per call; cancellation never re-issues


def test_timeout_via_wait_for_releases_slot_without_duplicate_call() -> None:
    """A timed-out call leaves the limiter usable and is never silently retried."""

    class _BlockingGateway(FakeGateway):
        def __init__(self) -> None:
            super().__init__(delay=0)
            self.release = asyncio.Event()
            self.release.set()
            self.entered = False

        async def generate(self, request: ModelRequest) -> ModelResponse:
            self.entered = True
            await self.release.wait()
            return await super().generate(request)

    inner = _BlockingGateway()
    bounded = BoundedModelGateway(inner, max_concurrent=1)

    async def run() -> None:
        inner.release.clear()
        hung = asyncio.create_task(bounded.generate(_request("hung")))
        while not inner.entered:  # wait until the call is actually inside the gateway
            await asyncio.sleep(0)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(hung, timeout=0.01)
        inner.release.set()
        assert (await bounded.generate(_request("next"))).text == "REQUEST-NEXT"

    asyncio.run(run())
    assert inner.active == 0
    # The timed-out call was cancelled before entering the provider body, so
    # exactly one real provider invocation occurred: no silent retry/billing.
    assert inner.calls == 1


def test_setting_env_override_and_upper_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.core.config import Settings

    monkeypatch.setenv("DEEP_RESEARCH_AGENT_MAX_PARALLEL_MODEL_CALLS", "5")
    assert Settings(_env_file=None).agent_max_parallel_model_calls == 5
    monkeypatch.setenv("DEEP_RESEARCH_AGENT_MAX_PARALLEL_MODEL_CALLS", "9")
    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_control_rerun_path_builds_bounded_gateways(monkeypatch: pytest.MonkeyPatch) -> None:
    """The control re-run path must not silently bypass the concurrency cap."""
    from pydantic import SecretStr

    from deep_research.api.research_service import ResearchApplication
    from deep_research.core.config import Settings

    app = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="live",
            openrouter_api_key=SecretStr("key"),
            agent_max_parallel_model_calls=2,
        )
    )
    monkeypatch.setattr(
        "deep_research.core.provider_wiring.build_provider_gateway",
        lambda settings, **kw: FakeGateway(),
    )
    assert app._model_limiter is None
    agent = app.build_research_agent()
    assert app._model_limiter is not None

    bounded = [gateway for gateway in (getattr(agent, "gateway", None),) if gateway is not None]
    bounded.extend(
        gateway for tool in getattr(agent, "media_tools", {}).values() if (gateway := getattr(tool, "_gateway", None)) is not None
    )
    assert bounded, "live agent must expose at least one model gateway"
    assert all(isinstance(gateway, BoundedModelGateway) for gateway in bounded)
    assert all(gateway._limiter is app._model_limiter for gateway in bounded)  # type: ignore[attr-defined]


def test_offline_mode_builds_no_agent_gateway() -> None:
    from deep_research.api.research_service import ResearchApplication
    from deep_research.core.config import Settings

    app = ResearchApplication(Settings(_env_file=None))
    assert app.agentic is False
    assert app._agent_gateway() is None
