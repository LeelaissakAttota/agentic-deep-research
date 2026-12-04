"""Tests for native OpenAI/Anthropic/Gemini provider gateways (Phase 2, F1-F3)."""

from __future__ import annotations

import httpx
import pytest

from deep_research.core.config import Settings
from deep_research.core.free_model_guard import FreeModelGuard, ModelCapability
from deep_research.core.provider_wiring import build_provider_gateway
from deep_research.models.model_gateway import ModelRequest
from deep_research.models.providers.anthropic_gateway import AnthropicModelGateway
from deep_research.models.providers.gemini_gateway import GeminiModelGateway
from deep_research.models.providers.openai_gateway import OpenAIModelGateway


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------- OpenAI ----------

@pytest.mark.asyncio
async def test_openai_generate():
    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi from openai"}}], "usage": {"total_tokens": 5}})

    gw = OpenAIModelGateway(api_key=__import__("pydantic").SecretStr("sk-test"), http_client=_client(handler))
    r = await gw.generate(ModelRequest(prompt="hello"))
    assert r.text == "hi from openai"
    assert r.usage["total_tokens"] == 5
    await gw.aclose()


@pytest.mark.asyncio
async def test_openai_stream():
    def handler(req):
        body = 'data: {"choices":[{"delta":{"content":"he"}}]}\n\n' + 'data: {"choices":[{"delta":{"content":"llo"}}]}\n\n' + "data: [DONE]\n"  # noqa: E501
        return httpx.Response(200, text=body)

    gw = OpenAIModelGateway(api_key=__import__("pydantic").SecretStr("sk-test"), http_client=_client(handler))
    chunks = [c async for c in gw.generate_stream(ModelRequest(prompt="hi"))]
    assert "".join(chunks) == "hello"
    await gw.aclose()


@pytest.mark.asyncio
async def test_openai_embed():
    def handler(req):
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2]}, {"embedding": [0.3, 0.4]}]})

    gw = OpenAIModelGateway(api_key=__import__("pydantic").SecretStr("sk-test"), http_client=_client(handler))
    out = await gw.embed(["a", "b"])
    assert out == [[0.1, 0.2], [0.3, 0.4]]
    await gw.aclose()


@pytest.mark.asyncio
async def test_openai_health():
    def handler(req):
        return httpx.Response(200, json={"data": []})

    gw = OpenAIModelGateway(api_key=__import__("pydantic").SecretStr("sk-test"), http_client=_client(handler))
    assert await gw.health_check() is True
    await gw.aclose()


@pytest.mark.asyncio
async def test_openai_http_error_raises():
    from deep_research.errors.base import ModelError

    def handler(req):
        return httpx.Response(401, text="unauth")

    gw = OpenAIModelGateway(api_key=__import__("pydantic").SecretStr("sk-test"), http_client=_client(handler))
    with pytest.raises(ModelError):
        await gw.generate(ModelRequest(prompt="hi"))
    await gw.aclose()


def test_openai_capabilities():
    gw = OpenAIModelGateway(api_key=__import__("pydantic").SecretStr("sk-test"))
    c = gw.capabilities("gpt-4o")
    assert c is not None and c.image_input is True and c.embeddings is False


# ---------- Anthropic ----------

@pytest.mark.asyncio
async def test_anthropic_generate():
    def handler(req):
        return httpx.Response(200, json={"content": [{"type": "text", "text": "hi from claude"}], "usage": {"input_tokens": 2, "output_tokens": 3}})  # noqa: E501

    gw = AnthropicModelGateway(api_key=__import__("pydantic").SecretStr("sk-ant-test"), http_client=_client(handler))
    r = await gw.generate(ModelRequest(prompt="hello"))
    assert r.text == "hi from claude"
    assert r.usage["total_tokens"] == 5
    await gw.aclose()


