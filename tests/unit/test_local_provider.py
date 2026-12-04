"""Tests for the local OpenAI-compatible provider gateway (G-10)."""

from __future__ import annotations

import httpx
import pytest

from deep_research.core.config import Settings
from deep_research.core.free_model_guard import FreeModelGuard, ModelCapability
from deep_research.core.provider_wiring import build_provider_gateway
from deep_research.models.model_gateway import ModelRequest
from deep_research.models.providers.openai_compat_gateway import OpenAICompatModelGateway


def _mock_client(handler):
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport)


@pytest.mark.asyncio
async def test_local_gateway_generate_parses_response():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "hello from local"}}],
                "usage": {"total_tokens": 7},
                "model": "llama3.2",
            },
        )

    gw = OpenAICompatModelGateway(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3.2",
        http_client=_mock_client(handler),
    )
    resp = await gw.generate(ModelRequest(prompt="hi"))
    assert resp.text == "hello from local"
    assert resp.usage["total_tokens"] == 7
    assert resp.model_id == "llama3.2"
    await gw.aclose()


@pytest.mark.asyncio
async def test_local_gateway_health_check():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    gw = OpenAICompatModelGateway(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3.2",
        http_client=_mock_client(handler),
    )
    assert await gw.health_check() is True
    await gw.aclose()


@pytest.mark.asyncio
async def test_local_gateway_http_error_raises():
    from deep_research.errors.base import ModelError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    gw = OpenAICompatModelGateway(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3.2",
        http_client=_mock_client(handler),
    )
    with pytest.raises(ModelError):
        await gw.generate(ModelRequest(prompt="hi"))
    await gw.aclose()


def test_free_guard_allows_local():
    guard = FreeModelGuard()
    assert guard.is_free("local", "any-model") is True


def test_provider_wiring_local_opt_in():
    settings = Settings(local_base_url="http://127.0.0.1:11434/v1", local_model="llama3.2")
    gw = build_provider_gateway(settings, capability=ModelCapability.TEXT_GENERATION)
    assert gw is not None
    assert gw.provider == "local"


def test_provider_wiring_local_disabled_without_config():
    settings = Settings()
    gw = build_provider_gateway(settings, capability=ModelCapability.TEXT_GENERATION)
    # No openrouter key and no local config => None
    assert gw is None
