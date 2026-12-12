"""Master Research Orchestrator for coordinating the research workflow."""

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel

from deep_research.context.context_builder import AgentContext, ResearchContextBuilder
from deep_research.core.attachment_context import ATTACHMENT_TOOL_KINDS, attachment_entry
from deep_research.core.agents.analysis_agent import AnalysisAgent
from deep_research.core.agents.evaluation_agent import EvaluationAgent, EvaluationResult
from deep_research.core.agents.llm_support import DECISIONS_KEY, record_decision
from deep_research.core.agents.planning_agent import PlanningAgent
from deep_research.core.agents.research_agent import ResearchAgent
from deep_research.core.agents.report_agent import ReportAgent, section_heading
from deep_research.domain.research.agent_message import (
    AgentRole,
    MessageBudgetExceeded,
    MessageKind,
    add_message,
    build_message,
)
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import EvaluationRecord, ResearchState
from deep_research.domain.research.research_task import ResearchTask
from deep_research.domain.research_request import ResearchRequest
from deep_research.errors.base import ModelError
from deep_research.persistence.contracts import (
    PersistenceError,
    PersistenceNotFoundError,
    ResearchSessionRepository,
    ResearchSessionSnapshot,
)
from deep_research.runtime.contracts import BudgetUsage, FailureKind, RuntimeControlError, RuntimeLimits
from deep_research.core.orchestration.parallel import (
    DEFAULT_MAX_PARALLEL_TASKS,
    BoundedTaskExecutor,
    aggregate_task_evidence,
)
from deep_research.core.orchestration.step_gate import GateOutcome, StepGate
from deep_research.core.orchestration.supervisor import SafetySupervisor, ToolPermissionDenied
from deep_research.runtime.harness import ExecutionHarness
from deep_research.tools.tool import ToolResult
from deep_research.scale.tracing import aspan

_RUN_LEVEL_KINDS = frozenset({FailureKind.EMERGENCY_STOP, FailureKind.BUDGET})

# Tools that reach the public internet. Tasks using these consume the separate
# external-API budget; attachment/local-file tools deliberately do not.
_EXTERNAL_API_TOOL_IDS = frozenset(
    {
        "academic_search",
        "youtube_transcript",
        "reddit_search",
        "hackernews_search",
        "stackexchange_search",
        "bluesky_search",
        "commons_image_search",
        "sec_filings",
        # Live web/reader tools make real HTTP requests and must consume the same
        # external-API budget as the keyless social/academic connectors. The
        # planner labels are "web_search"/"web_fetch"; the tool ids are the
        # "live_*" variants. Both spellings must be charged (M1).
        "web_search",
        "web_fetch",
        "live_web_search",
        "live_web_fetch",
        "web_page_reader",
    }
)


def _is_external_task(task: ResearchTask, *, live_mode: bool = True) -> bool:
    """Classify a task for the external-API budget.

    An explicit ``external_api`` metadata flag always wins; otherwise the
    assigned tool decides. Offline runs use fake tools with the same planner
    labels (``web_search``) but make no HTTP calls, so the orchestrator passes
    ``live_mode=False`` there and nothing is charged (M1).
    """
    explicit = task.metadata.get("external_api")
    if isinstance(explicit, bool):
        return explicit
    return live_mode and task.assigned_tool in _EXTERNAL_API_TOOL_IDS


class ResumeNotAllowedError(PersistenceError):
    """A persisted session cannot be safely resumed (P3-04); fail closed."""


def _run_level_control_error(exc: BaseException) -> RuntimeControlError | None:
    """Emergency stop or budget, including when the harness wrapped the original error."""
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, RuntimeControlError) and current.failure_kind in _RUN_LEVEL_KINDS:
            return current
        current = current.__cause__
    return None


