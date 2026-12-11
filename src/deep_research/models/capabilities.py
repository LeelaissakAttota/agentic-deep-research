"""Normalized per-model capability discovery (F1–F3, Phase 2)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ModelCapabilities(BaseModel):
    provider: str
    model_id: str
    text_generation: bool = True
    streaming: bool = False
    structured_output: bool = False
    tool_calling: bool = False
    image_input: bool = False
    embeddings: bool = False
    audio_input: bool = False
    audio_output: bool = False
    document_input: bool = False
    context_window: int | None = None
    max_output_tokens: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


# Static capability registry. Keys: (provider, model_id). Unknown models fall
# back to text-generation only. Provider metadata endpoints may override at
# runtime when safe (never via a billable generation request).
CAPABILITY_REGISTRY: dict[tuple[str, str], ModelCapabilities] = {
    ("openai", "gpt-4o"): ModelCapabilities(
        provider="openai",
        model_id="gpt-4o",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        audio_input=True,
        context_window=128000,
        max_output_tokens=16384,
    ),
    ("openai", "gpt-4o-mini"): ModelCapabilities(
        provider="openai",
        model_id="gpt-4o-mini",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        context_window=128000,
        max_output_tokens=16384,
    ),
    ("openai", "gpt-4.1"): ModelCapabilities(
        provider="openai",
        model_id="gpt-4.1",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        context_window=1047576,
        max_output_tokens=32768,
    ),
    ("openai", "text-embedding-3-small"): ModelCapabilities(
        provider="openai",
        model_id="text-embedding-3-small",
        text_generation=False,
        embeddings=True,
        context_window=8191,
    ),
    ("openai", "text-embedding-3-large"): ModelCapabilities(
        provider="openai",
        model_id="text-embedding-3-large",
        text_generation=False,
        embeddings=True,
        context_window=8191,
    ),
    ("anthropic", "claude-3-5-sonnet-20241022"): ModelCapabilities(
        provider="anthropic",
        model_id="claude-3-5-sonnet-20241022",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        context_window=200000,
        max_output_tokens=8192,
    ),
    ("anthropic", "claude-3-5-haiku-20241022"): ModelCapabilities(
        provider="anthropic",
        model_id="claude-3-5-haiku-20241022",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        context_window=200000,
        max_output_tokens=8192,
    ),
    ("anthropic", "claude-3-opus-20240229"): ModelCapabilities(
        provider="anthropic",
        model_id="claude-3-opus-20240229",
        text_generation=True,
        streaming=True,
        tool_calling=True,
        image_input=True,
        context_window=200000,
        max_output_tokens=4096,
    ),
    ("gemini", "gemini-1.5-pro"): ModelCapabilities(
        provider="gemini",
        model_id="gemini-1.5-pro",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        document_input=True,
        embeddings=True,
        context_window=2000000,
        max_output_tokens=8192,
    ),
    ("gemini", "gemini-1.5-flash"): ModelCapabilities(
        provider="gemini",
        model_id="gemini-1.5-flash",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        document_input=True,
        embeddings=True,
        context_window=1000000,
        max_output_tokens=8192,
    ),
    ("gemini", "gemini-2.0-flash"): ModelCapabilities(
        provider="gemini",
        model_id="gemini-2.0-flash",
        text_generation=True,
        streaming=True,
        structured_output=True,
        tool_calling=True,
        image_input=True,
        audio_input=True,
        embeddings=True,
        context_window=1000000,
        max_output_tokens=8192,
    ),
    ("gemini", "text-embedding-004"): ModelCapabilities(
        provider="gemini",
        model_id="text-embedding-004",
        text_generation=False,
        embeddings=True,
        context_window=2048,
    ),
}


def get_capabilities(provider: str, model_id: str) -> ModelCapabilities:
    key = (provider.lower(), model_id)
    if key in CAPABILITY_REGISTRY:
        return CAPABILITY_REGISTRY[key]
    # Unknown model: text-generation only, no assumed capabilities.
    return ModelCapabilities(provider=provider, model_id=model_id, text_generation=True)


def is_capable(provider: str, model_id: str, capability: str) -> bool:
    caps = get_capabilities(provider, model_id)
    return bool(getattr(caps, capability, False))
