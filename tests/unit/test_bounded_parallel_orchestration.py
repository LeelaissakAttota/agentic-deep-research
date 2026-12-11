"""P8-03: bounded task concurrency and deterministic evidence aggregation."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.core.orchestration.parallel import (
    BoundedTaskExecutor,
    InvalidTaskConcurrency,
    aggregate_task_evidence,
)
from deep_research.domain.research.research_task import ResearchTask
from deep_research.tools.tool import ToolResult


def _tasks() -> list[ResearchTask]:
    return [ResearchTask(id=UUID(int=i + 1), plan_id=UUID(int=99), description=f"t{i}", objective=f"o{i}") for i in range(4)]


@pytest.mark.asyncio
async def test_executor_respects_explicit_cap_and_preserves_order() -> None:
    active = 0
    peak = 0

    async def work(index: int) -> int:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return index

    results = await BoundedTaskExecutor(2).run([(lambda i=i: work(i)) for i in range(6)])
    assert results == list(range(6))
    assert peak == 2


@pytest.mark.asyncio
async def test_executor_retains_exception_results_in_input_order() -> None:
    async def ok() -> str:
        return "ok"

    async def bad() -> str:
        raise ValueError("boom")

    results = await BoundedTaskExecutor(2).run([ok, bad, ok], return_exceptions=True)
    assert results[0] == "ok"
    assert isinstance(results[1], ValueError)
    assert results[2] == "ok"


def test_executor_rejects_invalid_limits() -> None:
    with pytest.raises(InvalidTaskConcurrency):
        BoundedTaskExecutor(0)


def test_evidence_aggregation_is_deduplicated_and_attributed() -> None:
    tasks = _tasks()
    e1, e2, e3 = UUID(int=201), UUID(int=202), UUID(int=203)
    tasks[0].status = "completed"
    tasks[0].evidence_gathered = [e1, e2]
    tasks[0].sources_consulted = [UUID(int=301)]
    tasks[1].status = "completed"
    tasks[1].evidence_gathered = [e2, e3]  # overlap must be de-duplicated
    tasks[1].sources_consulted = [UUID(int=301)]
    tasks[2].status = "failed"
    tasks[2].error = "provider unavailable"
    result = aggregate_task_evidence(tasks)
    assert result.evidence_ids == (e1, e2, e3)
    assert result.source_ids == (UUID(int=301),)
    assert result.failed_task_ids == (tasks[2].id,)
    assert result.error == "provider unavailable"
    assert result.per_task[0][1] == (e1, e2)
    assert aggregate_task_evidence(tasks) == result  # deterministic


@pytest.mark.asyncio
async def test_orchestrator_task_cap_is_applied() -> None:
    active = 0
    peak = 0

    class Agent:
        async def execute_task(self, task: ResearchTask, context: Any = None) -> ToolResult:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.02)
            active -= 1
            return ToolResult(success=True, output={"summary": task.objective}, tool_name="web_search")

    orch = MasterResearchOrchestrator(
        MagicMock(),
        Agent(),
        MagicMock(),
        MagicMock(),
        MagicMock(),  # type: ignore[arg-type]
        max_parallel_tasks=2,
    )
    await orch._execute_research_tasks(_tasks())
    assert peak == 2
