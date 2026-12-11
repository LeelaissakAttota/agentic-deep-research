"""P8-06: named supervisor limits, permissions and cancellation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.core.orchestration.supervisor import (
    CancellationToken,
    SafetySupervisor,
    ToolPermissionDenied,
)
from deep_research.domain.research.agent_message import AgentRole
from deep_research.domain.research.research_task import ResearchTask
from deep_research.errors.base import DeepResearchError
from deep_research.runtime.contracts import (
    BudgetUsage,
    FailureKind,
    RuntimeControlError,
    RuntimeLimits,
)


def test_cancellation_is_cooperative_and_idempotent() -> None:
    token = CancellationToken()
    token.check()
    token.cancel()
    token.cancel()
    assert token.cancelled is True
    with pytest.raises(RuntimeControlError) as exc:
        token.check()
    assert exc.value.failure_kind is FailureKind.EMERGENCY_STOP


def test_permission_matrix_denies_ungranted_roles() -> None:
    supervisor = SafetySupervisor()
    supervisor.check_tool_permission(AgentRole.RESEARCHER, "web_search")
    with pytest.raises(ToolPermissionDenied):
        supervisor.check_tool_permission(AgentRole.PLANNER, "web_search")
    custom = SafetySupervisor(permissions={AgentRole.ANALYST: frozenset({"rag_search"})})
    custom.check_tool_permission(AgentRole.ANALYST, "rag_search")
    with pytest.raises(ToolPermissionDenied):
        custom.check_tool_permission(AgentRole.RESEARCHER, "web_search")


def test_limit_assertions_fail_closed() -> None:
    supervisor = SafetySupervisor()
    limits = RuntimeLimits(max_tool_calls_total=3, max_research_iterations=2)
    supervisor.assert_limits(BudgetUsage(tool_calls=3), limits, iteration=1)
    with pytest.raises(RuntimeControlError) as exc:
        supervisor.assert_limits(BudgetUsage(tool_calls=4), limits, iteration=0)
    assert exc.value.failure_kind is FailureKind.BUDGET
    with pytest.raises(RuntimeControlError):
        supervisor.assert_limits(BudgetUsage(), limits, iteration=2)
    with pytest.raises(RuntimeControlError) as stopped:
        supervisor.assert_limits(BudgetUsage(), RuntimeLimits(emergency_stop=True))
    assert stopped.value.failure_kind is FailureKind.EMERGENCY_STOP


def test_supervisor_snapshot_is_sanitized() -> None:
    snapshot = SafetySupervisor().snapshot()
    assert snapshot["cancellation_requested"] is False
    assert "researcher" in snapshot["permissioned_roles"]
    assert "planner" in snapshot["roles_without_tool_access"]
    assert not any("token" in key or "password" in key for key in snapshot)


@pytest.mark.asyncio
async def test_orchestrator_denies_unpermitted_tool_without_invoking_agent() -> None:
    class Agent:
        calls = 0

        async def execute_task(self, task: ResearchTask, context: object = None) -> object:
            Agent.calls += 1
            raise AssertionError("must not be called")

    orch = MasterResearchOrchestrator(
        MagicMock(),
        Agent(),
        MagicMock(),
        MagicMock(),
        MagicMock(),  # type: ignore[arg-type]
        supervisor=SafetySupervisor(permissions={AgentRole.RESEARCHER: frozenset()}),
    )
    task = ResearchTask(id=UUID(int=1), plan_id=UUID(int=9), description="t", objective="o", assigned_tool="web_search")
    assert orch._tool_permitted(task) is False
    assert task.status == "failed" and isinstance(task.error, str)
    assert Agent.calls == 0


def test_permission_error_is_a_project_error() -> None:
    error = ToolPermissionDenied(AgentRole.PLANNER, "web_search")
    assert isinstance(error, DeepResearchError)
    assert "planner" in str(error)


def test_control_run_cancel_wires_the_supervisor_token(tmp_path: Path) -> None:
    from deep_research.control.runtime import AuditLog, ControlRun, RunStatus

    run = ControlRun(
        "r",
        {},
        settings={"approval_mode": False, "auto_approve_low_risk": False},
        audit=AuditLog(tmp_path / "a.jsonl"),
    )
    run.check_cancellation()
    run.cancel()
    run.cancel()  # idempotent while non-terminal
    assert run.cancelled is True
    assert run.token.cancelled is True
    assert run.status is RunStatus.CANCELING
    with pytest.raises(RuntimeControlError) as exc:
        run.check_cancellation()
    assert exc.value.failure_kind is FailureKind.EMERGENCY_STOP
    run.finish()
    assert run.status is RunStatus.CANCELED
    with pytest.raises(ValueError):  # terminal run cannot be cancelled again
        run.cancel()
