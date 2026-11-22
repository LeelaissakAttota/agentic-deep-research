"""P8-01: bounded, deterministic sub-task contracts for offline planning."""

from __future__ import annotations

import asyncio

import pytest

from deep_research.core.agents.planning_agent import (
    SUBTASK_CONTRACT_KEY,
    DeterministicPlanningAgent,
    build_subtask_contract,
)
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchAttachment, ResearchRequest

Q = (
    "In two sentences, what is a community solar microgrid? "
    "Cite two reliable sources and their publication dates."
)


def _plan(agent: DeterministicPlanningAgent, request: ResearchRequest, gaps: list[str] | None = None):
    state = ResearchState(request_id=request.id, last_evaluation_gaps=gaps or [])
    return asyncio.run(agent.create_plan(request, state))


def _contracts(plan) -> list[dict[str, object]]:
    return [task.metadata[SUBTASK_CONTRACT_KEY] for task in plan.tasks]


def test_cap_respected_and_every_task_has_a_contract() -> None:
    req = ResearchRequest(objective=Q)
    plan = _plan(DeterministicPlanningAgent(["reddit_search"], max_tasks=2), req)

    assert 0 < len(plan.tasks) <= 2
    assert len(plan.metadata["subtask_contracts"]) == len(plan.tasks)
    assert len(_contracts(plan)) == len(plan.tasks)

    gap_plan = _plan(DeterministicPlanningAgent(max_tasks=2), req, gaps=["g1", "g2", "g3"])
    assert len(gap_plan.tasks) == 2
    assert all(SUBTASK_CONTRACT_KEY in task.metadata for task in gap_plan.tasks)


def test_cap_keeps_attachments_and_contracts_them_too() -> None:
    req = ResearchRequest(
        objective=Q,
        attachments=[
            ResearchAttachment(kind="pdf", data="data:application/pdf;base64,JVBERi0xLjQK", name=f"f{i}.pdf")
            for i in range(2)
        ],
    )
    plan = _plan(DeterministicPlanningAgent(["reddit_search"], max_tasks=1), req)

    assert len(plan.tasks) == 3
    assert all(SUBTASK_CONTRACT_KEY in task.metadata for task in plan.tasks)


def test_contract_has_stable_id_scope_and_tool_budget() -> None:
    req = ResearchRequest(objective=Q)
    agent = DeterministicPlanningAgent(["reddit_search"], max_tasks=3, tool_budget=2)
    plan = _plan(agent, req)

    ids: list[str] = []
    for task in plan.tasks:
        contract = task.metadata[SUBTASK_CONTRACT_KEY]
        assert isinstance(contract["task_id"], str) and contract["task_id"].startswith("subtask-")
        assert isinstance(contract["scope"], str) and contract["scope"].strip()
        assert contract["tool_budget"] == 2
        assert contract["assigned_tool"] == task.assigned_tool
        ids.append(contract["task_id"])
    assert len(ids) == len(set(ids))
    assert plan.metadata["subtask_contracts"] == _contracts(plan)

    # A different plan/request identity does not change a contract's id.
    other = _plan(agent, ResearchRequest(objective=Q))
    assert [t.metadata[SUBTASK_CONTRACT_KEY]["task_id"] for t in other.tasks] == ids
    assert build_subtask_contract(plan.tasks[0]).task_id == build_subtask_contract(plan.tasks[0]).task_id

    with pytest.raises(ValueError, match="tool_budget"):
        DeterministicPlanningAgent(tool_budget=0)


def test_offline_planning_is_deterministic() -> None:
    req = ResearchRequest(objective=Q)
    agent = DeterministicPlanningAgent(["reddit_search"], saved_topics=["solar policy"], max_tasks=3, tool_budget=2)

    a = _plan(agent, req)
    b = _plan(agent, req)

    def shape(plan) -> list[tuple[str, str, str | None, dict[str, object] | None, dict[str, object]]]:
        return [
            (
                task.description,
                task.objective,
                task.assigned_tool,
                task.tool_input,
                task.metadata,
            )
            for task in plan.tasks
        ]

    assert shape(a) == shape(b)
    assert a.metadata == b.metadata
