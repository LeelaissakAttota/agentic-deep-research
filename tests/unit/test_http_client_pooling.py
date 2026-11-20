"""Managed async HTTP client reuse, limits and lifecycle (P2-02)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from deep_research.models.http_client import ManagedAsyncClient, client_limits
from deep_research.models.openrouter_catalog import OpenRouterFreeModelCatalog
from deep_research.models.providers.openrouter_gateway import OpenRouterModelGateway

CALLS: list[str] = []


def _response(request: httpx.Request) -> httpx.Response:
    CALLS.append(request.url.path)
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "m1:free", "name": "m1", "pricing": {"prompt": "0"}}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})


def test_client_limits_are_bounded() -> None:
    limits = client_limits(7, 3)
    assert limits.max_connections == 7 and limits.max_keepalive_connections == 3
    fallback = client_limits(0, -1)
    assert fallback.max_connections == 20 and fallback.max_keepalive_connections == 10


def test_manager_reuses_owned_client_and_closes_it() -> None:
    async def run() -> None:
        manager = ManagedAsyncClient(timeout=3.0)
        first = manager.get()
        assert manager.get() is first
        assert manager.owns_client
        assert first.timeout.connect == 3.0
        await manager.aclose()
        assert not manager.owns_client
        assert manager.get() is not first
        await manager.aclose()

    asyncio.run(run())


def test_injected_client_is_used_and_not_closed() -> None:
    class TrackingClient(httpx.AsyncClient):
        closed = False

        async def aclose(self) -> None:
            self.closed = True
            await super().aclose()

    async def run() -> None:
        injected = TrackingClient(transport=httpx.MockTransport(_response))
        manager = ManagedAsyncClient(client=injected)
        assert manager.get() is injected
        await manager.aclose()
        assert injected.closed is False
        await injected.aclose()

    asyncio.run(run())


def test_gateway_shares_one_client_with_catalog() -> None:
    CALLS.clear()
    transport = httpx.MockTransport(_response)

    async def run() -> None:
        async with httpx.AsyncClient(transport=transport) as client:
            from pydantic import SecretStr

            gateway = OpenRouterModelGateway(api_key=SecretStr("test-key"), http_client=client)
            assert gateway._catalog._http is gateway._http  # noqa: SLF001 - test asserts shared pool
            response = await gateway.generate(_request())
            assert response.text == "ok"
            assert len(CALLS) >= 2
            await gateway.aclose()
            assert client.is_closed is False

    asyncio.run(run())


def test_gateway_owned_client_closes_on_aclose() -> None:
    CALLS.clear()

    async def run() -> None:
        from pydantic import SecretStr

        gateway = OpenRouterModelGateway(api_key=SecretStr("test-key"))
        gateway._http.get()  # noqa: SLF001 - force creation without a network call
        owned = gateway._http._owned  # noqa: SLF001
        assert owned is not None
        await gateway.aclose()
        assert owned.is_closed
        assert gateway._http._owned is None  # noqa: SLF001

    asyncio.run(run())


def test_timeout_and_failure_semantics_preserved() -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    async def run() -> None:
        from pydantic import SecretStr

        client = httpx.AsyncClient(transport=httpx.MockTransport(failing))
        catalog = OpenRouterFreeModelCatalog(api_key=SecretStr("k"), http_client=client)
        with pytest.raises(Exception):
            await catalog._fetch()  # noqa: SLF001 - focused provider test
        await client.aclose()

    asyncio.run(run())


def _request() -> Any:
    from deep_research.models.model_gateway import ModelRequest

    return ModelRequest(model="auto", prompt="hi")
