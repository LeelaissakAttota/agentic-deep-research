"""Gateway wrapper that enforces ``FreeModelGuard`` before every call."""

from __future__ import annotations

from typing import Any

from deep_research.core.free_model_guard import FreeModelGuard, ModelCapability
from deep_research.errors.base import ModelError
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse


class GuardedModelGateway(ModelGateway):
    """Delegate to ``inner`` only after the free-model policy check passes."""

    def __init__(
        self,
        inner: ModelGateway,
        *,
        model_id: str,
        provider: str,
        capability: ModelCapability,
        guard: FreeModelGuard,
        metrics: Any | None = None,
    ) -> None:
        self._inner = inner
        self.model_id = model_id
        self.provider = provider
        self.capability = capability
        self._guard = guard
        self._metrics = metrics

    def _check(self, request: ModelRequest, expected: tuple[ModelCapability, ...]) -> None:
        if self.capability not in expected:
            raise ModelError(
                f"Gateway capability '{self.capability.value}' cannot serve this operation",
                error_code="capability_mismatch",
                details={"provider": self.provider, "model": self.model_id},
            )
        requested = request.parameters.get("required_capability")
        self._guard.check(
            provider=self.provider,
            model_id=self.model_id,
            capability=self.capability,
            requested_capability=str(requested) if requested is not None else None,
        )

    async def _check_async(self, request: ModelRequest, expected: tuple[ModelCapability, ...]) -> None:
        """Same gate, but with the live OpenRouter price check before any call."""
        if self.capability not in expected:
            raise ModelError(
                f"Gateway capability '{self.capability.value}' cannot serve this operation",
                error_code="capability_mismatch",
                details={"provider": self.provider, "model": self.model_id},
            )
        requested = request.parameters.get("required_capability")
        # Only guards configured for live OpenRouter pricing need the async
        # price check. Other guards (local/paid providers, duck-typed test
        # doubles, or a bare guard used by an offline tool) keep the original
        # synchronous policy check. Production OpenRouter wiring always
        # supplies a pricing policy, so the fail-closed live path is unchanged.
        checker = getattr(self._guard, "assert_call_allowed", None)
        if callable(checker) and getattr(self._guard, "requires_live_pricing", False):
            await checker(
                provider=self.provider,
                model_id=self.model_id,
                capability=self.capability,
                requested_capability=str(requested) if requested is not None else None,
            )
        else:
            self._guard.check(
                provider=self.provider,
                model_id=self.model_id,
                capability=self.capability,
                requested_capability=str(requested) if requested is not None else None,
            )

    def _count_provider_attempt(self) -> None:
        """Count one real provider invocation, never a rejected/blocked call.

        This is the single instrumentation point for ``adr_model_calls_total``:
        it counts provider attempts (retries are separate real calls), uses only
        the bounded ``kind`` label, and can never break the model call itself.
        """
        if self._metrics is None:
            return
        try:
            self._metrics.increment("adr_model_calls_total", kind="model")
        except Exception:  # instrumentation must never break the instrumented operation
            return

    async def generate(self, request: ModelRequest) -> ModelResponse:
        await self._check_async(request, (ModelCapability.TEXT_GENERATION, ModelCapability.VISION))
        self._count_provider_attempt()
        return await self._inner.generate(request)

    async def transcribe(self, request: ModelRequest) -> ModelResponse:
        await self._check_async(request, (ModelCapability.AUDIO_TRANSCRIPTION,))
        self._count_provider_attempt()
        return await self._inner.transcribe(request)

    async def health_check(self) -> bool:
        return await self._inner.health_check()
