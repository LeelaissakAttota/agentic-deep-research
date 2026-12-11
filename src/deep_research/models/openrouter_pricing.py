"""Fail-closed OpenRouter free-price policy.

The guard must not rely on the ``:free`` suffix alone. OpenRouter occasionally
lists a model with a free suffix but a non-zero price (or a price that changes
without an id change), so every model used by a free run is checked against the
live ``GET /api/v1/models`` catalogue: ``pricing.prompt`` and
``pricing.completion`` must both be zero. Missing pricing, a missing model or a
failed catalogue request are refusals, not warnings.

Nothing here writes secrets: the API key is held in a ``SecretStr`` and never
appears in errors, logs or the returned pricing records.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from deep_research.errors.base import ModelError
from deep_research.models.http_client import ManagedAsyncClient

#: Accept the literal "0" and numeric spellings OpenRouter may return ("0.0",
#: "0.000000"). Missing/blank pricing is never treated as free.
_ZERO_TOKENS = frozenset({"0", "0.0", "0.00", "0.000", "0.0000", "0.00000", "0.000000"})


@dataclass(frozen=True, slots=True)
class ModelPricing:
    """Live price row for one OpenRouter model id."""

    model_id: str
    prompt: str | None
    completion: str | None

    @property
    def is_zero_price(self) -> bool:
        """True only when both prompt and completion prices are numerically zero."""
        return _is_zero(self.prompt) and _is_zero(self.completion)


def _is_zero(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return float(value) == 0.0
    text = str(value).strip()
    if text.lower() in _ZERO_TOKENS:
        return True
    try:
        return float(text) == 0.0
    except (TypeError, ValueError):
        return False


class OpenRouterPricingPolicy:
    """Fetch and validate OpenRouter prices for the models a free run may use."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        base_url: str = "https://openrouter.ai/api/v1",
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 15.0,
        cache_ttl_seconds: float = 300.0,
        clock: Any = time.time,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._http = ManagedAsyncClient(client=http_client, timeout=timeout)
        self._timeout = timeout
        self._ttl = max(0.0, float(cache_ttl_seconds))
        self._clock = clock
        self._pricing: dict[str, ModelPricing] | None = None
        self._loaded_at = 0.0

    async def aclose(self) -> None:
        """Close only the client owned by this policy."""
        await self._http.aclose()

    async def pricing(self, *, force: bool = False) -> dict[str, ModelPricing]:
        """Return the live model-id -> price map, refreshing at most once per TTL."""
        now = self._clock()
        if not force and self._pricing is not None and (now - self._loaded_at) < self._ttl:
            return dict(self._pricing)
        rows = await self._fetch()
        self._pricing = rows
        self._loaded_at = now
        return dict(rows)

    async def assert_zero_price(self, model_id: str) -> ModelPricing:
        """Refuse unless ``model_id`` is a :free model whose prompt/completion are both 0."""
        if not model_id.endswith(":free"):
            raise ModelError(
                f"Model '{model_id}' is not an OpenRouter free (:free) model",
                error_code="paid_model_rejected",
                details={"model": model_id},
            )
        rows = await self.pricing()
        pricing = rows.get(model_id)
        if pricing is None:
            raise ModelError(
                f"Model '{model_id}' is not listed in the live OpenRouter /models catalogue",
                error_code="model_not_found",
                details={"model": model_id},
            )
        if not pricing.is_zero_price:
            raise ModelError(
                f"Model '{model_id}' is not free (prompt={pricing.prompt!r}, completion={pricing.completion!r})",
                error_code="pricing_not_free",
                details={
                    "model": model_id,
                    "prompt": pricing.prompt,
                    "completion": pricing.completion,
                },
            )
        return pricing

    async def _fetch(self) -> dict[str, ModelPricing]:
        client = self._http.get()
        try:
            response = await client.get(
                f"{self._base_url}/models",
                headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise ModelError(
                "OpenRouter pricing catalogue timed out",
                error_code="pricing_catalog_timeout",
                details={"provider": "openrouter"},
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelError(
                "OpenRouter pricing catalogue request failed",
                error_code="pricing_catalog_unavailable",
                details={"provider": "openrouter"},
            ) from exc
        if response.status_code >= 400:
            raise ModelError(
                f"OpenRouter pricing catalogue error (HTTP {response.status_code})",
                error_code="pricing_catalog_http_error",
                details={"provider": "openrouter", "status_code": response.status_code},
            )
        try:
            payload: Any = response.json()
            rows = payload["data"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelError(
                "OpenRouter pricing catalogue returned a malformed response",
                error_code="pricing_catalog_malformed",
                details={"provider": "openrouter"},
            ) from exc
        if not isinstance(rows, list):
            raise ModelError(
                "OpenRouter pricing catalogue data is not a list",
                error_code="pricing_catalog_malformed",
                details={"provider": "openrouter"},
            )
        out: dict[str, ModelPricing] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            model_id = row.get("id")
            if not isinstance(model_id, str) or not model_id.endswith(":free"):
                continue
            pricing = row.get("pricing")
            prompt = completion = None
            if isinstance(pricing, dict):
                prompt = pricing.get("prompt")
                completion = pricing.get("completion")
            out[model_id] = ModelPricing(model_id=model_id, prompt=prompt, completion=completion)
        return out