@pytest.mark.asyncio
async def test_anthropic_stream():
    def handler(req):
        body = 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"he"}}\n\n' + 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"llo"}}\n'  # noqa: E501
        return httpx.Response(200, text=body)

    gw = AnthropicModelGateway(api_key=__import__("pydantic").SecretStr("sk-ant-test"), http_client=_client(handler))
    chunks = [c async for c in gw.generate_stream(ModelRequest(prompt="hi"))]
    assert "".join(chunks) == "hello"
    await gw.aclose()


def test_anthropic_capabilities():
    gw = AnthropicModelGateway(api_key=__import__("pydantic").SecretStr("sk-ant-test"))
    c = gw.capabilities("claude-3-5-sonnet-20241022")
    assert c is not None and c.tool_calling is True and c.embeddings is False


# ---------- Gemini ----------

@pytest.mark.asyncio
async def test_gemini_generate():
    def handler(req):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hi from gemini"}]}}], "usageMetadata": {"totalTokenCount": 7}})  # noqa: E501

    gw = GeminiModelGateway(api_key=__import__("pydantic").SecretStr("AIza-test"), http_client=_client(handler))
    r = await gw.generate(ModelRequest(prompt="hello"))
    assert r.text == "hi from gemini"
    assert r.usage["total_tokens"] == 7
    await gw.aclose()


@pytest.mark.asyncio
async def test_gemini_stream():
    def handler(req):
        return httpx.Response(200, text='data: {"candidates":[{"content":{"parts":[{"text":"he"}]}}]}\n\ndata: {"candidates":[{"content":{"parts":[{"text":"llo"}]}}]}\n')  # noqa: E501

    gw = GeminiModelGateway(api_key=__import__("pydantic").SecretStr("AIza-test"), http_client=_client(handler))
    chunks = [c async for c in gw.generate_stream(ModelRequest(prompt="hi"))]
    assert "".join(chunks) == "hello"
    await gw.aclose()


@pytest.mark.asyncio
async def test_gemini_embed():
    def handler(req):
        return httpx.Response(200, json={"embedding": {"values": [0.5, 0.6]}})

    gw = GeminiModelGateway(api_key=__import__("pydantic").SecretStr("AIza-test"), http_client=_client(handler))
    out = await gw.embed(["a"])
    assert out == [[0.5, 0.6]]
    await gw.aclose()


def test_gemini_capabilities():
    gw = GeminiModelGateway(api_key=__import__("pydantic").SecretStr("AIza-test"))
    c = gw.capabilities("gemini-1.5-pro")
    assert c is not None and c.document_input is True and c.embeddings is True


# ---------- Provider wiring ----------

def test_wiring_openai_opt_in():
    s = Settings(openai_api_key=__import__("pydantic").SecretStr("sk-test"))
    gw = build_provider_gateway(s, capability=ModelCapability.TEXT_GENERATION)
    assert gw is not None and gw.provider == "openai"


def test_wiring_anthropic_opt_in():
    s = Settings(anthropic_api_key=__import__("pydantic").SecretStr("sk-ant-test"))
    gw = build_provider_gateway(s, capability=ModelCapability.TEXT_GENERATION)
    assert gw is not None and gw.provider == "anthropic"


def test_wiring_gemini_opt_in():
    s = Settings(gemini_api_key=__import__("pydantic").SecretStr("AIza-test"))
    gw = build_provider_gateway(s, capability=ModelCapability.TEXT_GENERATION)
    assert gw is not None and gw.provider == "gemini"


def test_wiring_none_without_keys():
    s = Settings()
    gw = build_provider_gateway(s, capability=ModelCapability.TEXT_GENERATION)
    assert gw is None


def test_paid_guard_allows_opted_provider():
    g = FreeModelGuard(allowed_paid_providers=frozenset({"openai"}))
    assert g.is_free("openai", "gpt-4o") is True
    assert g.is_free("anthropic", "claude-3-5-sonnet-20241022") is False
