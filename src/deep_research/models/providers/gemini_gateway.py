"""Native Google Gemini API gateway (chat, streaming, vision, embeddings)."""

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


class GeminiModelGateway(ModelGateway):
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str = "gemini-1.5-flash",
        vision_model: str | None = None,
        embedding_model: str | None = None,
        base_url: str = "https://generativelanguage.googleapis.com",
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        if not api_key.get_secret_value().strip():
            raise ValueError("api_key must not be empty")
        self._api_key = api_key
        self.model = model.strip() or "gemini-1.5-flash"
        self.vision_model = (vision_model or self.model).strip()
        self.embedding_model = (embedding_model or "text-embedding-004").strip()
        self._base_url = base_url.rstrip("/")
        self._http = ManagedAsyncClient(client=http_client, timeout=timeout)
        self._timeout = timeout
        self._max_retries = max(0, max_retries)

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def provider(self) -> str:
        return "gemini"

    def capabilities(self, model_id: str | None = None) -> Any:
        return get_capabilities("gemini", model_id or self.model)

    def _model_for(self, request: ModelRequest) -> str:
        return self.vision_model if request.image_data else self.model

    def _contents(self, request: ModelRequest) -> list[dict[str, Any]]:
        if request.image_data:
            return [
                {
                    "parts": [
                        {"text": request.prompt},
                        {"inline_data": {"mime_type": "image/png", "data": _strip_data_url(request.image_data)}},
                    ]
                }
            ]
        return [{"parts": [{"text": request.prompt}]}]

    async def generate(self, request: ModelRequest) -> ModelResponse:
        model = self._model_for(request)
        payload: dict[str, Any] = {"contents": self._contents(request)}
        gen_config: dict[str, Any] = {}
        if "max_tokens" in request.parameters:
            gen_config["maxOutputTokens"] = request.parameters["max_tokens"]
        if "temperature" in request.parameters:
            gen_config["temperature"] = request.parameters["temperature"]
        if gen_config:
            payload["generationConfig"] = gen_config
        data = await self._post(f"/v1beta/models/{model}:generateContent", payload)
        text = ""
        for cand in data.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                text += part.get("text", "")
        usage = data.get("usageMetadata") or {}
        if "totalTokenCount" in usage and "total_tokens" not in usage:
            usage = {**usage, "total_tokens": usage.get("totalTokenCount")}
        return ModelResponse(text=text, usage=usage, model_id=model, raw_response=data)

    async def generate_stream(self, request: ModelRequest) -> AsyncIterator[str]:
        model = self._model_for(request)
        payload: dict[str, Any] = {"contents": self._contents(request)}
        gen_config: dict[str, Any] = {}
        if "max_tokens" in request.parameters:
            gen_config["maxOutputTokens"] = request.parameters["max_tokens"]
        if gen_config:
            payload["generationConfig"] = gen_config
        client = self._http.get()
        url = f"{self._base_url}/v1beta/models/{model}:streamGenerateContent?alt=sse&key={self._api_key.get_secret_value()}"
        async with client.stream("POST", url, json=payload, timeout=self._timeout) as response:
            if response.status_code >= 400:
                raise ModelError(
                    f"Gemini returned HTTP {response.status_code}",
                    error_code="provider_http_error",
                    details={"provider": "gemini", "status": response.status_code},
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
                for cand in chunk.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        text = part.get("text")
                        if text:
                            yield text

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self.embedding_model
        out: list[list[float]] = []
        for t in texts:
            payload = {"model": f"models/{model}", "content": {"parts": [{"text": t}]}}
            data = await self._post(f"/v1beta/models/{model}:embedContent", payload)
            emb = (data.get("embedding") or {}).get("values")
            out.append(emb or [])
        return out

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:  # noqa: C901 - retry logic
        client = self._http.get()
        url = f"{self._base_url}{path}?key={self._api_key.get_secret_value()}"
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.post(url, json=payload, timeout=self._timeout)
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise ModelError("Gemini request timed out", error_code="provider_timeout", details={"provider": "gemini"}) from exc
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise ModelError("Gemini request failed", error_code="provider_error", details={"provider": "gemini"}) from exc
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
            if response.status_code >= 400:
                raise ModelError(
                    f"Gemini returned HTTP {response.status_code}",
                    error_code="provider_http_error",
                    details={"provider": "gemini", "status": response.status_code},
                )
            try:
                data = response.json()
                if not isinstance(data, dict):
                    raise ModelError(
                        "Gemini returned non-JSON response",
                        error_code="provider_bad_response",
                        details={"provider": "gemini"},
                    )
                return data
            except ValueError as exc:
                raise ModelError(
                    "Gemini returned non-JSON response",
                    error_code="provider_bad_response",
                    details={"provider": "gemini"},
                ) from exc
        raise ModelError("Gemini request failed", error_code="provider_error", details={"provider": "gemini"}) from last_exc

    async def health_check(self) -> bool:
        client = self._http.get()
        try:
            url = f"{self._base_url}/v1beta/models?key={self._api_key.get_secret_value()}"
            response = await client.get(url, timeout=5.0)
            return response.status_code < 400
        except Exception:
            return False


def _strip_data_url(value: str) -> str:
    if "," in value and value.startswith("data:"):
        return value.split(",", 1)[1]
    return value
