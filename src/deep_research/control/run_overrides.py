"""Validated per-run research overrides. Global Settings / .env stay unchanged."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from deep_research.core.config import Settings

OVERRIDE_KEYS = ("max_research_time_seconds", "agent_max_plan_tasks", "live_source_tools")


class PerRunOverrides(BaseModel):
    """Optional caps for one run. Omitted fields keep the process defaults."""

    model_config = ConfigDict(extra="forbid")

    max_research_time_seconds: float | None = Field(default=None, gt=0, le=600)
    agent_max_plan_tasks: int | None = Field(default=None, ge=1, le=2)
    #: Comma-separated public-source tool ids for this run only ("none"/empty disables them all).
    live_source_tools: str | None = Field(default=None, max_length=200)

    @field_validator("live_source_tools", mode="before")
    @classmethod
    def _validate_source_tools(cls, value: object) -> object:
        if value is None:
            return value
        if isinstance(value, (list, tuple, set)):
            value = ",".join(str(item) for item in value)
        if not isinstance(value, str):
            raise ValueError("live_source_tools must be a string or a list of ids")
        from deep_research.tools.registry import SOURCE_TOOL_IDS

        wanted = [part.strip() for part in value.split(",") if part.strip()]
        invalid = [tool for tool in wanted if tool not in SOURCE_TOOL_IDS and tool not in ("all", "none", "off")]
        if invalid:
            raise ValueError("unknown source tool id")
        return value

    @field_validator("agent_max_plan_tasks", mode="before")
    @classmethod
    def _reject_bool_tasks(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("agent_max_plan_tasks must be an integer")
        return value


def parse_run_overrides(params: Mapping[str, Any]) -> PerRunOverrides:
    """Validate only the known override keys. Other params are ignored, never copied."""
    payload = {key: params[key] for key in OVERRIDE_KEYS if key in params}
    return PerRunOverrides.model_validate(payload)


def apply_run_overrides(settings: Settings, params: Mapping[str, Any]) -> Settings:
    """Return a copy of ``settings`` with validated per-run caps. Never mutates ``settings``."""
    overrides = parse_run_overrides(params)
    update: dict[str, Any] = {}
    if overrides.max_research_time_seconds is not None:
        update["max_research_time_seconds"] = overrides.max_research_time_seconds
    if overrides.agent_max_plan_tasks is not None:
        update["agent_max_plan_tasks"] = overrides.agent_max_plan_tasks
    if overrides.live_source_tools is not None:
        from deep_research.tools.registry import parse_source_tools

        # Normalize through the registry's own parser; invalid ids are already
        # rejected above, and an empty selection becomes "" (= no source tools).
        update["live_source_tools"] = ",".join(parse_source_tools(overrides.live_source_tools))
    return settings.model_copy(update=update)


__all__ = [
    "OVERRIDE_KEYS",
    "PerRunOverrides",
    "apply_run_overrides",
    "parse_run_overrides",
]
