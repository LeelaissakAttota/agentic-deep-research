"""Free-only model policy guard.

``FreeModelGuard`` is evaluated before any provider call. It rejects any
(provider, model) pair that is not explicitly free, and any request whose
declared capability does not match the gateway's capability.
"""

from __future__ import annotations

from enum import Enum

from deep_research.errors.base import ModelError
from deep_research.models.openrouter_pricing import OpenRouterPricingPolicy


class ModelCapability(str, Enum):
    """Capabilities a model gateway can be authorised for."""

    TEXT_GENERATION = "text_generation"
    VISION = "vision"
    AUDIO_TRANSCRIPTION = "audio_transcription"


#: Synthetic provider ids whose routing is already restricted to a vetted
#: free-only registry (see ``free_stt_router.STT_PROVIDER_REGISTRY``).
_FREE_ROUTER_PROVIDERS: frozenset[str] = frozenset({"free_stt_router"})


class FreeModelGuard:
    """Reject unknown/paid models and capability mismatches before a call."""

    def __init__(
        self,
        extra_allowed: frozenset[tuple[str, str]] | None = None,
        allowed_paid_providers: frozenset[str] | None = None,
        pricing_policy: OpenRouterPricingPolicy | None = None,
    ) -> None:
        self._extra_allowed = extra_allowed or frozenset()
        self._allowed_paid = allowed_paid_providers or frozenset()
        #: Live price checker for OpenRouter. Without it an OpenRouter model cannot
        #: be approved: the :free suffix alone is not sufficient (fail closed).
        self._pricing_policy = pricing_policy

    @property
    def requires_live_pricing(self) -> bool:
        """Whether this guard was configured to verify live OpenRouter pricing."""
        return self._pricing_policy is not None

    def is_free(self, provider: str, model_id: str) -> bool:
        if (provider, model_id) in self._extra_allowed:
            return True
        if provider in _FREE_ROUTER_PROVIDERS:
            return True
        if provider == "openrouter":
            # The suffix is necessary but not sufficient: assert_zero_price()
            # also requires the live /models row to be priced 0/0.
            return model_id.endswith(":free")
        # Self-hosted/local endpoints are free by definition (operator-owned).
        if provider == "local":
            return True
        # User/org-opted paid providers.
        if provider in self._allowed_paid:
            return True
        return False

    def check(
        self,
        *,
        provider: str,
        model_id: str,
        capability: ModelCapability,
        requested_capability: str | None = None,
    ) -> None:
        if requested_capability is not None and requested_capability != capability.value:
            raise ModelError(
                f"Requested capability '{requested_capability}' does not match gateway capability '{capability.value}'",
                error_code="capability_mismatch",
                details={"provider": provider, "model": model_id},
            )
        if not self.is_free(provider, model_id):
            raise ModelError(
                f"Model '{provider}/{model_id}' is not an approved free model",
                error_code="paid_model_rejected",
                details={"provider": provider, "model": model_id},
            )

    async def assert_call_allowed(
        self,
        *,
        provider: str,
        model_id: str,
        capability: ModelCapability,
        requested_capability: str | None = None,
    ) -> None:
        """Fail-closed per-call check: free suffix plus live zero pricing for OpenRouter."""
        self.check(
            provider=provider,
            model_id=model_id,
            capability=capability,
            requested_capability=requested_capability,
        )
        if provider != "openrouter":
            return
        if self._pricing_policy is None:
            raise ModelError(
                "OpenRouter pricing policy is not configured; refusing to call a model",
                error_code="pricing_policy_missing",
                details={"provider": provider, "model": model_id},
            )
        await self._pricing_policy.assert_zero_price(model_id)

    async def assert_models_free(
        self,
        *,
        provider: str,
        model_ids: list[str] | tuple[str, ...],
        capability: ModelCapability,
        requested_capability: str | None = None,
    ) -> None:
        """Refuse the run unless every listed model passes the free/zero-price check."""
        for model_id in dict.fromkeys(model_ids):
            await self.assert_call_allowed(
                provider=provider,
                model_id=model_id,
                capability=capability,
                requested_capability=requested_capability,
            )