def _task_failure_message(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text[:500]


def _adaptive_budget_blocker(
    *,
    usage: BudgetUsage,
    limits: RuntimeLimits,
    remaining_seconds: float,
    last_iteration_seconds: float,
    report_reserve_seconds: float,
) -> str | None:
    """P8-05: reason why an extra iteration cannot fit, or ``None`` when it can.

    Pure and offline: iteration, cost (call/token) and wall-clock budgets are
    checked independently. The harness remains the authoritative enforcer.
    """
    if usage.iterations_started >= limits.max_research_iterations:
        return "iteration budget exhausted"
    if (
        usage.tool_calls >= limits.max_tool_calls_total
        or usage.model_calls >= limits.max_model_calls_total
        or usage.tokens >= limits.max_tokens_total
    ):
        return "cost budget exhausted"
    needed = max(0.0, last_iteration_seconds) * 1.25 + max(0.0, report_reserve_seconds)
    if remaining_seconds <= needed:
        return "time budget insufficient for a report"
    return None


class MasterResearchOrchestrator:
    """
    Orchestrates a bounded research state graph using specialized agents.
    """

    _STATE_TRANSITIONS: Dict[str, frozenset[str]] = {
        "initialized": frozenset({"planning"}),
        # reporting is only used when a run-level failure still has evidence to publish
        "planning": frozenset({"researching", "reporting"}),
        "researching": frozenset({"analyzing"}),
        "analyzing": frozenset({"evaluating"}),
        "evaluating": frozenset({"planning", "reporting", "blocked", "failed"}),
        "reporting": frozenset({"completed", "failed"}),
        "completed": frozenset(),
        "blocked": frozenset(),
        "failed": frozenset(),
    }

    def __init__(
        self,
        planning_agent: PlanningAgent,
        research_agent: ResearchAgent,
        analysis_agent: AnalysisAgent,
        evaluation_agent: EvaluationAgent,
        report_agent: ReportAgent,
        max_iterations: int = 3,
        session_repository: ResearchSessionRepository | None = None,
        context_builder: ResearchContextBuilder | None = None,
        execution_harness: ExecutionHarness | None = None,
        step_gate: StepGate | None = None,
        max_parallel_tasks: int = DEFAULT_MAX_PARALLEL_TASKS,
        supervisor: SafetySupervisor | None = None,
        adaptive_extra_iterations: int = 0,
        live_mode: bool = False,
    ):
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        if max_parallel_tasks < 1:
            raise ValueError("max_parallel_tasks must be at least 1")
        if adaptive_extra_iterations < 0:
            raise ValueError("adaptive_extra_iterations must be at least 0")

        self.max_parallel_tasks = max_parallel_tasks
        # P8-06: optional named supervisor; None keeps the legacy behaviour.
        self.supervisor = supervisor
        self.planning_agent = planning_agent
        self.research_agent = research_agent
        self.analysis_agent = analysis_agent
        self.evaluation_agent = evaluation_agent
        self.report_agent = report_agent
        self.max_iterations = max_iterations
        # M1: only live runs make real HTTP calls; offline fake tools reuse the
        # same planner labels and must not consume the external-API budget.
        self.live_mode = live_mode
        # P8-05: opt-in bounded gap-triggered iterations. Zero keeps the legacy loop.
        self.adaptive_extra_iterations = adaptive_extra_iterations
        self.session_repository = session_repository
        self.context_builder = context_builder
        self.execution_harness = execution_harness
        # Optional human-in-the-loop gate; None keeps the original behaviour.
        self.step_gate = step_gate
        # Initialize with a dummy state; will be replaced in _initialize
        self.research_state: ResearchState = ResearchState(request_id=UUID(int=0), status="dummy", status_history=["dummy"])
        self._request: Optional[ResearchRequest] = None
        self._plan: Optional[ResearchPlan] = None
        self._plans: List[ResearchPlan] = []
        self._analysis_result: Optional[Dict[str, Any]] = None
        self._working_context: AgentContext | None = None
        self.prior_work: list[str] = []  # advisory RAG context from earlier runs

    async def start_research(self, request: ResearchRequest) -> ResearchState:
        """
        Start a research run for the given request.
        Returns the final research state.
        """
        self._initialize(request)
        if self.execution_harness is not None:
            self.execution_harness.start_session()
        try:
            self._persist_checkpoint()
        except PersistenceError as exc:
            self._terminate_for_persistence_failure(exc)
            return self.research_state

        await self._run_research_loop()
        return self.research_state

    #: Seconds kept back for the report agent when deciding whether another research iteration fits.
    REPORT_RESERVE_SECONDS = 60.0

    def _should_report_early(self, last_iteration_seconds: float) -> bool:
        """True when another iteration would likely exhaust the wall-clock budget before a report is written.

        Only applies after a CONTINUE verdict with evidence in hand; then the best report so far beats none.
        """
        if self.execution_harness is None or self._analysis_result is None:
            return False
        if self.research_state.status != "evaluating" or not self.research_state.gathered_evidence:
            return False
        remaining = self.execution_harness.budget.remaining_seconds()
        return remaining < 1.25 * last_iteration_seconds + self.REPORT_RESERVE_SECONDS

    async def _report_early(self) -> None:
        self.research_state.metadata["early_report"] = (
            "time budget nearly used: reported the evidence gathered so far instead of another iteration"
        )
        try:
            self._transition_to("reporting")
            await self._reporting_phase()
            self._attach_runtime_report()
            self._persist_checkpoint()
        except RuntimeControlError as exc:
            self._terminate_for_runtime_failure(exc)
            self._attach_runtime_report()
            self._checkpoint_after_runtime_failure()
        except PersistenceError as exc:
            self._terminate_for_persistence_failure(exc)

    def _supervisor_check(self, iteration: int, *, after_iteration: bool = False) -> None:
        """P8-06: check cancellation and, after work, harness accounting."""
        if self.supervisor is None:
            return
        self.supervisor.check_cancellation()
        if after_iteration and self.execution_harness is not None:
            self.supervisor.assert_limits(
                self.execution_harness.budget.snapshot(),
                self.execution_harness.budget.limits,
                iteration=iteration + 1,
            )

    async def _run_tracked_iteration(self, iteration: int) -> float | None:
        """Execute one iteration with the existing control/persistence handling.

        Returns elapsed seconds, or ``None`` when a run-level failure ended the
        run. Shared by the regular and the P8-05 adaptive loop so both obey the
        same harness, supervisor, checkpoint and report rules.
        """
        started = time.monotonic()
        self.research_state.iteration_number = iteration
        try:
            if self.execution_harness is not None:
                self.execution_harness.begin_iteration()
            await self._execute_iteration()
            # P8-06: assert the harness's own accounting after each
            # iteration; this never replaces or relaxes harness limits.
            self._supervisor_check(iteration, after_iteration=True)
            self._attach_runtime_report()
            self._persist_checkpoint()
        except ModelError as exc:
            if exc.details.get("rate_limited"):
                self._terminate_for_run_limit(exc, "rate-limited")
                return None
            self.research_state.status = "failed"
            self.research_state.error = f"Model error: {str(exc)[:500]}"
            self._attach_runtime_report()
            self._checkpoint_after_runtime_failure()
            return None
        except RuntimeControlError as exc:
            if getattr(exc, "rate_limited", False):
                self._terminate_for_run_limit(exc, "rate-limited")
                return None
            if getattr(exc, "budget_exceeded", False):
                self._terminate_for_run_limit(exc, "budget-exceeded")
                return None
            control = _run_level_control_error(exc) or exc
            if control.failure_kind is not FailureKind.EMERGENCY_STOP and self.research_state.gathered_evidence:
                await self._write_partial_report(control)
            else:
                self._terminate_for_runtime_failure(control)
            self._attach_runtime_report()
            self._checkpoint_after_runtime_failure()
            return None
        except PersistenceError as exc:
            self._terminate_for_persistence_failure(exc)
            return None
        return time.monotonic() - started

    async def _run_research_loop(self, start_iteration: int = 0) -> None:
        last_iteration_seconds = 0.0
        for iteration in range(max(0, start_iteration), self.max_iterations):
            self._supervisor_check(iteration)
            if iteration > 0 and self._should_report_early(last_iteration_seconds):
                await self._report_early()
                break
            elapsed = await self._run_tracked_iteration(iteration)
            if elapsed is None:
                break
            last_iteration_seconds = elapsed
            if self._is_terminal_state():
                break
        if not self._is_terminal_state():
            await self._run_adaptive_iterations(last_iteration_seconds)
        if not self._is_terminal_state():
            self._handle_max_iterations_exceeded()
            self._attach_runtime_report()
            try:
                self._persist_checkpoint()
            except PersistenceError as exc:
                self._terminate_for_persistence_failure(exc)

    def _adaptive_budget_reason(self, last_iteration_seconds: float) -> str | None:
        """Use the harness's own snapshot; with no harness only the extra cap applies."""
        harness = self.execution_harness
        if harness is None:
            return None
        return _adaptive_budget_blocker(
            usage=harness.budget.snapshot(),
            limits=harness.limits,
            remaining_seconds=harness.budget.remaining_seconds(),
            last_iteration_seconds=last_iteration_seconds,
            report_reserve_seconds=self.REPORT_RESERVE_SECONDS,
        )

    def _record_adaptive_event(self, event: Dict[str, Any]) -> None:
        """Emit an observable, bounded reason for adaptive loop decisions."""
        entries = self.research_state.metadata.setdefault("adaptive_iterations", [])
        if isinstance(entries, list):
            entries.append(event)
            if len(entries) > 20:
                del entries[:-20]
        self._trace([dict(event)])
        if self.execution_harness is not None and event.get("event") == "adaptive_iteration":
            self.execution_harness.emit(
                "adaptive_iteration",
                metadata={
                    "iteration": event["iteration"],
                    "reason": event["reason"],
                    "gap_count": event["gap_count"],
                },
            )

    def _record_adaptive_iteration(self, iteration: int, reason: str, gaps: Sequence[str]) -> None:
        self._record_adaptive_event(
            {
                "event": "adaptive_iteration",
                "iteration": iteration,
                "reason": reason,
                "gap_count": len(gaps),
                "gaps": [str(gap)[:200] for gap in gaps[:5]],
            }
        )

    def _record_adaptive_stop(self, reason: str, gap_count: int) -> None:
        self._record_adaptive_event(
            {
                "event": "adaptive_stop",
                "reason": reason,
                "gap_count": gap_count,
            }
        )

    async def _run_adaptive_iterations(self, last_iteration_seconds: float) -> None:
        """P8-05: only a CONTINUE verdict with remaining gaps may extend the loop."""
        if self.adaptive_extra_iterations <= 0 or self.research_state.status != "evaluating":
            return
        if self.research_state.evaluation_result != "CONTINUE" or self._is_terminal_state():
            return
        elapsed = last_iteration_seconds
        for _ in range(self.adaptive_extra_iterations):
            gaps = [gap.strip() for gap in self.research_state.last_evaluation_gaps if isinstance(gap, str) and gap.strip()]
            if not gaps or self.research_state.status != "evaluating" or self._is_terminal_state():
                break
            blocked = self._adaptive_budget_reason(elapsed)
            if blocked is not None:
                self._record_adaptive_stop(blocked, len(gaps))
                break
            iteration = self.research_state.iteration_number + 1
            self._record_adaptive_iteration(
                iteration,
                f"evaluation gaps remain after {self.max_iterations} iterations",
                gaps,
            )
            self._supervisor_check(iteration)
            taken = await self._run_tracked_iteration(iteration)
            if taken is None:
                break
            elapsed = taken
            if self._is_terminal_state():
                break

    def _checkpoint_after_runtime_failure(self) -> None:
        try:
            self._persist_checkpoint()
        except PersistenceError as persistence_error:
            self._terminate_for_persistence_failure(persistence_error)

    def recover_session(self, session_id: UUID) -> ResearchState:
        """Reconstruct orchestration state without executing another iteration."""
        if self.session_repository is None:
            raise PersistenceError(
                "Session recovery requires a research session repository",
                error_code="persistence_not_configured",
            )
        snapshot = self.session_repository.load_session(session_id)
        self._request = snapshot.request.model_copy(deep=True)
        self.research_state = snapshot.state.model_copy(deep=True)
        self._plans = [plan.model_copy(deep=True) for plan in snapshot.plans]
        self._plan = next(
            (plan for plan in self._plans if plan.id == self.research_state.current_plan_id),
            None,
        )
        self._analysis_result = None
        self._working_context = None
        return self.research_state

    async def resume_research(self, session_id: UUID) -> ResearchState:
        """Opt-in continuation from the last consistent checkpoint (P3-04).

        The default ``start_research`` path is untouched. Validation is fail-closed:
        terminal, in-flight or inconsistent snapshots are rejected before any agent
        is invoked, and the persisted usage is restored so no budget is reset or
        double-charged.
        """
        if self.session_repository is None:
            raise ResumeNotAllowedError("resume requires a research session repository", error_code="persistence_not_configured")
        snapshot = self.session_repository.load_session(session_id)
        status = snapshot.state.status
        if status in {"completed", "failed", "blocked"}:
            raise ResumeNotAllowedError("terminal session cannot be resumed", error_code="resume_not_allowed")
        if status not in {"initialized", "evaluating"}:
            raise ResumeNotAllowedError("session is not at a consistent checkpoint", error_code="resume_not_allowed")
        if snapshot.state.current_plan_id and not any(plan.id == snapshot.state.current_plan_id for plan in snapshot.plans):
            raise ResumeNotAllowedError("checkpoint plan is missing", error_code="resume_not_allowed")
        runtime = snapshot.state.metadata.get("runtime")
        if not isinstance(runtime, dict) or "usage" not in runtime:
            raise ResumeNotAllowedError("checkpoint has no runtime usage", error_code="resume_not_allowed")
        try:
            usage = BudgetUsage.model_validate(runtime["usage"])
        except Exception as exc:
            raise ResumeNotAllowedError("checkpoint runtime usage is invalid", error_code="resume_not_allowed") from exc

        state = self.recover_session(session_id)
        if self.execution_harness is not None:
            self.execution_harness.restore_session(usage, runtime)
        start = 0 if state.status == "initialized" else state.iteration_number + 1
        await self._run_research_loop(start_iteration=start)
        return self.research_state

    @property
    def working_context(self) -> AgentContext | None:
        """Most recently constructed bounded agent context, if configured."""
        return self._working_context

    def _initialize(self, request: ResearchRequest) -> None:
        self._request = request
        self.research_state = ResearchState(
            request_id=request.id,
            status="initialized",
            status_history=["initialized"],
            metadata={"objective": request.objective},
        )
        self._plan = None
        self._plans = []
        self._analysis_result = None
        self._working_context = None

    async def _execute_iteration(self) -> None:
        await self._planning_phase()
        await self._research_phase()
        await self._analysis_phase()
        evaluation_result = await self._evaluation_phase()
        await self._handle_evaluation_result(evaluation_result)

    async def _planning_phase(self) -> None:
        assert self._request is not None, "Request must be set before planning"
        self._transition_to("planning")
        self._trace([{"event": "stage", "stage": "planning", "status": "started"}])
        context = self._build_context()
        outcome = await self._gate_phase("planning")
        try:
            self._plan = await self._invoke_planning_agent(context)
        except Exception as exc:
            await self._gate_after(outcome, ok=False, error=str(exc))
            raise
        await self._gate_after(outcome, ok=True)
        self._trace([{"event": "plan", "task": str(t.description)[:300], "tool": str(t.assigned_tool or "")} for t in self._plan.tasks])
        self._plans.append(self._plan)
        self.research_state.current_plan_id = self._plan.id
        if not self.live_mode:
            self.research_state.metadata["synthetic"] = True
            self.research_state.metadata["synthetic_reason"] = f"SYNTHETIC — not about {self._request.objective}"
        self.research_state.plan_history.append(self._plan.id)
        self._transition_to("researching")
        self._trace([{"event": "stage", "stage": "researching", "status": "started"}])

    async def _research_phase(self) -> None:
        assert self._plan is not None, "No plan available for research phase"
        try:
            await self._execute_research_tasks(self._plan.tasks)
        finally:
            # Sibling tasks that already finished are kept even when another task raises.
            self._merge_task_results(self._plan.tasks)
        self._trace([{"event": "stage", "stage": "researching", "status": "completed"}])
        # Note: We assume that the research phase does not change the plan itself.

    def _merge_task_results(self, tasks: List[ResearchTask]) -> None:
        """Copy finished tasks into session state. Safe to call more than once.

        P8-03: aggregation is deterministic (plan order, first-seen de-dup) and
        each parallel task's evidence stays attributed via ``TaskEvidence``.
        """
        aggregate = aggregate_task_evidence(tasks)
        self._extend_unique(self.research_state.completed_task_ids, list(aggregate.completed_task_ids))
        self._extend_unique(self.research_state.gathered_evidence, list(aggregate.evidence_ids))
        self._extend_unique(self.research_state.consulted_sources, list(aggregate.source_ids))
        self._extend_unique(self.research_state.failed_task_ids, list(aggregate.failed_task_ids))
        if aggregate.error:
            self.research_state.error = aggregate.error

    def _tool_permitted(self, task: ResearchTask) -> bool:
        """P8-06: enforce per-agent tool permissions when a supervisor is configured."""
        if self.supervisor is None or not task.assigned_tool:
            return True
        try:
            self.supervisor.check_tool_permission(AgentRole.RESEARCHER, task.assigned_tool)
        except ToolPermissionDenied as exc:
            task.status = "failed"
            task.error = exc.message[:500]
            return False
        return True

    def _task_factories(self, prepared: list[tuple[ResearchTask, Any, GateOutcome | None]]) -> List[Callable[[], Awaitable[ToolResult]]]:
        """P8-03: defer coroutine creation until a bounded executor grants a slot."""
        factories: List[Callable[[], Awaitable[ToolResult]]] = []
        for task, context, _ in prepared:

            def make_factory(current: ResearchTask = task, ctx: Any = context) -> Callable[[], Awaitable[ToolResult]]:
                async def invoke() -> ToolResult:
                    return await self._invoke_research_agent(current, ctx)

                return invoke

            factories.append(make_factory())
        return factories

    async def _execute_research_tasks(self, tasks: List[ResearchTask]) -> List[ResearchTask]:
        """
        Execute a list of research tasks using the research agent.
        Returns the list of tasks with updated status and results.

        Without a step gate (no operator approvals), attachment tasks run first (their output is
        injected into the others) and the remaining independent tasks run concurrently; results are
        applied in plan order so state updates stay deterministic. With a gate, tasks run one by one.
        """
        parallel = self.step_gate is None or getattr(self.step_gate, "parallel_safe", False) is True
        if parallel and len(tasks) > 1:
            first = [t for t in tasks if t.assigned_tool in ATTACHMENT_TOOL_KINDS]
            rest = [t for t in tasks if t.assigned_tool not in ATTACHMENT_TOOL_KINDS]
            for task in first:
                await self._run_one_task(task)
            prepared = []
            for task in rest:
                outcome = await self._gate_task(task)
                if outcome is not None and not outcome.approved:
                    task.status = "failed"
                    task.error = "rejected by operator"
                    continue
                if not self._tool_permitted(task):
                    continue
                self._inject_attachment_context(task)
                prepared.append((task, self._build_context(task.objective), outcome))
            # P8-03: a per-run task cap complements the bounded model gateway.
            factories = self._task_factories(prepared)
            try:
                results = await BoundedTaskExecutor(self.max_parallel_tasks).run(factories, return_exceptions=True)
            finally:
                for task in rest:
                    task.metadata.pop("attachment_context", None)
            run_level = await self._settle_parallel_results(prepared, results)
            if run_level is not None:
                raise run_level
            return list(tasks)
        completed_tasks: List[ResearchTask] = []
        for task in tasks:
            await self._run_one_task(task)
            completed_tasks.append(task)
        return completed_tasks

    async def _settle_parallel_results(
        self,
        prepared: list[tuple[ResearchTask, Any, GateOutcome | None]],
        results: list[Any],
    ) -> RuntimeControlError | None:
        """Apply finished tasks. Ordinary failures stay on the task; stop and budget are returned."""
        run_level: RuntimeControlError | None = None
        for (task, _, outcome), result in zip(prepared, results):
            if not isinstance(result, BaseException):
                await self._apply_task_result(task, result, outcome)
                continue
            await self._gate_after(outcome, ok=False, error=str(result))
            control = _run_level_control_error(result)
            if control is None:
                task.status = "failed"
                task.error = _task_failure_message(result)
                continue
            if run_level is None or control.failure_kind is FailureKind.EMERGENCY_STOP:
                run_level = control
        return run_level

    async def _run_one_task(self, task: ResearchTask) -> None:
        context = self._build_context(task.objective)
        outcome = await self._gate_task(task)
        if outcome is not None and not outcome.approved:
            task.status = "failed"
            task.error = "rejected by operator"
            return
        if not self._tool_permitted(task):
            return
        self._inject_attachment_context(task)
        try:
            tool_result = await self._invoke_research_agent(task, context)
        except Exception as exc:
            await self._gate_after(outcome, ok=False, error=str(exc))
            # A timed-out or otherwise failed task is that task's failure. Stop the
            # whole run only for emergency stop and budget, which stay fail-closed.
            control = _run_level_control_error(exc)
            if control is not None:
                raise control from exc
            task.status = "failed"
            task.error = _task_failure_message(exc)
            return
        finally:
            task.metadata.pop("attachment_context", None)
        await self._apply_task_result(task, tool_result, outcome)

    async def _apply_task_result(self, task: ResearchTask, tool_result: ToolResult, outcome: GateOutcome | None) -> None:
        await self._gate_after(
            outcome,
            ok=tool_result.success,
            output=self._normalize_tool_output(tool_result.output).get("summary") if tool_result.success else None,
            error=None if tool_result.success else (tool_result.error or "Unknown error"),
        )
        self._trace(self._source_events(tool_result))
        if tool_result.success:
            task.status = "completed"
            output = self._normalize_tool_output(tool_result.output)
            summary = output.get("summary")
            task.result = summary if isinstance(summary, str) else ""

            evidence_ids = output.get("evidence_ids")
            if isinstance(evidence_ids, list):
                self._extend_unique(task.evidence_gathered, evidence_ids)

            source_ids = output.get("source_ids")
            if isinstance(source_ids, list):
                self._extend_unique(task.sources_consulted, source_ids)
            self._record_attachment(task, output)
            self._record_live_finding(task, output, tool_result.metadata)
        else:
            task.status = "failed"
            task.error = tool_result.error or "Unknown error"
        self._record_tool_decision(task, tool_result.metadata)

    def _record_tool_decision(self, task: ResearchTask, metadata: Mapping[str, Any]) -> None:
        """Log who chose the task's tool calls (only for agents that report a tool policy)."""
        policy = metadata.get("tool_policy") if isinstance(metadata, Mapping) else None
        if policy not in ("llm", "deterministic", "llm_then_deterministic"):
            return
        record_decision(
            self.research_state,
            {
                "agent": "researcher",
                "source": policy,
                "task": task.metadata.get("section") or task.objective,
                "model_id": metadata.get("tool_model_id"),
                "fallback_reason": metadata.get("tool_fallback_reason"),
                "status": task.status,
                "trace": metadata.get("tool_trace") or [],
            },
        )

    def _inject_attachment_context(self, task: ResearchTask) -> None:
        """Hand processed attachments to non-attachment tasks as primary sources (transient)."""
        entries = self.research_state.metadata.get("attachment_context")
        if isinstance(entries, list) and entries and task.assigned_tool not in ATTACHMENT_TOOL_KINDS:
            task.metadata["attachment_context"] = list(entries)

    def _record_attachment(self, task: ResearchTask, output: Mapping[str, Any]) -> None:
        entry = attachment_entry(task.assigned_tool, output)
        if entry is None:
            return
        entries = self.research_state.metadata.setdefault("attachment_context", [])
        if isinstance(entries, list):
            entries.append(entry)

    def _record_live_finding(self, task: ResearchTask, output: Mapping[str, Any], metadata: Mapping[str, Any]) -> None:
        """Keep live-mode synthesis and real source metadata for the report.

        Only populated when the research agent returns ``source_objects``
        (live mode); offline/deterministic runs are unaffected.
        """
        source_objects = output.get("source_objects")
        if not isinstance(source_objects, list) or not source_objects:
            return
        sources = [row for row in (_source_row(source) for source in source_objects) if row is not None]
        if not sources:
            return
        excerpts = _evidence_excerpts(output.get("evidence_objects"))
        evidence_ids = _evidence_ids_by_source(output.get("evidence_objects"))
        # The rendered heading is the section context used for stable claim ids.
        rendered_section = section_heading({"section": task.metadata.get("section"), "objective": task.objective})
        for row in sources:
            if row["source_id"] in excerpts:
                row["excerpt"] = excerpts[row["source_id"]]
            # P5-04: real evidence ids travel with their source for claim mapping.
            row["evidence_ids"] = evidence_ids.get(row["source_id"], [])
            row["section"] = rendered_section
        findings = self.research_state.metadata.setdefault("live_findings", [])
        if isinstance(findings, list):
            reported = metadata.get("search_providers")
            providers = (
                [str(p) for p in reported]
                if isinstance(reported, (list, tuple))
                else ([str(metadata["provider"])] if metadata.get("provider") else [])
            )
            findings.append(
                {
                    "task_id": str(task.id),
                    "objective": task.objective,
                    "section": task.metadata.get("section"),
                    "kind": "attachment" if task.assigned_tool in ATTACHMENT_TOOL_KINDS else "web",
                    "query": metadata.get("query"),
                    "summary": output.get("summary") if isinstance(output.get("summary"), str) else "",
                    "attachment": {k: output.get(k) for k in ("page_count", "has_text", "note", "image_count", "ocr_engine")}
                    if task.assigned_tool in ATTACHMENT_TOOL_KINDS
                    else None,
                    "model_id": metadata.get("model_id"),
                    "synthesis": metadata.get("synthesis"),
                    "synthesis_error": metadata.get("synthesis_error"),
                    "provider": metadata.get("provider"),
                    "search_providers": providers,
                    "sources": sources,
                }
            )

    async def _analysis_phase(self) -> None:
        assert self._plan is not None, "No plan available for analysis phase"
        self._transition_to("analyzing")
        self._trace([{"event": "stage", "stage": "analyzing", "status": "started"}])
        context = self._build_context()
        outcome = await self._gate_phase("analysis")
        try:
            self._analysis_result = await self._invoke_analysis_agent(self._plan, context)
        except Exception as exc:
            await self._gate_after(outcome, ok=False, error=str(exc))
            raise
        await self._gate_after(outcome, ok=True)
        # P8-07: make the researcher -> analyst evidence handoff explicit.
        self._record_handoff(
            sender=AgentRole.RESEARCHER,
            recipient=AgentRole.ANALYST,
            kind=MessageKind.EVIDENCE_HANDOFF,
            scope=str(self._plan.id),
            summary="Research results handed to analysis",
            payload={
                "completed_tasks": len(self.research_state.completed_task_ids),
                "evidence_count": len(self.research_state.gathered_evidence),
                "source_count": len(self.research_state.consulted_sources),
            },
        )

    async def _evaluation_phase(self) -> EvaluationResult:
        assert self._plan is not None, "No plan available for evaluation phase"
        assert self._analysis_result is not None, "No analysis result available for evaluation phase"
        self._transition_to("evaluating")
        self._trace([{"event": "stage", "stage": "evaluating", "status": "started"}])
        context = self._build_context()
        outcome = await self._gate_phase("evaluation")
        try:
            evaluation = await self._invoke_evaluation_agent(self._plan, self._analysis_result, context)
        except Exception as exc:
            await self._gate_after(outcome, ok=False, error=str(exc))
            raise
        await self._gate_after(outcome, ok=True, output={"decision": evaluation.decision})
        self._trace(
            [
                {"event": "stage", "stage": "evaluating", "status": "completed"},
                {"event": "verdict", "decision": str(evaluation.decision), "gaps": [str(g)[:200] for g in (evaluation.gaps or [])[:5]]},
            ]
        )
        return evaluation

    async def _handle_evaluation_result(self, evaluation_result: EvaluationResult) -> None:
        self.research_state.last_evaluation_gaps = list(evaluation_result.gaps)
        self.research_state.last_evaluation_reasoning = evaluation_result.reasoning
        self.research_state.last_evaluation_confidence = evaluation_result.confidence
        self.research_state.evaluation_result = evaluation_result.decision
        self.research_state.evaluation_history.append(
            EvaluationRecord(
                iteration_number=self.research_state.iteration_number,
                decision=evaluation_result.decision,
                confidence=evaluation_result.confidence,
                reasoning=evaluation_result.reasoning,
                gaps=evaluation_result.gaps,
            )
        )

        # P8-07: a CONTINUE verdict with gaps is now an explicit, bounded
        # evaluator -> planner handoff rather than an implicit state read.
        if evaluation_result.decision == "CONTINUE" and evaluation_result.gaps:
            self._record_handoff(
                sender=AgentRole.EVALUATOR,
                recipient=AgentRole.PLANNER,
                kind=MessageKind.GAP_HANDOFF,
                scope=f"iteration-{self.research_state.iteration_number}",
                summary="Evidence gaps handed to the planner for replanning",
                payload={"gaps": list(evaluation_result.gaps[:8]), "confidence": evaluation_result.confidence},
            )

        if evaluation_result.decision == "COMPLETE":
            self._transition_to("reporting")
            await self._reporting_phase()
        elif evaluation_result.decision == "BLOCKED":
            self._transition_to("blocked")
        elif evaluation_result.decision == "FAILED":
            self._transition_to("failed")

    async def _reporting_phase(self) -> None:
        assert self._analysis_result is not None, "No analysis result for reporting phase"
        self._trace([{"event": "stage", "stage": "reporting", "status": "started"}])
        context = self._build_context()
        outcome = await self._gate_phase("reporting")
        try:
            report = await self._invoke_report_agent(self._analysis_result, context)
        except Exception as exc:
            await self._gate_after(outcome, ok=False, error=str(exc))
            raise
        await self._gate_after(outcome, ok=True)
        decisions = self.research_state.metadata.get(DECISIONS_KEY)
        if isinstance(decisions, list) and decisions and isinstance(report, dict):
            report["agent_decisions"] = list(decisions)
            report["agent_summary"] = _decision_summary(decisions)
            if isinstance(report.get("content"), str) and report.get("citations") is not None:
                report["content"] = report["content"] + "\n\n" + _decision_markdown(decisions)
        marked_partial = self._mark_partial_report(report)
        if marked_partial and isinstance(report, dict):
            from deep_research.verification.publication_gate import apply_publication_gate

            publication = report.get("publication")
            mode = publication.get("mode", "verified") if isinstance(publication, dict) else "verified"
            apply_publication_gate(report, self.research_state, mode=str(mode))
        self._record_handoff(
            sender=AgentRole.REPORTER,
            recipient=AgentRole.SUPERVISOR,
            kind=MessageKind.RESULT,
            scope=str(self._plan.id) if self._plan is not None else "report",
            summary="Final report handed to the supervisor",
            payload={
                "terminal_status": self.research_state.status,
                "sections": len(report.get("sections", [])) if isinstance(report, dict) else 0,
            },
        )
        self.research_state.metadata["report"] = report
        self._trace([{"event": "stage", "stage": "reporting", "status": "completed"}])
        if self.research_state.error:  # a task failed earlier but the run recovered
            self.research_state.metadata["last_task_error"] = self.research_state.error
            self.research_state.error = None
        self._transition_to("completed")

    async def _gate_phase(self, kind: str) -> GateOutcome | None:
        if self.step_gate is None:
            return None
        self._pause_budget_clock()
        try:
            outcome = await self.step_gate.before(
                kind,
                f"{kind} (iteration {self.research_state.iteration_number})",
                {"iteration": self.research_state.iteration_number},
            )
        finally:
            self._resume_budget_clock()
        if not outcome.approved:
            reason = "stopped by operator" if outcome.stopped else "rejected by operator"
            raise RuntimeControlError(
                f"{kind} {reason}",
                failure_kind=FailureKind.EMERGENCY_STOP,
                operation=kind,
            )
        return outcome

    async def _gate_task(self, task: ResearchTask) -> GateOutcome | None:
        if self.step_gate is None:
            return None
        self._pause_budget_clock()
        try:
            outcome = await self.step_gate.before(
                "research_task",
                task.description[:120],
                {"objective": task.objective, "description": task.description, "tool": task.assigned_tool},
            )
        finally:
            self._resume_budget_clock()
        if outcome.stopped:
            raise RuntimeControlError(
                "research stopped by operator",
                failure_kind=FailureKind.EMERGENCY_STOP,
                operation="research_task",
            )
        if outcome.approved:
            objective = outcome.inputs.get("objective")
            if isinstance(objective, str) and objective.strip():
                task.objective = objective.strip()
            description = outcome.inputs.get("description")
            if isinstance(description, str) and description.strip():
                task.description = description.strip()
        return outcome

    def _pause_budget_clock(self) -> None:
        if self.execution_harness is not None:
            self.execution_harness.budget.pause_clock()

    def _resume_budget_clock(self) -> None:
        if self.execution_harness is not None:
            self.execution_harness.budget.resume_clock()

    async def _gate_after(self, outcome: GateOutcome | None, *, ok: bool, output: Any = None, error: str | None = None) -> None:
        if self.step_gate is not None and outcome is not None:
            await self.step_gate.after(outcome, ok=ok, output=output, error=error)

    def _record_handoff(
        self,
        *,
        sender: AgentRole,
        recipient: AgentRole,
        kind: MessageKind,
        scope: str,
        summary: str,
        payload: Dict[str, Any] | None = None,
        evidence_ids: List[str] | None = None,
    ) -> None:
        """Record a bounded typed handoff (P8-07); a logging failure never breaks the run."""
        try:
            add_message(
                self.research_state,
                build_message(
                    sender=sender,
                    recipient=recipient,
                    kind=kind,
                    scope=scope,
                    summary=summary,
                    payload=payload,
                    evidence_ids=evidence_ids,
                ),
            )
        except (ValueError, TypeError, MessageBudgetExceeded) as exc:
            self._trace([{"event": "handoff_record_failed", "error_type": type(exc).__name__}])

    def _trace(self, events: List[Dict[str, Any]]) -> None:
        """Hand real progress events (plan tasks, queries, sources, verdicts) to an optional gate ``trace``."""

        trace = getattr(getattr(self, "step_gate", None), "trace", None)
        if callable(trace) and events:
            try:
                trace(events)
            except Exception:  # noqa: BLE001 - tracing must never break research
                pass

    @staticmethod
    def _source_events(tool_result: Any) -> List[Dict[str, Any]]:
        meta = tool_result.metadata if isinstance(getattr(tool_result, "metadata", None), dict) else {}
        out = tool_result.output if isinstance(getattr(tool_result, "output", None), dict) else {}
        queries = meta.get("queries") or ([meta["query"]] if meta.get("query") else [])
        events: List[Dict[str, Any]] = [{"event": "search", "query": str(q)[:300]} for q in queries if q]
        seen: set[str] = set()

        def _val(obj: Any, key: str) -> str:
            raw = obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
            return "" if raw is None else str(raw)

        for item in [*(out.get("source_objects") or []), *(out.get("results") or [])][:20]:
            url, title = _val(item, "url"), _val(item, "title")
            key = url or title
            if not key or key in seen:
                continue
            seen.add(key)
            snippet = _val(item, "snippet") or _val(item, "description") or ("" if url else "attached file")
            events.append({"event": "source", "url": url[:500], "title": title[:200], "snippet": snippet[:240]})
        return events

    def _is_terminal_state(self) -> bool:
        return self.research_state.status in ("completed", "failed", "blocked", "rate-limited", "budget-exceeded")

    def _handle_max_iterations_exceeded(self) -> None:
        if not self._is_terminal_state():
            self._transition_to("failed")
            self.research_state.error = f"Research failed to complete within {self.max_iterations} iterations"

    def _transition_to(self, next_status: str) -> None:
        current_status = self.research_state.status
        allowed_statuses = self._STATE_TRANSITIONS.get(current_status, frozenset())
        if next_status not in allowed_statuses:
            raise RuntimeError(f"Invalid research state transition: {current_status} -> {next_status}")
        self.research_state.status = next_status
        self.research_state.status_history.append(next_status)

    def _build_context(self, current_task: str | None = None) -> AgentContext | None:
        if self.context_builder is None:
            return None
        assert self._request is not None, "Request must be set before context creation"
        self._working_context = self.context_builder.build(
            request=self._request,
            state=self.research_state,
            current_task=current_task,
            prior_work=self.prior_work,
        )
        return self._working_context

    async def _invoke_planning_agent(self, context: AgentContext | None) -> ResearchPlan:
        assert self._request is not None
        request = self._request

        async def operation() -> ResearchPlan:
            if context is None:
                return await self.planning_agent.create_plan(request=request, state=self.research_state)
            return await self.planning_agent.create_plan(
                request=request,
                state=self.research_state,
                context=context,
            )

        async with aspan("adr.agent", **{"adr.agent": "planning"}):
            if self.execution_harness is None:
                return await operation()
            return await self.execution_harness.execute_model("planning", operation, meter=False)

    async def _invoke_research_agent(self, task: ResearchTask, context: AgentContext | None) -> ToolResult:
        async def operation() -> ToolResult:
            if context is None:
                return await self.research_agent.execute_task(task)
            return await self.research_agent.execute_task(task, context=context)

        async with aspan(
            "adr.agent", **{"adr.agent": "research", "adr.task.tool": task.assigned_tool, "adr.task.section": task.metadata.get("section")}
        ):
            if self.execution_harness is None:
                return await operation()
            return await self.execution_harness.execute_tool(
                f"research_task:{task.id}",
                operation,
                external_api=_is_external_task(task, live_mode=self.live_mode),
            )

    async def _invoke_analysis_agent(self, plan: ResearchPlan, context: AgentContext | None) -> Dict[str, Any]:
        async def operation() -> Dict[str, Any]:
            if context is None:
                return await self.analysis_agent.analyze(self.research_state, plan)
            return await self.analysis_agent.analyze(self.research_state, plan, context=context)

        async with aspan("adr.agent", **{"adr.agent": "analysis"}):
            if self.execution_harness is None:
                return await operation()
            return await self.execution_harness.execute_model("analysis", operation, meter=False)

    async def _invoke_evaluation_agent(
        self,
        plan: ResearchPlan,
        analysis_result: Dict[str, Any],
        context: AgentContext | None,
    ) -> EvaluationResult:
        async def operation() -> EvaluationResult:
            if context is None:
                return await self.evaluation_agent.evaluate(self.research_state, plan, analysis_result)
            return await self.evaluation_agent.evaluate(self.research_state, plan, analysis_result, context=context)

        async with aspan("adr.agent", **{"adr.agent": "evaluation"}):
            if self.execution_harness is None:
                return await operation()
            return await self.execution_harness.execute_model("evaluation", operation, meter=False)

    async def _invoke_report_agent(self, analysis_result: Dict[str, Any], context: AgentContext | None) -> Dict[str, Any]:
        async def operation() -> Dict[str, Any]:
            # P5-06: pass every plan so original objectives from earlier
            # iterations survive replanning; the active plan is kept as fallback.
            plans = tuple(self._plans)
            if context is None:
                return await self.report_agent.generate_report(self.research_state, analysis_result, plan=self._plan, plans=plans)
            return await self.report_agent.generate_report(
                self.research_state, analysis_result, context=context, plan=self._plan, plans=plans
            )

        async with aspan("adr.agent", **{"adr.agent": "reporting"}):
            if self.execution_harness is None:
                return await operation()
            return await self.execution_harness.execute_model("reporting", operation, meter=False)

    def _persist_checkpoint(self) -> None:
        if self.session_repository is None:
            return
        assert self._request is not None, "Request must be set before persistence"

        existing: ResearchSessionSnapshot | None = None
        try:
            existing = self.session_repository.load_session(self.research_state.id)
        except PersistenceNotFoundError:
            pass

        plans_by_id = {plan.id: plan.model_copy(deep=True) for plan in (existing.plans if existing else [])}
        for plan in self._plans:
            plans_by_id[plan.id] = plan.model_copy(deep=True)

        report = self.research_state.metadata.get("report")
        report_metadata = dict(report) if isinstance(report, Mapping) else dict(existing.report_metadata) if existing else {}
        snapshot = ResearchSessionSnapshot(
            request=self._request.model_copy(deep=True),
            state=self.research_state.model_copy(deep=True),
            plans=list(plans_by_id.values()),
            sources=list(existing.sources) if existing else [],
            evidence=list(existing.evidence) if existing else [],
            claims=list(existing.claims) if existing else [],
            evidence_task_links=dict(existing.evidence_task_links) if existing else {},
            report_metadata=report_metadata,
        )
        self.session_repository.save_session(snapshot)

    def _terminate_for_persistence_failure(self, error: PersistenceError) -> None:
        self.research_state.status = "failed"
        if not self.research_state.status_history or self.research_state.status_history[-1] != "failed":
            self.research_state.status_history.append("failed")
        self.research_state.error = f"Persistence failure: {error.message}"

    def _terminate_for_run_limit(self, exc: BaseException, status: str) -> None:
        """Stop a run for a rate limit or LLM-call-budget exhaustion."""
        is_rate_limit = status == "rate-limited"
        self.research_state.status = status
        if not self.research_state.status_history or self.research_state.status_history[-1] != status:
            self.research_state.status_history.append(status)
        self.research_state.error = f"{status}: {str(exc)[:500]}"
        failure = {
            "error_code": "rate_limited" if is_rate_limit else "llm_call_budget_exceeded",
            "failure_kind": "transient" if is_rate_limit else "budget",
            "operation": "llm",
            "operation_kind": None,
            "attempts": 0,
            "details": {"rate_limited": is_rate_limit},
        }
        self.research_state.metadata["runtime_failure"] = failure
        if self.execution_harness is not None:
            self.research_state.metadata["runtime"] = self.execution_harness.report().model_dump(mode="json")
        runtime = self.research_state.metadata.get("runtime")
        if isinstance(runtime, dict):
            runtime["failure_count"] = max(1, int(runtime.get("failure_count", 0) or 0))
            runtime["last_failure"] = failure
        self._attach_runtime_report()
        self._checkpoint_after_runtime_failure()

    def _terminate_for_runtime_failure(self, error: RuntimeControlError) -> None:
        if getattr(error, "rate_limited", False):
            self._terminate_for_run_limit(error, "rate-limited")
            return
        if getattr(error, "budget_exceeded", False):
            self._terminate_for_run_limit(error, "budget-exceeded")
            return
        self.research_state.status = "failed"
        if not self.research_state.status_history or self.research_state.status_history[-1] != "failed":
            self.research_state.status_history.append("failed")
        self.research_state.error = f"Runtime failure: {error.message}"
        self._remember_runtime_failure(error)

    def _remember_runtime_failure(self, error: RuntimeControlError) -> None:
        failure = {
            "error_code": error.error_code,
            "failure_kind": error.failure_kind.value,
            "operation": error.operation,
            "operation_kind": (error.operation_kind.value if error.operation_kind else None),
            "attempts": error.attempts,
            "details": error.details,
        }
        self.research_state.metadata["runtime_failure"] = failure
        if self.execution_harness is not None:
            self.research_state.metadata["runtime"] = self.execution_harness.report().model_dump(mode="json")
        runtime = self.research_state.metadata.get("runtime")
        if isinstance(runtime, dict):
            runtime["failure_count"] = max(1, int(runtime.get("failure_count", 0) or 0))
            runtime["last_failure"] = dict(failure)

    async def _write_partial_report(self, exc: RuntimeControlError) -> None:
        """Publish the evidence already gathered after a run-level failure that is not an emergency stop."""
        self.research_state.metadata["partial_report"] = (
            f"{exc.failure_kind.value}: reported the evidence gathered so far instead of continuing ({exc.message})"
        )
        self._remember_runtime_failure(exc)
        try:
            await self._reach_reporting_for_partial()
            await self._reporting_phase()
        except RuntimeControlError as report_error:
            self._terminate_for_runtime_failure(report_error)
        except PersistenceError as persist_error:
            self._terminate_for_persistence_failure(persist_error)

    async def _reach_reporting_for_partial(self) -> None:
        if self.research_state.status == "researching":
            self._transition_to("analyzing")
            if self._analysis_result is None:
                self._analysis_result = await self._partial_analysis()
        if self.research_state.status == "analyzing":
            if self._analysis_result is None:
                self._analysis_result = await self._partial_analysis()
            self._transition_to("evaluating")
        if self.research_state.status == "evaluating":
            self._transition_to("reporting")
            return
        if self.research_state.status == "planning" and self._analysis_result is not None:
            self._transition_to("reporting")
            return
        raise RuntimeControlError(
            "Cannot write a partial report from the current state",
            failure_kind=FailureKind.PERMANENT,
            operation="partial_report",
        )

    async def _partial_analysis(self) -> Dict[str, Any]:
        if self._plan is not None:
            try:
                return await self._invoke_analysis_agent(self._plan, self._build_context())
            except RuntimeControlError:
                pass
        reason = self.research_state.metadata.get("partial_report")
        summary = reason if isinstance(reason, str) and reason else "Partial report from the evidence gathered so far."
        return {"summary": summary, "claims": []}

    def _mark_partial_report(self, report: Any) -> bool:
        if not isinstance(report, dict):
            return False
        reason = self.research_state.metadata.get("partial_report")
        if not isinstance(reason, str) or not reason.strip():
            if not self.research_state.failed_task_ids:
                return False
            reason = "one or more research tasks failed; this report covers the evidence gathered so far"
        self.research_state.metadata["partial_report"] = reason
        report["partial"] = True
        report["partial_reason"] = reason
        runtime = report.get("runtime")
        if not isinstance(runtime, dict):
            runtime_metadata = self.research_state.metadata.get("runtime")
            if isinstance(runtime_metadata, dict):
                runtime = dict(runtime_metadata)
                report["runtime"] = runtime
        failure = self.research_state.metadata.get("runtime_failure")
        if isinstance(runtime, dict) and isinstance(failure, dict):
            runtime["last_failure"] = dict(failure)
        content = report.get("content")
        if isinstance(content, str):
            report["content"] = f"Partial report: {reason}\n\n{content}"
        return True

    def _attach_runtime_report(self) -> None:
        if self.execution_harness is not None:
            self.research_state.metadata["runtime"] = self.execution_harness.report().model_dump(mode="json")

    @staticmethod
    def _extend_unique(target: List[UUID], values: List[Any]) -> None:
        known = set(target)
        for value in values:
            if isinstance(value, UUID) and value not in known:
                target.append(value)
                known.add(value)

    @staticmethod
    def _normalize_tool_output(output: Any) -> Mapping[str, Any]:
        if isinstance(output, BaseModel):
            return output.model_dump()
        if isinstance(output, Mapping):
            return output
        return {}


def _source_row(source: Any) -> Optional[Dict[str, Any]]:
    """JSON-safe citation row: web sources need a URL; attachment sources are labelled instead."""
    source_id = getattr(source, "id", None)
    if source_id is None:
        return None
    url = getattr(source, "url", None)
    metadata = getattr(source, "metadata", None) or {}
    is_attachment = bool(metadata.get("attachment")) if isinstance(metadata, dict) else False
    if url is None and not is_attachment:
        return None
    title = getattr(source, "title", None) or (str(url) if url else "Attachment")
    row: Dict[str, Any] = {"source_id": str(source_id), "url": str(url) if url else None, "title": title}
    # P5-04: provenance must survive into the report's claim-evidence mapping.
    retrieved_at = getattr(source, "retrieved_at", None)
    if retrieved_at is not None:
        row["retrieved_at"] = retrieved_at.isoformat() if hasattr(retrieved_at, "isoformat") else str(retrieved_at)
    if is_attachment and isinstance(metadata, dict):
        row["kind"] = "attachment"
        row["page"] = metadata.get("page")
    elif isinstance(metadata, dict):
        if metadata.get("source_type"):
            # Public-source tools (academic / video / social / image): keep what the citation needs.
            row["source_type"] = str(metadata["source_type"])
        # L6: provenance must also survive for plain web-search sources, which
        # have no source_type. Never copy secrets or arbitrary metadata fields.
        for key in ("tool_identifier", "provider", "authors", "year", "venue", "image_url", "license"):
            if metadata.get(key):
                row["tool" if key == "tool_identifier" else key] = str(metadata[key])
    return row


_EXCERPT_CHARS = 2000


def _evidence_excerpts(evidence_objects: Any) -> Dict[str, str]:
    """Source id -> concatenated evidence text (capped), so claims can be checked against what was read."""
    out: Dict[str, str] = {}
    if not isinstance(evidence_objects, list):
        return out
    for item in evidence_objects:
        source_id, content = getattr(item, "source_id", None), getattr(item, "content", None)
        if source_id is None or not isinstance(content, str) or not content.strip():
            continue
        key = str(source_id)
        joined = (out.get(key, "") + "\n" + content.strip()).strip()
        out[key] = joined[:_EXCERPT_CHARS]
    return out


def _evidence_ids_by_source(evidence_objects: Any) -> Dict[str, List[str]]:
    """Source id -> the real evidence ids collected for that source (P5-04)."""
    out: Dict[str, List[str]] = {}
    if not isinstance(evidence_objects, list):
        return out
    for item in evidence_objects:
        source_id, evidence_id = getattr(item, "source_id", None), getattr(item, "id", None)
        if source_id is None or evidence_id is None:
            continue
        ids = out.setdefault(str(source_id), [])
        value = str(evidence_id)
        if value not in ids:
            ids.append(value)
    return out


def _decision_summary(decisions: List[Any]) -> Dict[str, Dict[str, int]]:
    """Count decisions per agent and source, e.g. {"planner": {"llm": 2}}."""
    summary: Dict[str, Dict[str, int]] = {}
    for entry in decisions:
        if isinstance(entry, dict):
            per_agent = summary.setdefault(str(entry.get("agent")), {})
            source = str(entry.get("source"))
            per_agent[source] = per_agent.get(source, 0) + 1
    return summary


def _decision_markdown(decisions: List[Any]) -> str:
    """Short, human-readable log of agent decisions for the report."""
    lines = ["## How this research was run", ""]
    for entry in decisions:
        if not isinstance(entry, dict):
            continue
        label = f"Round {int(entry.get('iteration', 0)) + 1} - {entry.get('agent')} ({entry.get('source')})"
        if entry.get("fallback_reason"):
            label += f", fallback: {entry['fallback_reason']}"
        agent = entry.get("agent")
        if agent == "planner":
            queries = [t.get("query") for t in entry.get("tasks") or [] if isinstance(t, dict) and t.get("query")]
            detail = "; ".join(str(q) for q in queries)
        elif agent == "evaluator":
            detail = f"{entry.get('decision')}" + (f" - gaps: {'; '.join(entry.get('gaps') or [])}" if entry.get("gaps") else "")
        else:
            steps = [t for t in entry.get("trace") or [] if isinstance(t, dict)]
            detail = " -> ".join(str(t.get("action")) for t in steps)
        lines.append(f"- {label}: {detail}" if detail else f"- {label}")
    return "\n".join(lines)
