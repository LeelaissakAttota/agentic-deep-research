"""One parallel task exhausting its retries must not throw away sibling evidence (run B).

Offline: the slow task blocks past the harness timeout and is cancelled. No network.
"""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

from deep_research.demo import DEMO_BANNER
from deep_research.core.agents.analysis_agent import DeterministicAnalysisAgent
from deep_research.core.agents.evaluation_agent import DeterministicEvaluationAgent
from deep_research.core.agents.planning_agent import DeterministicPlanningAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research.research_task import ResearchTask
from deep_research.domain.research_request import ResearchRequest
from deep_research.runtime.contracts import FailureKind, RuntimeControlError, RuntimeLimits
from deep_research.runtime.harness import ExecutionHarness
from deep_research.tools.tool import ToolResult

OBJECTIVE = "benefits and risks of community solar microgrids"


class CountingAgent:
    def __init__(self, *, slow_prefix: str = "research risks", mode: str = "timeout") -> None:
        self.calls: dict[str, int] = {}
        self.slow_prefix = slow_prefix
        self.mode = mode
        self.evidence_ids: dict[str, UUID] = {}

    async def execute_task(self, task: ResearchTask, context: object = None) -> ToolResult:
        self.calls[task.description] = self.calls.get(task.description, 0) + 1
        if task.description.lower().startswith(self.slow_prefix):
            if self.mode == "emergency_stop":
                raise RuntimeControlError(
                    "research stopped by operator",
                    failure_kind=FailureKind.EMERGENCY_STOP,
                    operation="research_task",
                )
            if self.mode == "budget":
                raise RuntimeControlError(
                    "Tool-call session budget exhausted",
                    failure_kind=FailureKind.BUDGET,
                    operation="research_task",
                )
            await asyncio.sleep(30)  # longer than the per-attempt timeout; the harness cancels it
        evidence_id = self.evidence_ids.setdefault(task.description, uuid4())
        return ToolResult(
            success=True,
            tool_name="web_search",
            output={"summary": "ok", "evidence_ids": [evidence_id], "source_ids": [uuid4()]},
        )


class FixedPlanner:
    def __init__(self, descriptions: list[str]) -> None:
        self.descriptions = descriptions
        self.calls = 0

    async def create_plan(
        self,
        request: ResearchRequest,
        state: ResearchState,
        context: object = None,
    ) -> ResearchPlan:
        self.calls += 1
        plan = ResearchPlan(request_id=request.id, objective=request.objective, tasks=[])
        for description in self.descriptions:
            plan.tasks.append(
                ResearchTask(
                    plan_id=plan.id,
                    description=description,
                    objective=description,
                    assigned_tool="web_search",
                    tool_input={"query": description},
                )
            )
        return plan


def _limits() -> RuntimeLimits:
    return RuntimeLimits(
        max_tool_call_time_seconds=0.05,
        max_tool_retry_attempts=2,
        max_research_time_seconds=30.0,
        max_tool_calls_per_iteration=20,
        max_tool_calls_total=40,
        retry_backoff_seconds=0.0,
        retry_backoff_max_seconds=0.0,
    )


def _orchestrator(
    agent: CountingAgent,
    *,
    planner: object | None = None,
    max_iterations: int = 3,
) -> MasterResearchOrchestrator:
    return MasterResearchOrchestrator(
        planner or DeterministicPlanningAgent(),  # type: ignore[arg-type]
        agent,  # type: ignore[arg-type]
        DeterministicAnalysisAgent(),
        DeterministicEvaluationAgent(max_iterations=max_iterations),
        DeterministicReportAgent(),
        max_iterations=max_iterations,
        execution_harness=ExecutionHarness(_limits()),
    )


def _run(orchestrator: MasterResearchOrchestrator, objective: str = OBJECTIVE) -> ResearchState:
    return asyncio.run(orchestrator.start_research(ResearchRequest(objective=objective)))


def test_run_b_timeout_keeps_sibling_evidence_and_writes_a_partial_report() -> None:
    agent = CountingAgent()
    orchestrator = _orchestrator(agent)
    state = _run(orchestrator)

    assert state.status == "completed", state.error
    report = state.metadata["report"]
    assert isinstance(report, dict)
    assert report["partial"] is True
    assert state.metadata["partial_report"]
    # The orchestrator prefixes "Partial report:" after the report agent ran;
    # the API normalizer moves the synthetic banner to the top afterwards.
    assert f"**{DEMO_BANNER}**" in str(report["content"])
    assert str(report["content"]).startswith("Partial report:")
    assert len(state.gathered_evidence) >= 2

    risks = [task for plan in orchestrator._plans for task in plan.tasks if task.description.lower().startswith("research risks")]
    assert len(risks) == 1
    assert risks[0].status == "failed"
    assert risks[0].error
    assert risks[0].id in state.failed_task_ids
    assert agent.calls[risks[0].description] == 3
    fast = {name: count for name, count in agent.calls.items() if not name.lower().startswith("research risks")}
    assert fast and all(count == 1 for count in fast.values())
    completed = [task for plan in orchestrator._plans for task in plan.tasks if task.status == "completed"]
    assert len(completed) >= 2


def test_emergency_stop_still_stops_without_a_report_and_keeps_siblings() -> None:
    agent = CountingAgent(slow_prefix="stop this", mode="emergency_stop")
    planner = FixedPlanner(["gather evidence", "stop this task"])
    state = _run(_orchestrator(agent, planner=planner, max_iterations=1), objective="microgrids")

    assert state.status == "failed"
    assert "report" not in state.metadata
    assert state.metadata["runtime_failure"]["failure_kind"] == "emergency_stop"
    assert state.gathered_evidence == [agent.evidence_ids["gather evidence"]]
    assert agent.calls["gather evidence"] == 1
    assert agent.calls["stop this task"] == 1


def test_budget_error_stops_research_and_partial_report_keeps_siblings() -> None:
    agent = CountingAgent(slow_prefix="budget this", mode="budget")
    planner = FixedPlanner(["gather evidence", "budget this task"])
    orchestrator = _orchestrator(agent, planner=planner, max_iterations=3)
    state = _run(orchestrator, objective="microgrids")

    assert state.status == "completed", state.error
    assert planner.calls == 1  # the budget error did not start another research round
    report = state.metadata["report"]
    assert isinstance(report, dict) and report["partial"] is True
    assert "budget" in str(state.metadata["partial_report"])
    assert state.metadata["runtime_failure"]["failure_kind"] == "budget"
    assert state.gathered_evidence == [agent.evidence_ids["gather evidence"]]


def test_zero_evidence_task_failures_still_fail_the_run() -> None:
    agent = CountingAgent(slow_prefix="", mode="timeout")  # every description starts with ""
    planner = FixedPlanner(["first task", "second task"])
    orchestrator = _orchestrator(agent, planner=planner, max_iterations=1)
    state = _run(orchestrator, objective="microgrids")

    assert state.status == "failed"
    assert "report" not in state.metadata
    assert state.gathered_evidence == []
    assert {task.status for task in orchestrator._plans[0].tasks} == {"failed"}
    assert agent.calls == {"first task": 3, "second task": 3}
