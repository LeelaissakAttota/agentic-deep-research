"""P8-05: gap-triggered extra iterations, bounded and observable. Offline only."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest

from deep_research.core.agents.analysis_agent import AnalysisAgent
from deep_research.core.agents.evaluation_agent import EvaluationAgent, EvaluationResult
from deep_research.core.agents.planning_agent import PlanningAgent
from deep_research.core.agents.report_agent import ReportAgent
from deep_research.core.agents.research_agent import ResearchAgent
from deep_research.core.orchestration.master_research_orchestrator import (
    MasterResearchOrchestrator,
    _adaptive_budget_blocker,
)
from deep_research.core.orchestration.step_gate import GateOutcome
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_task import ResearchTask
from deep_research.domain.research_request import ResearchRequest
from deep_research.runtime.contracts import BudgetUsage, RuntimeLimits
from deep_research.runtime.harness import ExecutionHarness
from deep_research.tools.tool import ToolResult


class FakePlanner(PlanningAgent):
    def __init__(self) -> None:
        self.calls = 0

    async def create_plan(self, request: ResearchRequest, state: Any, context: Any = None) -> ResearchPlan:
        self.calls += 1
        plan = ResearchPlan(
            request_id=request.id,
            objective=request.objective,
            tasks=[
                ResearchTask(
                    plan_id=UUID(int=0),
                    description=f"task {self.calls}",
                    objective=f"task {self.calls}",
                    assigned_tool="web_search",
                    tool_input={"query": f"q{self.calls}"},
                )
            ],
        )
        plan.tasks[0].plan_id = plan.id
        return plan


class FakeResearcher(ResearchAgent):
    async def execute_task(self, task: ResearchTask, context: Any = None) -> ToolResult:
        return ToolResult(success=True, output={"summary": "offline result"}, tool_name="web_search")


class FakeAnalyzer(AnalysisAgent):
    async def analyze(self, state: Any, plan: ResearchPlan, context: Any = None) -> dict[str, Any]:
        return {"summary": "offline analysis", "claims": []}


class FakeEvaluator(EvaluationAgent):
    def __init__(self, results: list[EvaluationResult]) -> None:
        self.results = results
        self.calls = 0

    async def evaluate(self, state: Any, plan: ResearchPlan, analysis_result: dict[str, Any], context: Any = None) -> EvaluationResult:
        index = min(self.calls, len(self.results) - 1)
        self.calls += 1
        return self.results[index]


class FakeReporter(ReportAgent):
    def __init__(self) -> None:
        self.calls = 0

    async def generate_report(
        self, state: Any, analysis_result: dict[str, Any], context: Any = None, plan: Any = None, plans: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        return {"content": "offline report"}


class TraceGate:
    """Minimal step gate that records trace events without blocking."""

    parallel_safe = False

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def before(self, kind: str, name: str, inputs: dict[str, Any]) -> GateOutcome:
        return GateOutcome(approved=True)

    async def after(self, outcome: GateOutcome, *, ok: bool, output: Any = None, error: str | None = None) -> None:
        return None

    def trace(self, events: list[dict[str, Any]]) -> None:
        self.events.extend(events)


def _continue(gap: str) -> EvaluationResult:
    return EvaluationResult(decision="CONTINUE", confidence=0.5, reasoning="gap remains", gaps=[gap])


def _orchestrator(
    *,
    max_iterations: int = 1,
    adaptive: int = 0,
    results: list[EvaluationResult] | None = None,
    harness: ExecutionHarness | None = None,
    gate: TraceGate | None = None,
) -> tuple[MasterResearchOrchestrator, FakePlanner, FakeEvaluator, FakeReporter]:
    planner, evaluator, reporter = FakePlanner(), FakeEvaluator(results or []), FakeReporter()
    orchestrator = MasterResearchOrchestrator(
        planning_agent=planner,
        research_agent=FakeResearcher(),
        analysis_agent=FakeAnalyzer(),
        evaluation_agent=evaluator,
        report_agent=reporter,
        max_iterations=max_iterations,
        execution_harness=harness,
        step_gate=gate,
        adaptive_extra_iterations=adaptive,
    )
    return orchestrator, planner, evaluator, reporter


def test_gap_triggered_extra_iterations_are_observable_and_stop_when_gaps_close() -> None:
    gate = TraceGate()
    orchestrator, planner, evaluator, reporter = _orchestrator(
        adaptive=2,
        results=[_continue("gap-a"), _continue("gap-b"), EvaluationResult("COMPLETE", confidence=0.9)],
        gate=gate,
    )

    state = asyncio.run(orchestrator.start_research(ResearchRequest(objective="offline question")))

    assert state.status == "completed"
    assert evaluator.calls == 3
    assert planner.calls == 3
    assert reporter.calls == 1
    assert state.iteration_number == 2
    events = state.metadata["adaptive_iterations"]
    assert [event["event"] for event in events] == ["adaptive_iteration", "adaptive_iteration"]
    assert [event["iteration"] for event in events] == [1, 2]
    assert all("evaluation gaps remain" in event["reason"] for event in events)
    assert [event["gaps"] for event in events] == [["gap-a"], ["gap-b"]]
    assert [event for event in gate.events if event.get("event") == "adaptive_iteration"] == events


def test_extra_iterations_are_opt_in_and_legacy_termination_is_unchanged() -> None:
    orchestrator, _, evaluator, reporter = _orchestrator(max_iterations=2, results=[_continue("still open")])

    state = asyncio.run(orchestrator.start_research(ResearchRequest(objective="offline question")))

    assert state.status == "failed"
    assert state.error == "Research failed to complete within 2 iterations"
    assert evaluator.calls == 2
    assert reporter.calls == 0
    assert "adaptive_iterations" not in state.metadata


@pytest.mark.parametrize("decision", ["COMPLETE", "BLOCKED", "FAILED"])
def test_terminal_decisions_are_never_extended(decision: str) -> None:
    result = EvaluationResult(decision, confidence=0.8, gaps=["unused gap"] if decision != "COMPLETE" else [])
    orchestrator, _, evaluator, _ = _orchestrator(adaptive=3, results=[result])

    state = asyncio.run(orchestrator.start_research(ResearchRequest(objective="offline question")))

    assert evaluator.calls == 1
    assert "adaptive_iterations" not in state.metadata
    assert state.status == {"COMPLETE": "completed", "BLOCKED": "blocked", "FAILED": "failed"}[decision]


def test_continue_without_gaps_does_not_extend() -> None:
    orchestrator, _, evaluator, _ = _orchestrator(adaptive=3, results=[EvaluationResult("CONTINUE", confidence=0.5, gaps=[])])

    state = asyncio.run(orchestrator.start_research(ResearchRequest(objective="offline question")))

    assert state.status == "failed"
    assert evaluator.calls == 1
    assert "adaptive_iterations" not in state.metadata


def test_harness_iteration_budget_blocks_extra_iteration_with_reason() -> None:
    harness = ExecutionHarness(RuntimeLimits(max_research_iterations=1, max_research_time_seconds=300.0))
    orchestrator, _, evaluator, _ = _orchestrator(adaptive=3, results=[_continue("gap")], harness=harness)

    state = asyncio.run(orchestrator.start_research(ResearchRequest(objective="offline question")))

    assert state.status == "failed"
    assert evaluator.calls == 1
    assert state.metadata["adaptive_iterations"] == [{"event": "adaptive_stop", "reason": "iteration budget exhausted", "gap_count": 1}]


def test_budget_blocker_checks_iteration_cost_and_time_independently() -> None:
    limits = RuntimeLimits(
        max_research_iterations=3,
        max_tool_calls_total=10,
        max_model_calls_total=10,
        max_tokens_total=1000,
        max_research_time_seconds=300.0,
    )
    base = dict(limits=limits, remaining_seconds=300.0, last_iteration_seconds=5.0, report_reserve_seconds=60.0)

    assert _adaptive_budget_blocker(usage=BudgetUsage(iterations_started=3), **base) == "iteration budget exhausted"
    assert _adaptive_budget_blocker(usage=BudgetUsage(tool_calls=10), **base) == "cost budget exhausted"
    assert _adaptive_budget_blocker(usage=BudgetUsage(model_calls=10), **base) == "cost budget exhausted"
    assert _adaptive_budget_blocker(usage=BudgetUsage(tokens=1000), **base) == "cost budget exhausted"
    assert (
        _adaptive_budget_blocker(usage=BudgetUsage(iterations_started=1), **{**base, "remaining_seconds": 10.0})
        == "time budget insufficient for a report"
    )
    assert _adaptive_budget_blocker(usage=BudgetUsage(iterations_started=1), **base) is None

    with pytest.raises(ValueError, match="adaptive_extra_iterations"):
        _orchestrator(adaptive=-1)
