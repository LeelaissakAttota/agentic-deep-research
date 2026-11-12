"""Planner must honor agent_max_plan_tasks on generate and fallback."""

from __future__ import annotations

import asyncio

from deep_research.core.agents.llm_agents import LlmPlanningAgent
from deep_research.core.agents.planning_agent import DeterministicPlanningAgent
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchRequest

Q = (
    "In two sentences, what is a community solar microgrid? "
    "Cite two reliable sources and their publication dates."
)


def test_uncapped_community_question_exceeds_two_tasks() -> None:
    """Document the live-run shape: background + aspects + reddit = 4 without a cap."""
    req = ResearchRequest(objective=Q)
    plan = asyncio.run(
        DeterministicPlanningAgent(["reddit_search"]).create_plan(req, ResearchState(request_id=req.id))
    )
    assert len(plan.tasks) >= 4


def test_max_tasks_two_caps_deterministic_plan() -> None:
    req = ResearchRequest(objective=Q)
    plan = asyncio.run(
        DeterministicPlanningAgent(["reddit_search"], max_tasks=2).create_plan(
            req, ResearchState(request_id=req.id)
        )
    )
    assert len(plan.tasks) == 2


def test_max_tasks_caps_gap_replans() -> None:
    req = ResearchRequest(objective=Q)
    state = ResearchState(
        request_id=req.id,
        last_evaluation_gaps=["gap-a", "gap-b", "gap-c"],
    )
    plan = asyncio.run(DeterministicPlanningAgent(max_tasks=2).create_plan(req, state))
    assert len(plan.tasks) == 2


def test_llm_fallback_plan_is_also_capped() -> None:
    req = ResearchRequest(objective=Q)
    agent = LlmPlanningAgent(None, max_tasks=2, source_tools=["reddit_search"])  # type: ignore[arg-type]
    plan = asyncio.run(agent.create_plan(req, ResearchState(request_id=req.id)))
    assert len(plan.tasks) == 2
