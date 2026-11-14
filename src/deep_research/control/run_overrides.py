"""Validated per-run research overrides. Global Settings / .env stay unchanged."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from deep_research.core.config import Settings

OVERRIDE_KEYS = ("max_research_time_seconds", "agent_max_plan_tasks")


class PerRunOverrides(BaseModel):
    """Optional caps for one run. Omitted fields keep the process defaults."""

    model_config = ConfigDict(extra="forbid")

    max_research_time_seconds: float | None = Field(default=None, gt=0, le=600)
    agent_max_plan_tasks: int | None = Field(default=None, ge=1, le=2)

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
    return settings.model_copy(update=update)


__all__ = [
    "OVERRIDE_KEYS",
    "PerRunOverrides",
    "apply_run_overrides",
    "parse_run_overrides",
]
