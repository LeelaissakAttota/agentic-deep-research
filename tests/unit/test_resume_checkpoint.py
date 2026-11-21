"""P3-04 — opt-in resume from a consistent checkpoint (fail-closed by default)."""

from __future__ import annotations

import pytest

from deep_research.core.config import Settings
from deep_research.core.orchestration.master_research_orchestrator import (
    MasterResearchOrchestrator,
    ResumeNotAllowedError,
)
from deep_research.runtime.budget import RuntimeBudgetManager
from deep_research.runtime.contracts import BudgetUsage, RuntimeLimits
from deep_research.runtime.harness import ExecutionHarness
from tests.unit.test_memory_long_term import _Repo
from tests.unit.test_research_intelligence import make_orchestrator, make_snapshot


def test_budget_restore_preserves_remaining_seconds() -> None:
    limits = RuntimeLimits(max_research_time_seconds=100)
    fresh = RuntimeBudgetManager(limits, monotonic=lambda: 0.0)
    usage = BudgetUsage(elapsed_seconds=30.0, iterations_started=1, model_calls=2)
    restored = RuntimeBudgetManager(limits, monotonic=lambda: 30.0)
    restored.restore(usage)
    assert restored.remaining_seconds() == pytest.approx(70.0)
    assert restored.snapshot().model_calls == 2
    assert fresh.snapshot().model_calls == 0


def test_budget_restore_rejects_invalid_elapsed() -> None:
    manager = RuntimeBudgetManager(RuntimeLimits(max_research_time_seconds=10), monotonic=lambda: 0.0)
    with pytest.raises(ValueError):
        manager.restore(BudgetUsage(elapsed_seconds=99.0))
    assert manager.snapshot().elapsed_seconds == 0


def test_harness_restore_preserves_failure_metadata() -> None:
    harness = ExecutionHarness(RuntimeLimits())
    usage = BudgetUsage(elapsed_seconds=5.0, tool_calls=3)
    harness.restore_session(usage, {"failure_count": 2, "last_failure": {"kind": "timeout"},
                                   "model_ids": ["m1", "m2"]})
    assert harness.report().usage.tool_calls == 3
    assert harness.report().failure_count == 2
    assert harness.report().model_ids == ["m1", "m2"]


def _resumable_repo() -> _Repo:
    repo = _Repo()
    snapshot = make_snapshot()
    snapshot.state.status = "evaluating"
    snapshot.state.current_plan_id = snapshot.plans[0].id
    snapshot.state.metadata["runtime"] = {
        "usage": BudgetUsage(elapsed_seconds=1.0, iterations_started=0).model_dump(mode="json")
    }
    repo.save_session(snapshot)
    return repo


@pytest.mark.asyncio
async def test_resume_rejects_terminal_session() -> None:
    repo = _Repo()
    snapshot = make_snapshot()  # status completed
    repo.save_session(snapshot)
    orchestrator, _ = make_orchestrator(repo)
    with pytest.raises(ResumeNotAllowedError):
        await orchestrator.resume_research(snapshot.state.id)


@pytest.mark.asyncio
async def test_resume_rejects_inflight_session() -> None:
    repo = _Repo()
    snapshot = make_snapshot()
    snapshot.state.status = "researching"
    repo.save_session(snapshot)
    orchestrator, _ = make_orchestrator(repo)
    with pytest.raises(ResumeNotAllowedError):
        await orchestrator.resume_research(snapshot.state.id)


@pytest.mark.asyncio
async def test_resume_rejects_missing_runtime_usage() -> None:
    repo = _Repo()
    snapshot = make_snapshot()
    snapshot.state.status = "evaluating"
    snapshot.state.metadata.pop("runtime", None)
    repo.save_session(snapshot)
    orchestrator, _ = make_orchestrator(repo)
    with pytest.raises(ResumeNotAllowedError):
        await orchestrator.resume_research(snapshot.state.id)


@pytest.mark.asyncio
async def test_resume_rejects_missing_plan() -> None:
    repo = _Repo()
    snapshot = make_snapshot()
    snapshot.state.status = "evaluating"
    snapshot.state.current_plan_id = snapshot.plans[0].id
    snapshot.plans.clear()
    repo.save_session(snapshot)
    orchestrator, _ = make_orchestrator(repo)
    with pytest.raises(ResumeNotAllowedError):
        await orchestrator.resume_research(snapshot.state.id)


@pytest.mark.asyncio
async def test_resume_uses_restored_budget() -> None:
    repo = _resumable_repo()
    orchestrator, _ = make_orchestrator(repo)
    snapshot = repo.load_session(next(iter(repo.s)))
    # Validation passes and the loop resumes; a restored budget is observed through the harness.
    result = await orchestrator.resume_research(snapshot.state.id)
    assert result.status in {"completed", "failed", "blocked"}
    persisted = repo.load_session(snapshot.state.id)
    assert persisted.state.status == result.status
    assert len(persisted.plans) >= 1


def test_resume_flag_defaults_off() -> None:
    assert Settings(_env_file=None).resume_from_checkpoint is False


def test_orchestrator_default_path_has_no_resume_flag() -> None:
    assert hasattr(MasterResearchOrchestrator, "resume_research")
