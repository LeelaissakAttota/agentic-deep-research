"""Native OpenAI API gateway (chat, streaming, vision, embeddings)."""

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


class OpenAIModelGateway(ModelGateway):
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str = "gpt-4o-mini",
        vision_model: str | None = None,
        embedding_model: str | None = None,
        base_url: str = "https://api.openai.com/v1",
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        if not api_key.get_secret_value().strip():
            raise ValueError("api_key must not be empty")
        self._api_key = api_key
        self.model = model.strip() or "gpt-4o-mini"
        self.vision_model = (vision_model or self.model).strip()
        self.embedding_model = (embedding_model or "text-embedding-3-small").strip()
        self._base_url = base_url.rstrip("/")
        self._http = ManagedAsyncClient(client=http_client, timeout=timeout)
        self._timeout = timeout
        self._max_retries = max(0, max_retries)

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def provider(self) -> str:
        return "openai"

    def capabilities(self, model_id: str | None = None) -> Any:
        return get_capabilities("openai", model_id or self.model)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key.get_secret_value()}", "Content-Type": "application/json"}

    def _model_for(self, request: ModelRequest) -> str:
        return self.vision_model if request.image_data else self.model

    async def generate(self, request: ModelRequest) -> ModelResponse:
        model = self._model_for(request)
        payload: dict[str, Any] = {"model": model, "messages": self._messages(request)}
        if "max_tokens" in request.parameters:
            payload["max_tokens"] = request.parameters["max_tokens"]
        if "temperature" in request.parameters:
            payload["temperature"] = request.parameters["temperature"]

        data = await self._post("/chat/completions", payload)
        choices = data.get("choices") or []
        text = ""
        if choices:
            text = (choices[0].get("message") or {}).get("content") or ""
        return ModelResponse(text=text, usage=data.get("usage") or {}, model_id=model, raw_response=data)

    async def generate_stream(self, request: ModelRequest) -> AsyncIterator[str]:
        model = self._model_for(request)
        payload: dict[str, Any] = {"model": model, "messages": self._messages(request), "stream": True}
        if "max_tokens" in request.parameters:
            payload["max_tokens"] = request.parameters["max_tokens"]
        client = self._http.get()
        async with client.stream(
            "POST", f"{self._base_url}/chat/completions", headers=self._headers(), json=payload, timeout=self._timeout
        ) as response:
            if response.status_code >= 400:
                raise ModelError(
                    f"OpenAI returned HTTP {response.status_code}",
                    error_code="provider_http_error",
                    details={"provider": "openai", "status": response.status_code},
                )
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                delta = (chunk.get("choices") or [{}])[0].get("delta", {})
                content = delta.get("content")
                if content:
                    yield content

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = {"model": self.embedding_model, "input": texts}
        data = await self._post("/embeddings", payload)
        out: list[list[float]] = []
        for item in data.get("data") or []:
            out.append(item.get("embedding") or [])
        return out

    def _messages(self, request: ModelRequest) -> list[dict[str, Any]]:
        if request.image_data:
            return [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": request.prompt},
                        {"type": "image_url", "image_url": {"url": request.image_data}},
                    ],
                }
            ]
        return [{"role": "user", "content": request.prompt}]

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:  # noqa: C901 - retry logic
        client = self._http.get()
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.post(f"{self._base_url}{path}", headers=self._headers(), json=payload, timeout=self._timeout)
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise ModelError("OpenAI request timed out", error_code="provider_timeout", details={"provider": "openai"}) from exc
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise ModelError("OpenAI request failed", error_code="provider_error", details={"provider": "openai"}) from exc
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
            if response.status_code >= 400:
                raise ModelError(
                    f"OpenAI returned HTTP {response.status_code}",
                    error_code="provider_http_error",
                    details={"provider": "openai", "status": response.status_code},
                )
            try:
                data = response.json()
                if not isinstance(data, dict):
                    raise ModelError(
                        "OpenAI returned non-JSON response",
                        error_code="provider_bad_response",
                        details={"provider": "openai"},
                    )
                return data
            except ValueError as exc:
                raise ModelError(
                    "OpenAI returned non-JSON response",
                    error_code="provider_bad_response",
                    details={"provider": "openai"},
                ) from exc
        raise ModelError("OpenAI request failed", error_code="provider_error", details={"provider": "openai"}) from last_exc

    async def health_check(self) -> bool:
        client = self._http.get()
        try:
            response = await client.get(f"{self._base_url}/models", headers=self._headers(), timeout=5.0)
            return response.status_code < 400
        except Exception:
            return False
