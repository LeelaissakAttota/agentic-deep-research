"""Fail-closed tests for the OpenRouter free-price guard.

Both refusal paths required by the live-check contract are covered:

* a model id without the ``:free`` suffix is rejected before any price lookup;
* a ``:free`` id with non-zero (or missing) live catalogue pricing is rejected.

The tests use an ``httpx.MockTransport``, never the real OpenRouter API.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from deep_research.core.free_model_guard import FreeModelGuard, ModelCapability
from deep_research.errors.base import ModelError
from deep_research.models.call_budget import CallBudgetModelGateway, LlmCallBudgetExceeded
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.models.openrouter_pricing import ModelPricing, OpenRouterPricingPolicy

KEY = SecretStr("test-key-not-a-secret")
MODEL = "test/free-large:free"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def models_handler(rows: list[dict[str, Any]]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/api/v1/models")
        return httpx.Response(200, json={"data": rows})

    return handler


def row(model_id: str, prompt: str, completion: str) -> dict[str, Any]:
    return {"id": model_id, "pricing": {"prompt": prompt, "completion": completion}}


def test_non_free_suffix_rejected_before_price_lookup() -> None:
    """A paid model id must fail even when the price catalogue says it is free."""

    class _CountingPolicy(OpenRouterPricingPolicy):
        def __init__(self) -> None:
            super().__init__(api_key=KEY, base_url="https://example.invalid")
            self.calls: list[str] = []

        async def assert_zero_price(self, model_id: str) -> ModelPricing:
            self.calls.append(model_id)
            return ModelPricing(model_id=model_id, prompt="0", completion="0")

    policy = _CountingPolicy()
    guard = FreeModelGuard(pricing_policy=policy)

    with pytest.raises(ModelError) as excinfo:
        run(
            guard.assert_call_allowed(
                provider="openrouter",
                model_id="openai/gpt-4o",  # deliberately not :free
                capability=ModelCapability.TEXT_GENERATION,
            )
        )
    assert excinfo.value.error_code == "paid_model_rejected"
    assert policy.calls == []


def test_free_suffix_with_nonzero_price_rejected() -> None:
    """A :free id with a non-zero live price is refused (fail closed)."""

    async def scenario() -> None:
        http = client(models_handler([row(MODEL, "0.000001", "0")]))
        policy = OpenRouterPricingPolicy(api_key=KEY, http_client=http)
        try:
            guard = FreeModelGuard(pricing_policy=policy)
            with pytest.raises(ModelError) as excinfo:
                await guard.assert_call_allowed(
                    provider="openrouter",
                    model_id=MODEL,
                    capability=ModelCapability.TEXT_GENERATION,
                )
            assert excinfo.value.error_code == "pricing_not_free"
        finally:
            await policy.aclose()

    run(scenario())


def test_free_suffix_with_missing_catalog_entry_rejected() -> None:
    """A :free id absent from the live /models catalogue is refused."""

    async def scenario() -> None:
        http = client(models_handler([row("other/free", "0", "0")]))
        policy = OpenRouterPricingPolicy(api_key=KEY, http_client=http)
        try:
            guard = FreeModelGuard(pricing_policy=policy)
            with pytest.raises(ModelError) as excinfo:
                await guard.assert_call_allowed(
                    provider="openrouter",
                    model_id=MODEL,
                    capability=ModelCapability.TEXT_GENERATION,
                )
            assert excinfo.value.error_code == "model_not_found"
        finally:
            await policy.aclose()

    run(scenario())


def test_free_suffix_with_zero_price_allowed() -> None:
    """The accepted path: :free plus live 0/0 pricing."""

    async def scenario() -> None:
        http = client(models_handler([row(MODEL, "0", "0.0")]))
        policy = OpenRouterPricingPolicy(api_key=KEY, http_client=http)
        try:
            guard = FreeModelGuard(pricing_policy=policy)
            result = await guard.assert_call_allowed(
                provider="openrouter",
                model_id=MODEL,
                capability=ModelCapability.TEXT_GENERATION,
            )
            assert result is None
        finally:
            await policy.aclose()

    run(scenario())


def test_guard_without_pricing_policy_refuses() -> None:
    """The suffix alone is never sufficient: no pricing policy means no call."""

    guard = FreeModelGuard()
    with pytest.raises(ModelError) as excinfo:
        run(
            guard.assert_call_allowed(
                provider="openrouter",
                model_id=MODEL,
                capability=ModelCapability.TEXT_GENERATION,
            )
        )
    assert excinfo.value.error_code == "pricing_policy_missing"


class _Echo(ModelGateway):
    async def generate(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(text="ok", model_id="test/free-large:free")

    async def health_check(self) -> bool:
        return True


class _RateLimited(ModelGateway):
    async def generate(self, request: ModelRequest) -> ModelResponse:
        raise ModelError(
            "OpenRouter rate limit",
            error_code="provider_rate_limit",
            details={"status_code": 429, "rate_limited": True},
        )

    async def health_check(self) -> bool:
        return True


def test_call_budget_stops_at_limit() -> None:
    """The per-run cap is hard and the exhaustion is machine-readable."""
    counter: list[int] = []
    gateway = CallBudgetModelGateway(_Echo(), max_calls=2, counter=counter)

    async def scenario() -> None:
        await gateway.generate(ModelRequest(prompt="a"))
        await gateway.generate(ModelRequest(prompt="b"))
        with pytest.raises(LlmCallBudgetExceeded) as excinfo:
            await gateway.generate(ModelRequest(prompt="c"))
        assert excinfo.value.budget_exceeded is True

    run(scenario())
    assert len(counter) == 2


def test_rate_limit_propagates_for_run_stop() -> None:
    """A 429 after retries surfaces with rate_limited for the orchestrator stop."""
    gateway = CallBudgetModelGateway(_RateLimited(), max_calls=10)

    async def scenario() -> None:
        with pytest.raises(ModelError) as excinfo:
            await gateway.generate(ModelRequest(prompt="a"))
        assert excinfo.value.details.get("rate_limited") is True

    run(scenario())
