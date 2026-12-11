"""Analysis model-call budget falls back to extractive claims; evaluator M3 verdicts.

Offline: no network and no OpenRouter calls. The run-level cases go through the
orchestrator and harness, which is where an uncaught budget error used to be
wrapped as a permanent failure.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from pydantic import SecretStr

from deep_research.api.research_service import ResearchApplication
from deep_research.core.agents.evaluation_agent import DeterministicEvaluationAgent
from deep_research.core.agents.live_analysis_agent import LiveAnalysisAgent
from deep_research.core.agents.llm_agents import LlmEvaluationAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research.research_task import ResearchTask
from deep_research.domain.research_request import ResearchRequest
from deep_research.errors.base import ModelError
from deep_research.evidence.evidence import Evidence
from deep_research.evidence.source import Source
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.runtime.budget import RuntimeBudgetManager
from deep_research.runtime.contracts import FailureKind, OperationKind, RuntimeControlError, RuntimeLimits
from deep_research.runtime.harness import ExecutionHarness
from deep_research.tools.tool import ToolResult

EXCERPT = "Alpha particles are helium nuclei emitted in radioactive decay."


class CountingLLM(ModelGateway):
    def __init__(self, reply: str = '{"claims": [{"text": "FROM THE MODEL", "sources": [1]}]}') -> None:
        self.reply = reply
        self.calls = 0

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        return ModelResponse(text=self.reply, model_id="fake/model:free", usage={"total_tokens": 5})

    async def health_check(self) -> bool:
        return True


class RateLimitedLLM(ModelGateway):
    async def generate(self, request: ModelRequest) -> ModelResponse:
        raise ModelError("OpenRouter error (HTTP 429)", error_code="provider_rate_limit")

    async def health_check(self) -> bool:
        return True


def _live_state() -> ResearchState:
    source_id = str(uuid4())
    state = ResearchState(request_id=uuid4())
    state.metadata["live_findings"] = [
        {
            "sources": [
                {
                    "source_id": source_id,
                    "title": "Alpha",
                    "excerpt": EXCERPT,
                    # P5-04: evidence ids are distinct from source ids.
                    "evidence_ids": [str(uuid4())],
                }
            ],
        }
    ]
    return state


def _plan() -> ResearchPlan:
    return ResearchPlan(request_id=uuid4(), objective="What is alpha decay?", tasks=[])


def _limits(**overrides: object) -> RuntimeLimits:
    base = dict(
        max_research_iterations=1,
        max_tool_calls_per_iteration=5,
        max_tool_calls_total=5,
        max_model_calls_per_iteration=1,
        max_model_calls_total=1,
        max_tokens_per_call=100,
        max_tokens_total=1_000,
        max_research_time_seconds=30.0,
        max_tool_call_time_seconds=5.0,
        max_model_call_time_seconds=5.0,
        max_external_api_calls=0,
        max_tool_retry_attempts=0,
        max_model_retry_attempts=0,
        retry_backoff_seconds=0.0,
        retry_backoff_max_seconds=0.0,
    )
    base.update(overrides)
    return RuntimeLimits(**base)  # type: ignore[arg-type]


def _charge(budget: RuntimeBudgetManager, operation: str) -> None:
    budget.before_call(OperationKind.MODEL, operation=operation)


class _OneTaskPlanner:
    async def create_plan(self, request: ResearchRequest, state: ResearchState, context: object = None) -> ResearchPlan:
        plan = ResearchPlan(request_id=request.id, objective=request.objective, tasks=[])
        plan.tasks.append(
            ResearchTask(
                plan_id=plan.id,
                description="Find alpha decay evidence",
                objective="Find alpha decay evidence",
                assigned_tool="web_search",
                tool_input={"query": "alpha decay"},
            )
        )
        return plan


class _SourcedResearch:
    """One successful task. Optionally spends the single model call before analysis."""

    def __init__(self, charge: object | None = None) -> None:
        self._charge = charge
        self.source = Source(url="https://example.org/alpha", title="Alpha")  # type: ignore[arg-type]
        self.evidence = Evidence(source_id=self.source.id, content=EXCERPT)

    async def execute_task(self, task: ResearchTask, context: object = None) -> ToolResult:
        if self._charge is not None:
            self._charge("tool_choice")  # type: ignore[operator]
        return ToolResult(
            success=True,
            tool_name="web_search",
            output={
                "summary": EXCERPT,
                "evidence_ids": [self.evidence.id],
                "source_ids": [self.source.id],
                "source_objects": [self.source],
                "evidence_objects": [self.evidence],
            },
        )


def _run(orchestrator: MasterResearchOrchestrator) -> ResearchState:
    return asyncio.run(orchestrator.start_research(ResearchRequest(objective="What is alpha decay?")))


def test_model_call_budget_falls_back_to_extractive_claims() -> None:
    budget = RuntimeBudgetManager(_limits(), monotonic=lambda: 0.0)
    _charge(budget, "earlier")  # the one allowed model call is already spent
    llm = CountingLLM()
    state = _live_state()
    result = asyncio.run(LiveAnalysisAgent(llm, budget_hook=lambda op: _charge(budget, op)).analyze(state, _plan()))

    assert result["analysis_mode"] == "extractive"
    assert [claim.text for claim in result["claims"]] == [EXCERPT]
    assert llm.calls == 0
    decision = state.metadata["agent_decisions"][-1]
    assert decision["agent"] == "analysis"
    assert decision["source"] == "deterministic"
    assert decision["fallback_reason"] == "model_budget_exhausted"
    assert "Model-call" in decision["detail"]


@pytest.mark.parametrize(
    "limits",
    [
        RuntimeLimits(emergency_stop=True),
        RuntimeLimits(max_research_time_seconds=1.0),
    ],
)
def test_non_model_budget_control_errors_still_propagate(limits: RuntimeLimits) -> None:
    clock = [0.0]
    budget = RuntimeBudgetManager(limits, monotonic=lambda: clock[0])
    if limits.max_research_time_seconds == 1.0:
        clock[0] = 5.0  # wall-clock budget, which is BUDGET but not a model-call budget
    llm = CountingLLM()

    def hook(operation: str) -> None:
        budget.before_call(OperationKind.MODEL, operation=operation)

    with pytest.raises(RuntimeControlError) as caught:
        asyncio.run(LiveAnalysisAgent(llm, budget_hook=hook).analyze(_live_state(), _plan()))

    assert llm.calls == 0
    if limits.emergency_stop:
        assert caught.value.failure_kind is FailureKind.EMERGENCY_STOP
    else:
        assert caught.value.failure_kind is FailureKind.BUDGET
        assert caught.value.operation_kind is None


def test_budget_exhaustion_during_analysis_does_not_fail_the_run() -> None:
    harness = ExecutionHarness(_limits())
    llm = CountingLLM()

    def charge(operation: str) -> None:
        harness.budget.before_call(OperationKind.MODEL, operation=operation)

    research = _SourcedResearch(charge)
    orchestrator = MasterResearchOrchestrator(
        planning_agent=_OneTaskPlanner(),
        research_agent=research,  # type: ignore[arg-type]
        analysis_agent=LiveAnalysisAgent(llm, budget_hook=charge),
        evaluation_agent=DeterministicEvaluationAgent(max_iterations=1),
        report_agent=DeterministicReportAgent(),
        max_iterations=1,
        execution_harness=harness,
    )

    state = _run(orchestrator)

    assert state.status == "completed", state.error
    assert state.error is None
    report = state.metadata["report"]
    assert isinstance(report, dict)
    decisions = report["agent_decisions"]
    analysis = [row for row in decisions if row["agent"] == "analysis"]
    assert len(analysis) == 1
    assert analysis[0]["source"] == "deterministic"
    assert analysis[0]["fallback_reason"] == "model_budget_exhausted"
    assert "analysis (deterministic), fallback: model_budget_exhausted" in report["content"]
    assert llm.calls == 0
    assert any(row["text"] == EXCERPT for row in report["claims"])


def test_emergency_stop_during_analysis_fails_the_run() -> None:
    harness = ExecutionHarness(_limits(max_model_calls_per_iteration=5, max_model_calls_total=5))
    llm = CountingLLM()
    stopped = RuntimeBudgetManager(RuntimeLimits(emergency_stop=True), monotonic=lambda: 0.0)

    def charge(operation: str) -> None:
        if operation == "analysis":
            stopped.before_call(OperationKind.MODEL, operation=operation)

    orchestrator = MasterResearchOrchestrator(
        planning_agent=_OneTaskPlanner(),
        research_agent=_SourcedResearch(),  # type: ignore[arg-type]
        analysis_agent=LiveAnalysisAgent(llm, budget_hook=charge),
        evaluation_agent=DeterministicEvaluationAgent(max_iterations=1),
        report_agent=DeterministicReportAgent(),
        max_iterations=1,
        execution_harness=harness,
    )

    state = _run(orchestrator)

    assert state.status == "failed"
    assert "report" not in state.metadata
    assert llm.calls == 0
    # The harness wraps the stop as a permanent tool/model failure. The run records
    # the emergency stop itself and does not write a report.
    failure = state.metadata["runtime_failure"]
    assert failure["failure_kind"] == "emergency_stop"
    assert "emergency stop" in (state.error or "").lower()
    decisions = state.metadata.get("agent_decisions") or []
    assert not any(row.get("fallback_reason") == "model_budget_exhausted" for row in decisions)


@pytest.mark.parametrize(
    ("evidence", "failed", "iterations_remaining", "decision", "gap_kind"),
    [
        (True, True, True, "CONTINUE", "failed"),
        (False, True, True, "CONTINUE", "failed"),
        (True, True, False, "COMPLETE", "none"),
        (False, True, False, "FAILED", "failed"),
        (True, False, True, "COMPLETE", "none"),
        (False, False, True, "CONTINUE", "insufficient"),
        (True, False, False, "COMPLETE", "none"),
        (False, False, False, "CONTINUE", "insufficient"),
    ],
)
def test_deterministic_evaluator_verdict_table(
    evidence: bool,
    failed: bool,
    iterations_remaining: bool,
    decision: str,
    gap_kind: str,
) -> None:
    request_id = uuid4()
    task = ResearchTask(
        plan_id=request_id,
        description="Find alpha decay evidence",
        objective="Find alpha decay evidence",
        error="timeout" if failed else None,
    )
    plan = ResearchPlan(request_id=request_id, objective="What is alpha decay?", tasks=[task])
    task.plan_id = plan.id
    state = ResearchState(
        request_id=request_id,
        iteration_number=0 if iterations_remaining else 1,
        completed_task_ids=[] if failed else [task.id],
        failed_task_ids=[task.id] if failed else [],
        gathered_evidence=[uuid4()] if evidence else [],
    )

    result = asyncio.run(DeterministicEvaluationAgent(max_iterations=2).evaluate(state, plan, {}))

    assert result.decision == decision
    if gap_kind == "failed":
        assert result.gaps == ["Failed task: Find alpha decay evidence: timeout"]
    elif gap_kind == "insufficient":
        assert result.gaps == ["Insufficient evidence gathered"]
    else:
        assert result.gaps == []
    if decision == "FAILED":
        assert not state.gathered_evidence
        assert "No evidence was gathered" in (result.reasoning or "")
    if decision == "COMPLETE" and failed:
        assert "No research rounds remain" in (result.reasoning or "")


def test_failed_task_gaps_name_each_task() -> None:
    request_id = uuid4()
    tasks = [
        ResearchTask(plan_id=request_id, description="alpha evidence", objective="alpha evidence", error="timeout"),
        ResearchTask(plan_id=request_id, description="beta evidence", objective="beta evidence"),
    ]
    plan = ResearchPlan(request_id=request_id, objective="Compare decays", tasks=tasks)
    for task in tasks:
        task.plan_id = plan.id
    state = ResearchState(
        request_id=request_id,
        iteration_number=0,
        failed_task_ids=[task.id for task in tasks],
        gathered_evidence=[uuid4()],
    )

    result = asyncio.run(DeterministicEvaluationAgent(max_iterations=3).evaluate(state, plan, {}))

    assert result.decision == "CONTINUE"
    assert result.gaps == [
        "Failed task: alpha evidence: timeout",
        "Failed task: beta evidence",
    ]


def test_llm_evaluator_fallback_honours_iteration_cap() -> None:
    """A rate-limited evaluator on the last round must not CONTINUE just because a task failed."""
    request_id = uuid4()
    task = ResearchTask(plan_id=request_id, description="alpha evidence", objective="alpha evidence", error="timeout")
    plan = ResearchPlan(request_id=request_id, objective="What is alpha decay?", tasks=[task])
    task.plan_id = plan.id
    state = ResearchState(
        request_id=request_id,
        iteration_number=0,
        failed_task_ids=[task.id],
        gathered_evidence=[uuid4()],
    )
    agent = LlmEvaluationAgent(RateLimitedLLM(), max_iterations=1, timeout_seconds=0.2)

    result = asyncio.run(agent.evaluate(state, plan, {}))

    assert result.decision == "COMPLETE"
    assert state.metadata["agent_decisions"][-1]["source"] == "deterministic"


def test_evaluator_iteration_cap_follows_settings() -> None:
    offline = ResearchApplication(Settings(_env_file=None, max_research_iterations=1))
    assert offline._build_orchestrator().evaluation_agent.max_iterations == 1

    live = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="live",
            openrouter_api_key=SecretStr("k"),
            max_research_iterations=2,
        )
    )
    evaluator = live._build_orchestrator().evaluation_agent
    assert isinstance(evaluator, LlmEvaluationAgent)
    assert evaluator.max_iterations == 2
    assert isinstance(evaluator.fallback, DeterministicEvaluationAgent)
    assert evaluator.fallback.max_iterations == 2
