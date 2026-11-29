"""Per-run overrides: time <= 600s, plan tasks <= 2. Global defaults stay put."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from deep_research.control.run_overrides import apply_run_overrides, parse_run_overrides
from deep_research.control.runtime import AuditLog, ControlRun
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings


def _base(**overrides: object) -> Settings:
    return Settings(
        research_mode="offline",
        max_research_time_seconds=300,
        agent_max_plan_tasks=4,
        max_tokens_total=50_000,
        max_research_iterations=3,
        **overrides,
    )


def test_omitted_overrides_leave_global_defaults() -> None:
    base = _base()
    out = apply_run_overrides(base, {"objective": "q", "mode": "live"})
    assert out.max_research_time_seconds == 300
    assert out.agent_max_plan_tasks == 4
    assert out is not base
    assert base.max_research_time_seconds == 300
    assert base.agent_max_plan_tasks == 4


def test_valid_overrides_apply_both_fields() -> None:
    out = apply_run_overrides(_base(), {"max_research_time_seconds": 600, "agent_max_plan_tasks": 2})
    assert out.max_research_time_seconds == 600
    assert out.agent_max_plan_tasks == 2


def test_isolated_time_override_does_not_change_tasks() -> None:
    out = apply_run_overrides(_base(), {"max_research_time_seconds": 600})
    assert out.max_research_time_seconds == 600
    assert out.agent_max_plan_tasks == 4


def test_isolated_task_override_does_not_change_time() -> None:
    out = apply_run_overrides(_base(), {"agent_max_plan_tasks": 2})
    assert out.agent_max_plan_tasks == 2
    assert out.max_research_time_seconds == 300


def test_overrides_do_not_touch_unrelated_settings() -> None:
    out = apply_run_overrides(
        _base(),
        {"max_research_time_seconds": 600, "agent_max_plan_tasks": 1, "max_tokens_total": 1},
    )
    assert out.max_tokens_total == 50_000
    assert out.max_research_iterations == 3


@pytest.mark.parametrize(
    "params",
    [
        {"max_research_time_seconds": 601},
        {"max_research_time_seconds": 0},
        {"max_research_time_seconds": -1},
        {"max_research_time_seconds": "lots"},
        {"agent_max_plan_tasks": 3},
        {"agent_max_plan_tasks": 0},
        {"agent_max_plan_tasks": True},
    ],
)
def test_invalid_overrides_rejected(params: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_run_overrides(params)
    with pytest.raises(ValidationError):
        apply_run_overrides(_base(), params)


def test_live_source_tools_override_is_per_run_only() -> None:
    base = _base()
    out = apply_run_overrides(base, {"live_source_tools": ["academic_search", "youtube_transcript"]})
    assert out.enabled_source_tools() == ["academic_search", "youtube_transcript"]
    assert len(base.enabled_source_tools()) > 2  # global default untouched


def test_empty_live_source_tools_disables_sources_for_one_run() -> None:
    out = apply_run_overrides(_base(), {"live_source_tools": "none"})
    assert out.enabled_source_tools() == []


def test_unknown_source_tool_is_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_run_overrides({"live_source_tools": "not_a_real_tool"})


def test_settings_for_run_applies_without_mutating_base(tmp_path) -> None:
    control = DeepResearchControl(
        _base(),
        config_dir=tmp_path,
        with_queue=False,
    )
    run = ControlRun(
        "demo",
        {"objective": "q", "max_research_time_seconds": 600, "agent_max_plan_tasks": 2},
        settings={"approval_mode": False, "auto_approve_low_risk": False},
        audit=AuditLog(tmp_path / "a.jsonl"),
    )
    settings, assignment = control.settings_for_run(run)
    assert assignment is None
    assert settings.max_research_time_seconds == 600
    assert settings.agent_max_plan_tasks == 2
    assert control.base_settings.max_research_time_seconds == 300
    assert control.base_settings.agent_max_plan_tasks == 4
