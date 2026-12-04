"""OpenAI-compatible chat-completions gateway for local/self-hosted models.

Supports Ollama, LM Studio, llama.cpp server, vLLM and any other endpoint that
implements the OpenAI ``/chat/completions`` API. Self-hosted models are treated
as free (no paid-provider path). This gateway does NOT auto-discover models; the
operator pins a model id via configuration.
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import SecretStr

from deep_research.errors.base import ModelError
from deep_research.models.http_client import ManagedAsyncClient
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse


class OpenAICompatModelGateway(ModelGateway):
    """Minimal OpenAI-compatible chat gateway for local/self-hosted endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: SecretStr | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not base_url.strip():
            raise ValueError("base_url must not be empty")
        if not model.strip():
            raise ValueError("model must not be empty")
        self._base_url = base_url.rstrip("/")
        self.model = model.strip()
        self._api_key = api_key
        self._http = ManagedAsyncClient(client=http_client, timeout=timeout)
        self._timeout = timeout

    def capabilities(self, model_id: str | None = None) -> Any:
        from deep_research.models.capabilities import ModelCapabilities

        return ModelCapabilities(provider="local", model_id=model_id or self.model, text_generation=True)

    async def aclose(self) -> None:
        await self._http.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key is not None:
            value = self._api_key.get_secret_value().strip()
            if value:
                headers["Authorization"] = f"Bearer {value}"
        return headers

    async def generate(self, request: ModelRequest) -> ModelResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        if "max_tokens" in request.parameters:
            payload["max_tokens"] = request.parameters["max_tokens"]
        if request.image_data:
            payload["messages"] = [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": request.prompt},
                        {"type": "image_url", "image_url": {"url": request.image_data}},
                    ],
                }
            ]

        client = self._http.get()
        try:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise ModelError(
                "Local provider request timed out",
                error_code="provider_timeout",
                details={"provider": "local", "model": self.model},
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelError(
                "Local provider request failed",
                error_code="provider_error",
                details={"provider": "local", "model": self.model},
            ) from exc

        if response.status_code >= 400:
            raise ModelError(
                f"Local provider returned HTTP {response.status_code}",
                error_code="provider_http_error",
                details={"provider": "local", "model": self.model, "status": response.status_code},
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ModelError(
                "Local provider returned non-JSON response",
                error_code="provider_bad_response",
                details={"provider": "local", "model": self.model},
            ) from exc

        choices = data.get("choices") or []
        if not choices:
            raise ModelError(
                "Local provider returned no choices",
                error_code="provider_empty_response",
                details={"provider": "local", "model": self.model},
            )
        text = (choices[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        return ModelResponse(text=text, usage=usage, model_id=self.model, raw_response=data)

    async def health_check(self) -> bool:
        client = self._http.get()
        try:
            response = await client.get(f"{self._base_url}/models", timeout=5.0)
            return response.status_code < 400
        except Exception:
            return False
