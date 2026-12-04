"""Native Anthropic Messages API gateway (chat, streaming, vision, tool use)."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

import httpx
from pydantic import SecretStr

from deep_research.errors.base import ModelError
from deep_research.models.capabilities import get_capabilities
from deep_research.models.http_client import ManagedAsyncClient
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicModelGateway(ModelGateway):
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str = "claude-3-5-sonnet-20241022",
        vision_model: str | None = None,
        base_url: str = "https://api.anthropic.com",
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        if not api_key.get_secret_value().strip():
            raise ValueError("api_key must not be empty")
        self._api_key = api_key
        self.model = model.strip() or "claude-3-5-sonnet-20241022"
        self.vision_model = (vision_model or self.model).strip()
        self._base_url = base_url.rstrip("/")
        self._http = ManagedAsyncClient(client=http_client, timeout=timeout)
        self._timeout = timeout
        self._max_retries = max(0, max_retries)

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def provider(self) -> str:
        return "anthropic"

    def capabilities(self, model_id: str | None = None) -> Any:
        return get_capabilities("anthropic", model_id or self.model)

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self._api_key.get_secret_value(),
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    def _model_for(self, request: ModelRequest) -> str:
        return self.vision_model if request.image_data else self.model

    def _messages(self, request: ModelRequest) -> list[dict[str, Any]]:
        if request.image_data:
            content: Any = [
                {"type": "text", "text": request.prompt},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _strip_data_url(request.image_data)}},
            ]
        else:
            content = request.prompt
        return [{"role": "user", "content": content}]

    async def generate(self, request: ModelRequest) -> ModelResponse:
        model = self._model_for(request)
        messages = self._messages(request)
        payload: dict[str, Any] = {"model": model, "max_tokens": int(request.parameters.get("max_tokens", 1024)), "messages": messages}
        if "temperature" in request.parameters:
            payload["temperature"] = request.parameters["temperature"]
        if "tools" in request.parameters:
            payload["tools"] = request.parameters["tools"]
        data = await self._post("/v1/messages", payload)
        text = ""
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text += block.get("text", "")
        usage = data.get("usage") or {}
        # Normalize usage to total_tokens if possible
        if "input_tokens" in usage and "output_tokens" in usage and "total_tokens" not in usage:
            usage = {**usage, "total_tokens": usage["input_tokens"] + usage["output_tokens"]}
        return ModelResponse(text=text, usage=usage, model_id=model, raw_response=data)

    async def generate_stream(self, request: ModelRequest) -> AsyncIterator[str]:
        model = self._model_for(request)
        messages = self._messages(request)
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": int(request.parameters.get("max_tokens", 1024)),
            "messages": messages,
            "stream": True,
        }
        if "temperature" in request.parameters:
            payload["temperature"] = request.parameters["temperature"]
        client = self._http.get()
        async with client.stream(
            "POST", f"{self._base_url}/v1/messages", headers=self._headers(), json=payload, timeout=self._timeout
        ) as response:
            if response.status_code >= 400:
                raise ModelError(
                    f"Anthropic returned HTTP {response.status_code}",
                    error_code="provider_http_error",
                    details={"provider": "anthropic", "status": response.status_code},
                )
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                if chunk.get("type") == "content_block_delta":
                    delta = chunk.get("delta", {})
                    if delta.get("type") == "text_delta":
                        text = delta.get("text")
                        if text:
                            yield text

    async def health_check(self) -> bool:
        # Anthropic has no lightweight models endpoint; attempt a tiny request-free check via headers only.
        return bool(self._api_key.get_secret_value().strip())

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:  # noqa: C901 - retry logic
        client = self._http.get()
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.post(
                    f"{self._base_url}{path}", headers=self._headers(), json=payload, timeout=self._timeout
                )
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise ModelError("Anthropic request timed out", error_code="provider_timeout", details={"provider": "anthropic"}) from exc
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise ModelError("Anthropic request failed", error_code="provider_error", details={"provider": "anthropic"}) from exc
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
            if response.status_code >= 400:
                raise ModelError(
                    f"Anthropic returned HTTP {response.status_code}",
                    error_code="provider_http_error",
                    details={"provider": "anthropic", "status": response.status_code},
                )
            try:
                data = response.json()
                if not isinstance(data, dict):
                    raise ModelError(
                        "Anthropic returned non-JSON response",
                        error_code="provider_bad_response",
                        details={"provider": "anthropic"},
                    )
                return data
            except ValueError as exc:
                raise ModelError(
                    "Anthropic returned non-JSON response",
                    error_code="provider_bad_response",
                    details={"provider": "anthropic"},
                ) from exc
        raise ModelError("Anthropic request failed", error_code="provider_error", details={"provider": "anthropic"}) from last_exc


def _strip_data_url(value: str) -> str:
    if "," in value and value.startswith("data:"):
        return value.split(",", 1)[1]
    return value
