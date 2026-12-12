"""Provider wiring — factory for the real model-provider path (G-12).

This module provides a single factory function ``build_provider_gateway``
that constructs the live model-provider path when credentials are configured,
or returns ``None`` when no credentials are present (preserving offline-safe
behaviour).

Usage pattern::

    from deep_research.core.provider_wiring import build_provider_gateway

    # In application startup:
    provider_gateway = build_provider_gateway(settings)

    if provider_gateway is not None:
        # Live path: policy-guarded → OpenRouter
        routed = RoutedModelGateway(
            routes=[ModelRoute(name="openrouter", gateway=provider_gateway)],
            harness=harness,
        )
    else:
        # Offline/deterministic path: no live provider
        routed = None

Architecture contract
---------------------
* ``build_provider_gateway`` returns ``None`` when ``settings.openrouter_api_key``
  is absent or empty.  No network socket is opened.
* When a key is present, it builds ``OpenRouterModelGateway`` wrapped inside
  ``GuardedModelGateway``.
* ``GuardedModelGateway`` enforces ``FreeModelGuard`` before any provider call.
* Credentials are held in ``SecretStr``; they never appear in repr or logs.
* No implicit network calls occur during import, construction, or startup.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from deep_research.core.config import Settings
from deep_research.core.free_model_guard import FreeModelGuard, ModelCapability
from deep_research.models.guarded_gateway import GuardedModelGateway
from deep_research.models.model_gateway import ModelGateway
from deep_research.models.free_stt_router import (
    FreeSTTProviderRouter,
    HuggingFaceTranscriptionProvider,
    NVIDIATranscriptionProvider,
    STTProvider,
)
from deep_research.models.openrouter_catalog import (
    AUTO_GUARD_MODEL_ID,
    AUTO_MODEL_ID,
    OpenRouterFreeModelCatalog,
    default_cache_path,
)
from deep_research.models.openrouter_pricing import OpenRouterPricingPolicy
from deep_research.models.providers.anthropic_gateway import AnthropicModelGateway
from deep_research.models.providers.gemini_gateway import GeminiModelGateway
from deep_research.models.providers.openai_compat_gateway import OpenAICompatModelGateway
from deep_research.models.providers.openai_gateway import OpenAIModelGateway
from deep_research.models.providers.openrouter_gateway import OpenRouterModelGateway


def _build_local_gateway(
    settings: Settings,
    capability: ModelCapability,
    guard: FreeModelGuard | None,
    metrics: Any | None,
) -> GuardedModelGateway | None:
    local_base = (settings.local_base_url or "").strip()
    local_model = (settings.local_model or "").strip()
    if not (local_base and local_model):
        return None
    raw_gateway: ModelGateway = OpenAICompatModelGateway(
        base_url=local_base,
        model=local_model,
        api_key=settings.local_api_key,
    )
    return GuardedModelGateway(
        raw_gateway,
        model_id=local_model,
        provider="local",
        capability=capability,
        guard=guard or FreeModelGuard(),
        metrics=metrics,
    )


def _build_native_gateway(
    settings: Settings,
    capability: ModelCapability,
    guard: FreeModelGuard | None,
    metrics: Any | None,
) -> GuardedModelGateway | None:
    is_vision = capability == ModelCapability.VISION
    # OpenAI
    if settings.openai_api_key is not None and settings.openai_api_key.get_secret_value().strip():
        model = settings.openai_vision_model if is_vision else settings.openai_model
        raw: ModelGateway = OpenAIModelGateway(
            api_key=settings.openai_api_key,
            model=model,
            vision_model=settings.openai_vision_model,
            base_url=settings.openai_base_url,
        )
        return GuardedModelGateway(
            raw,
            model_id=model,
            provider="openai",
            capability=capability,
            guard=guard or FreeModelGuard(allowed_paid_providers=frozenset({"openai"})),
            metrics=metrics,
        )
    # Anthropic
    if settings.anthropic_api_key is not None and settings.anthropic_api_key.get_secret_value().strip():
        model = settings.anthropic_vision_model if is_vision else settings.anthropic_model
        raw = AnthropicModelGateway(
            api_key=settings.anthropic_api_key,
            model=model,
            vision_model=settings.anthropic_vision_model,
            base_url=settings.anthropic_base_url,
        )
        return GuardedModelGateway(
            raw,
            model_id=model,
            provider="anthropic",
            capability=capability,
            guard=guard or FreeModelGuard(allowed_paid_providers=frozenset({"anthropic"})),
            metrics=metrics,
        )
    # Gemini
    if settings.gemini_api_key is not None and settings.gemini_api_key.get_secret_value().strip():
        model = settings.gemini_vision_model if is_vision else settings.gemini_model
        raw = GeminiModelGateway(
            api_key=settings.gemini_api_key,
            model=model,
            vision_model=settings.gemini_vision_model,
            base_url=settings.gemini_base_url,
        )
        return GuardedModelGateway(
            raw,
            model_id=model,
            provider="gemini",
            capability=capability,
            guard=guard or FreeModelGuard(allowed_paid_providers=frozenset({"gemini"})),
            metrics=metrics,
        )
    return None


def _build_text_vision_gateway(
    settings: Settings,
    capability: ModelCapability,
    guard: FreeModelGuard | None,
    metrics: Any | None,
) -> ModelGateway | None:
    # Native paid providers (opt-in via credentials + user/org policy).
    native = _build_native_gateway(settings, capability, guard, metrics)
    if native is not None:
        return native

    local_gateway = _build_local_gateway(settings, capability, guard, metrics)
    if local_gateway is not None:
        return local_gateway

    if settings.openrouter_api_key is None:
        return None
    key_value = settings.openrouter_api_key.get_secret_value()
    if not key_value.strip():
        return None

    configured = settings.openrouter_vision_model if capability == ModelCapability.VISION else settings.openrouter_model
    if capability == ModelCapability.TEXT_GENERATION:
        # DEEP_RESEARCH_LLM_MODEL is an explicit pin; "auto" must not override
        # an explicit DEEP_RESEARCH_OPENROUTER_MODEL (or the default).
        llm_pin = (settings.llm_model or "").strip()
        if llm_pin and llm_pin.lower() != "auto":
            configured = llm_pin
    configured = (configured or AUTO_MODEL_ID).strip() or AUTO_MODEL_ID
    kind = "vision" if capability == ModelCapability.VISION else "text"
    # A live pricing check is mandatory for OpenRouter: the :free suffix alone
    # is not enough. The policy caches /models for a short window and is closed
    # with the gateway.
    pricing_policy = OpenRouterPricingPolicy(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        timeout=15.0,
        cache_ttl_seconds=300.0,
    )
    raw_gateway: ModelGateway = OpenRouterModelGateway(
        api_key=settings.openrouter_api_key,
        model=configured,
        base_url=settings.openrouter_base_url,
        catalog=_shared_catalog(settings, metrics=metrics),
        pricing_policy=pricing_policy,
        kind=kind,  # type: ignore[arg-type]
    )
    guard_model = AUTO_GUARD_MODEL_ID if configured == AUTO_MODEL_ID else configured
    return GuardedModelGateway(
        raw_gateway,
        model_id=guard_model,
        provider="openrouter",
        capability=capability,
        guard=guard or FreeModelGuard(pricing_policy=pricing_policy),
        metrics=metrics,
    )


PAID_TEXT_PROVIDERS = frozenset({"openai", "anthropic", "gemini"})


def _has_secret(value: Any) -> bool:
    return bool(value is not None and value.get_secret_value().strip())


def text_provider_name(settings: Settings) -> str | None:
    """Which text provider ``build_provider_gateway`` would use, without building anything.

    Same precedence as :func:`_build_text_vision_gateway`: native paid providers
    (openai, anthropic, gemini), then a local OpenAI-compatible endpoint, then
    OpenRouter (free-model guarded). Reads configuration only - no network, no
    client construction - and never returns or logs a key value.
    """
    if _has_secret(settings.openai_api_key):
        return "openai"
    if _has_secret(settings.anthropic_api_key):
        return "anthropic"
    if _has_secret(settings.gemini_api_key):
        return "gemini"
    if (settings.local_base_url or "").strip() and (settings.local_model or "").strip():
        return "local"
    if _has_secret(settings.openrouter_api_key):
        return "openrouter"
    return None


def build_provider_gateway(
    settings: Settings,
    *,
    guard: FreeModelGuard | None = None,
    capability: ModelCapability | None = ModelCapability.TEXT_GENERATION,
    metrics: Any | None = None,
) -> ModelGateway | None:
    """Build a policy-guarded provider gateway from application settings.

    Dispatch by capability:
    * TEXT_GENERATION / VISION: OpenRouter path (requires OpenRouter key)
    * AUDIO_TRANSCRIPTION: free STT router (requires NVIDIA/HF/OpenRouter key for STT)
    * Other capabilities: None (offline/deterministic)

    Returns ``None`` when no required credentials are configured so that the
    calling code can choose to remain deterministic/offline.

    The returned gateway (when not None) enforces ``FreeModelGuard`` before
    every call — unknown and paid models are rejected before the provider is
    contacted.
    """
    # ----- AUDIO_TRANSCRIPTION: free multi-provider STT router -----
    if capability == ModelCapability.AUDIO_TRANSCRIPTION:
        # Requires at least one of the three STT keys to be present.
        has_any_stt_key = bool(
            settings.nvidia_api_key
            and settings.nvidia_api_key.get_secret_value().strip()
            or settings.huggingface_api_key
            and settings.huggingface_api_key.get_secret_value().strip()
            or settings.openrouter_api_key
            and settings.openrouter_api_key.get_secret_value().strip()
        )
        if not has_any_stt_key:
            return None

        # Build the provider instances from whichever keys are present.
        providers: list[STTProvider] = []
        if settings.nvidia_api_key and settings.nvidia_api_key.get_secret_value().strip():
            providers.append(
                NVIDIATranscriptionProvider(
                    api_key=settings.nvidia_api_key,
                    # Use the default endpoint from the model's catalog page.
                    endpoint="https://2b940e91-a70e-4483-a958-d50408b96589.invocation.api.nvcf.nvidia.com/v1/audio/transcriptions",
                    language="en-US",  # sensible default; can be overridden via settings later if needed
                )
            )
        if settings.huggingface_api_key and settings.huggingface_api_key.get_secret_value().strip():
            providers.append(
                HuggingFaceTranscriptionProvider(
                    api_key=settings.huggingface_api_key,
                    # default base_url and model_id are correct for the serverless endpoint
                )
            )
        if settings.openrouter_api_key and settings.openrouter_api_key.get_secret_value().strip():
            # OpenRouter as a free STT option is ONLY allowed if the exact free model
            # is verified as executable and free via the official STT catalog.
            # As of 2026-10-02, no such model exists, so we DO NOT register it.
            # However, we keep the transport code in place so that if a future
            # verified free STT model appears, enabling it only requires adding the
            # exact (provider_id, model_id) pair to STT_PROVIDER_REGISTRY in
            # free_stt_router.py and restarting.  The router will then pick it up
            # automatically because it reads the registry at import time.
            # For now we skip adding OpenRouter to avoid violating the free-only policy.
            pass

        if not providers:
            # No usable STT provider despite a key being present (should not happen)
            return None

        raw_router = FreeSTTProviderRouter(providers)
        return GuardedModelGateway(
            raw_router,
            model_id="free_stt_router",  # synthetic ID for logging/tracing
            provider="free_stt_router",
            capability=capability,
            guard=guard or FreeModelGuard(),
            metrics=metrics,
        )

    # ----- TEXT_GENERATION / VISION -----
    if capability in (ModelCapability.TEXT_GENERATION, ModelCapability.VISION):
        return _build_text_vision_gateway(settings, capability, guard, metrics)

    # ----- all other capabilities: no live provider -----
    return None


_CATALOGS: dict[tuple[str, str, str, int, int], OpenRouterFreeModelCatalog] = {}
# Bound the process-global catalog cache: every distinct key/config combination
# would otherwise keep an HTTP client and its connection pool alive forever.
_MAX_CATALOGS = 8


def resolve_model_cache_path(settings: Settings) -> Path | None:
    """Configured cache file, the per-user default, or ``None`` when disabled ('off')."""

    raw = (settings.openrouter_model_cache_path or "").strip()
    if raw.lower() in ("off", "none", "disabled", "0"):
        return None
    return Path(raw).expanduser() if raw else default_cache_path()


def _shared_catalog(settings: Settings, *, metrics: Any | None = None) -> OpenRouterFreeModelCatalog:
    """One catalog per process+config so text and vision gateways share discovery/probing."""

    assert settings.openrouter_api_key is not None
    path = resolve_model_cache_path(settings)
    # In-memory key only: a key fingerprint (never persisted) keeps different accounts apart.
    fingerprint = hashlib.sha256(settings.openrouter_api_key.get_secret_value().encode()).hexdigest()[:16]
    key = (
        fingerprint,
        settings.openrouter_base_url,
        str(path or ""),
        settings.openrouter_model_cache_seconds,
        settings.openrouter_probe_count,
    )
    catalog = _CATALOGS.get(key)
    if catalog is None:
        catalog = OpenRouterFreeModelCatalog(
            api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
            cache_ttl_seconds=float(settings.openrouter_model_cache_seconds),
            cache_path=path,
            probe_count=settings.openrouter_probe_count,
            probe_timeout=settings.openrouter_probe_timeout_seconds,
            metrics=metrics,
        )
        if len(_CATALOGS) >= _MAX_CATALOGS:
            oldest = next(iter(_CATALOGS))
            _CATALOGS.pop(oldest, None)
        _CATALOGS[key] = catalog
    return catalog
