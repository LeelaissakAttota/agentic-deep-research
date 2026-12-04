"""Model gateway decorator that records real token usage against a run budget.

Production agent decisions funnel through ``ask_json`` -> ``gateway.generate()``.
Wrapping the provider gateway here means every model call — planning, evaluation,
analysis, tool choice, claim verification and reporting — is metered exactly
once, with the token count the provider actually reported.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse


class MeteredModelGateway(ModelGateway):
    """Forward calls to ``inner`` and report ``usage.total_tokens`` after each one."""

    def __init__(
        self,
        inner: ModelGateway,
        record_tokens: Callable[[int], None],
        *,
        fallback_tokens: int = 1,
        record_usage: Callable[[Any, Any], None] | None = None,
    ) -> None:
        self.inner = inner
        # Step 5: optional per-call ledger hook (model id + usage dict); never fails a call.
        self._record_usage_hook = record_usage
        self._record_tokens = record_tokens
        if fallback_tokens < 1:
            raise ValueError("fallback_tokens must be at least 1")
        self._fallback_tokens = fallback_tokens

    async def generate(self, request: ModelRequest) -> ModelResponse:
        response = await self.inner.generate(request)
        self._record_usage(response)
        return response

    async def transcribe(self, request: ModelRequest) -> ModelResponse:
        response = await self.inner.transcribe(request)
        self._record_usage(response)
        return response

    async def health_check(self) -> bool:
        return await self.inner.health_check()

    def _record_usage(self, response: ModelResponse) -> None:
        usage = getattr(response, "usage", None)
        tokens: int | None = None
        if isinstance(usage, dict):
            raw = usage.get("total_tokens", 0)
            # Zero/absent/non-integer usage is not evidence of a free call: it
            # usually means the provider did not report token consumption.
            if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                tokens = raw
        # A provider that omits or reformats usage must not silently bypass the
        # token budget. Charge the smallest conservative unit and let the next
        # before_call enforce the cap; request-count/time limits still apply.
        if self._record_usage_hook is not None:
            try:
                self._record_usage_hook(getattr(response, "model_id", None), usage)
            except Exception:  # noqa: BLE001 - accounting must never fail an answered call
                pass
        self._record_tokens(tokens if tokens is not None else self._fallback_tokens)
