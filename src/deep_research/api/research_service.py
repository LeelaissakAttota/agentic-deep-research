"""Application service connecting the bounded orchestrator to product APIs."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from typing import Any, NamedTuple, cast
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from deep_research.core.agents.analysis_agent import AnalysisAgent, DeterministicAnalysisAgent
from deep_research.core.agents.deterministic_research_agent import (
    DeterministicResearchAgent,
)
from deep_research.core.agents.research_agent import ResearchAgent
from deep_research.core.agents.evaluation_agent import DeterministicEvaluationAgent, EvaluationAgent
from deep_research.core.agents.planning_agent import DeterministicPlanningAgent, PlanningAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.verification.fact_check import ClaimVerifier
from deep_research.core.config import Settings
from deep_research.core.orchestration.master_research_orchestrator import (
    MasterResearchOrchestrator,
)
from deep_research.core.orchestration.step_gate import StepGate
from deep_research.core.orchestration.supervisor import SafetySupervisor
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchAttachment, ResearchRequest
from deep_research.context.context_builder import ResearchContextBuilder
from deep_research.memory.factory import LongTermMemory, build_long_term_memory
from deep_research.models.model_gateway import ModelGateway
from deep_research.tools.web_tools import WebFetchTool
from deep_research.persistence.contracts import PersistenceNotFoundError, ResearchSessionRepository
from deep_research.runtime.contracts import OperationKind
from deep_research.runtime.harness import ExecutionHarness, InMemoryRuntimeObserver
from deep_research.security import find_sensitive_data_path

# P3-05: bounded staleness window for the process-local read cache.
_CACHE_TTL_SECONDS = 2.0


class _CacheEntry(NamedTuple):
    state: ResearchState
    token: str | None  # authoritative saved_at; None = warmed by submit, not yet validated
    inserted: float

    def __getattr__(self, name: str) -> Any:
        # Backward compatibility: existing callers read ResearchState fields from _states.
        return getattr(self.state, name)


# Canonical report key order for consistent serialization
_REPORT_KEY_ORDER = (
    "title",
    "content",
    "claims",
    "evidence_gathered",
    "sources_consulted",
    "iteration_count",
    "status",
    "citations",
    "agent_mode",
)

# Canonical claim key order
_CLAIM_KEY_ORDER = ("id", "text", "evidence_ids", "confidence")

# Canonical runtime usage key order
_USAGE_KEY_ORDER = (
    "iterations_started",
    "tool_calls",
    "model_calls",
    "external_api_calls",
    "tokens",
    "elapsed_seconds",
    "tool_calls_this_iteration",
    "model_calls_this_iteration",
)

# Canonical runtime key order
_RUNTIME_KEY_ORDER = ("usage", "event_count", "failure_count", "last_failure", "model_ids", "cost_estimate")


def _ordered(mapping: dict[str, Any], order: tuple[str, ...]) -> dict[str, Any]:
    """Return ``mapping`` with canonical keys first and every other key preserved.

    Known keys are emitted in ``order`` for deterministic serialization; unknown keys are
    appended in sorted order. No key is ever dropped.
    """
    result = {k: mapping[k] for k in order if k in mapping}
    result.update({k: mapping[k] for k in sorted(mapping, key=str) if k not in order})
    return result


def _normalize_claims(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize claim key order without dropping any claim field."""
    return [_ordered(c, _CLAIM_KEY_ORDER) for c in claims]


def _normalize_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """Normalize usage key order without dropping any counter."""
    return _ordered(usage, _USAGE_KEY_ORDER)


def _normalize_runtime(runtime: dict[str, Any]) -> dict[str, Any]:
    """Normalize runtime key order while preserving every original field."""
    result = _ordered(runtime, _RUNTIME_KEY_ORDER)
    if isinstance(result.get("usage"), dict):
        result["usage"] = _normalize_usage(result["usage"])
    return result


def _normalize_report(report: dict[str, Any]) -> dict[str, Any]:
    """Return report with canonical key order, preserving all original keys."""
    result = _ordered(report, _REPORT_KEY_ORDER)
    if isinstance(result.get("claims"), list):
        result["claims"] = _normalize_claims(result["claims"])
    # Ensure agent_mode is present (deterministic for offline runs)
    result.setdefault("agent_mode", "deterministic")
    return result


class ResearchSubmission(BaseModel):
    """Validated product request for one bounded research run."""

    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=1, max_length=10_000)
    metadata: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict,
        max_length=50,
    )
    attachments: list[ResearchAttachment] = Field(default_factory=list, max_length=5)
    resume_session_id: UUID | None = Field(default=None, description="P3-04 opt-in resume target")

    @field_validator("objective")
    @classmethod
    def validate_objective(cls, value: str) -> str:
        objective = value.strip()
        if not objective:
            raise ValueError("objective cannot be blank")
        if "\x00" in objective:
            raise ValueError("objective cannot contain null characters")
        return objective

    @field_validator("metadata")
    @classmethod
    def validate_metadata(
        cls, value: dict[str, str | int | float | bool | None]
    ) -> dict[str, str | int | float | bool | None]:
        sensitive_path = find_sensitive_data_path(value, "metadata")
        if sensitive_path is not None:
            raise ValueError(f"secret-like metadata is not accepted at {sensitive_path}")
        for key, item in value.items():
            if not key.strip() or len(key) > 100:
                raise ValueError("metadata keys must contain 1 to 100 characters")
            if isinstance(item, str) and len(item) > 2_000:
                raise ValueError("metadata string values cannot exceed 2000 characters")
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("metadata numbers must be finite")
        return dict(value)


class ResearchRunResponse(BaseModel):
    """Traceable API representation of a terminal research run."""

    session_id: UUID
    request_id: UUID
    status: str
    error: str | None = None
    report: dict[str, object] | None = None
    runtime: dict[str, object] | None = None


class ResearchApplication:
    """Application boundary for submitting and reading runs with persistent session storage."""

    def __init__(self, settings: Settings, max_sessions: int = 100) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be at least 1")
        self.settings = settings
        self.max_sessions = max_sessions
        # Bounded in-memory session cache (backward compatible); persistent storage via the repository.
        self._states: dict[UUID, _CacheEntry] = {}
        self._cache_ttl_seconds = _CACHE_TTL_SECONDS
        self._cache_lock = threading.Lock()
        self._run_gateway: ModelGateway | None = None
        self._run_budget_hook: Callable[[str], None] | None = None
        self._memory: LongTermMemory | None = None
        self._memory_built = False
        self._learning: Any = None
        self._learning_run: Any = None
        self._session_repo: ResearchSessionRepository | None = None
        self._session_repo_built = False
        self._model_limiter: Any = None  # asyncio.Semaphore, created per run (avoids cross-loop binding)
        from deep_research.observability.metrics import build_metrics
        from deep_research.scale.config import ScaleSettings

        self.metrics = build_metrics(ScaleSettings())

    async def submit(
        self, submission: ResearchSubmission, *, step_gate: StepGate | None = None, run_id: str | None = None
    ) -> ResearchRunResponse:
        """Run one research. ``run_id`` (the control run id) tags every span for the local trace timeline."""
        # P8-06: opt-in hard monetary cap. No-op by default; keeps the response schema.
        cost_rejection = self._cost_cap_rejection()
        if cost_rejection is not None:
            return cost_rejection
        learning = self.learning
        sources = self.settings.enabled_source_tools() if self.settings.research_mode == "live" else []
        self._learning_run = learning.before_run(submission.objective, sources) if learning else None
        orchestrator = self._build_orchestrator()
        orchestrator.step_gate = step_gate
        request = ResearchRequest(
            objective=submission.objective.strip(),
            metadata=dict(submission.metadata),
            attachments=list(submission.attachments),
        )
        from deep_research.scale.tracing import aspan, run_context

        with run_context(run_id):
            async with aspan("adr.run", **{"adr.mode": self.settings.research_mode, "adr.agentic": self.agentic,
                                            "adr.objective_chars": len(request.objective),
                                            "adr.attachments": [a.kind for a in request.attachments]}) as run_span:
                if submission.resume_session_id is not None and self.settings.resume_from_checkpoint:
                    state = await orchestrator.resume_research(submission.resume_session_id)
                else:
                    state = await orchestrator.start_research(request)
                run_span.set("adr.status", str(state.status))
                run_span.set("adr.iterations", int(getattr(state, "iteration", 0) or 0))
        report = state.metadata.get("report")
        if isinstance(report, dict):
            report["agent_mode"] = "llm_with_fallback" if self.agentic else "deterministic"
        if learning is not None and self._learning_run is not None:
            summary = await learning.after_run(
                self._learning_run, run_id=run_id or str(state.id), objective=request.objective,
                status=str(state.status), report=report if isinstance(report, dict) else None,
                runtime=state.metadata.get("runtime"), metadata=state.metadata, gateway=self._run_gateway,
                timeout_seconds=self.settings.agent_llm_timeout_seconds)
            state.metadata["learning"] = summary
            if isinstance(report, dict):
                report["learning"] = summary
        with self._cache_lock:
            self._states[state.id] = _CacheEntry(state.model_copy(deep=True), None, time.monotonic())
            while len(self._states) > self.max_sessions:
                oldest_session_id = next(iter(self._states))
                del self._states[oldest_session_id]
        # The orchestrator checkpoints each phase to PostgreSQL (wired in _build_orchestrator), so
        # the database is authoritative even when long-term memory is off; a restart can recover.
        return self._response(state)

    def _cost_cap_rejection(self) -> ResearchRunResponse | None:
        """Pre-reserve the worst-case cost and reject when it breaches the cap (P8-06).

        Returns a normal ``ResearchRunResponse`` with ``status="failed"`` so the
        public schema is unchanged (matching how orchestrator failures surface).
        ``cost_hard_cap_usd=0`` (default) makes this a no-op. Pricing is never
        fabricated: without a known model price there is nothing to reserve and
        enforcement is skipped, just as the advisory estimate stays ``unknown``.
        """
        cap = self.settings.cost_hard_cap_usd
        if cap <= 0 or not self.agentic:
            return None  # disabled, or a deterministic run that makes no billable model calls
        from deep_research.runtime.cost import CostBudget, CostBudgetExceeded, load_catalog

        budget = CostBudget(cap, catalog=load_catalog(self.settings.cost_catalog_path))
        model_ids = [
            model
            for model in (self.settings.openrouter_model, self.settings.openrouter_vision_model)
            if isinstance(model, str) and model.strip() and model != "auto"
        ]
        worst: float | None = None
        for model in model_ids:
            cost = budget.cost_for_tokens(self.settings.max_tokens_total, model)
            if cost is not None and (worst is None or cost > worst):
                worst = cost
        if worst is None:
            return None
        try:
            budget.reserve(worst, operation="research.submit")
        except CostBudgetExceeded as exc:
            return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="failed", error=exc.message)
        return None

    def _record_cache_event(self, outcome: str) -> None:
        """Instrument cache decisions with the existing P2-06 allowlisted label values."""
        try:
            self.metrics.increment("adr_cache_events_total", outcome=outcome)
        except Exception:  # metrics must never change lookup behaviour
            return

    def _authoritative_token(self, session_id: UUID) -> str | None:
        """Return the authoritative saved_at token, using the cheap repository hook when present."""
        hook = getattr(self.session_repository, "session_saved_at", None)
        if callable(hook):
            value = hook(session_id)
            return value if value is None else str(value)
        return self.session_repository.load_session(session_id).saved_at.isoformat()

    def get(self, session_id: UUID) -> ResearchRunResponse | None:
        """Read with bounded coherence: fresh + token-valid entries are served from cache.

        PostgreSQL remains authoritative. A stale token, expired TTL or cold cache
        triggers a full reload; database failures propagate (fail closed). The public
        API contract is unchanged.
        """
        now = time.monotonic()
        with self._cache_lock:
            entry = self._states.get(session_id)
        if entry is not None and (now - entry.inserted) < self._cache_ttl_seconds:
            try:
                token = self._authoritative_token(session_id)
            except Exception:
                self._record_cache_event("error")
                raise
            if entry.token is not None and token == entry.token:
                self._record_cache_event("hit")
                return self._response(entry.state)
            self._record_cache_event("miss")  # stale / invalidated
        else:
            self._record_cache_event("miss")  # cold / TTL expired

        try:
            snapshot = self.session_repository.load_session(session_id)
        except PersistenceNotFoundError:
            with self._cache_lock:
                self._states.pop(session_id, None)
            return None
        response = self._response(snapshot.state)
        with self._cache_lock:
            self._states[session_id] = _CacheEntry(
                snapshot.state.model_copy(deep=True), snapshot.saved_at.isoformat(), time.monotonic()
            )
            while len(self._states) > self.max_sessions:
                oldest_session_id = next(iter(self._states))
                del self._states[oldest_session_id]
        return response

    def _build_orchestrator(self) -> MasterResearchOrchestrator:
        import asyncio

        limits = self.settings.runtime_limits()
        self._model_limiter = asyncio.Semaphore(self.settings.agent_max_parallel_model_calls)
        if self.agentic:
            # LLM tool choice runs inside one research task: leave room for its decision window
            # plus search, page reads and synthesis so the harness does not cut it off.
            floor = self.settings.agent_decision_budget_seconds + 45.0
            if limits.max_tool_call_time_seconds < floor:
                limits = limits.model_copy(update={"max_tool_call_time_seconds": floor})
        cost_catalog = None
        if self.settings.cost_estimation_enabled:
            from deep_research.runtime.cost import load_catalog

            cost_catalog = load_catalog(self.settings.cost_catalog_path)
        harness = ExecutionHarness(
            limits,
            observer=InMemoryRuntimeObserver(max_events=1_000),
            metrics=self.metrics,
            cost_catalog=cost_catalog,
        )
        gateway = self._agent_gateway()
        sources = self.settings.enabled_source_tools() if self.settings.research_mode == "live" else []
        run = self._learning_run
        if run is not None:  # learned tool reliability: reorder, and skip tools that keep failing
            sources = [t for t in run.tool_order if t in sources]
        preamble = run.preamble if run is not None else ""
        planning_agent: PlanningAgent = DeterministicPlanningAgent(
            sources, self.settings.preferred_sources(),
            self.settings.saved_topic_list(), max_tasks=self.settings.agent_max_plan_tasks,
        )
        evaluation_agent: EvaluationAgent = DeterministicEvaluationAgent(
            max_iterations=limits.max_research_iterations,
        )
        if gateway is not None:
            from deep_research.core.agents.llm_agents import LlmEvaluationAgent, LlmPlanningAgent

            planning_agent = LlmPlanningAgent(
                gateway, max_tasks=self.settings.agent_max_plan_tasks,
                max_iterations=limits.max_research_iterations,
                timeout_seconds=self.settings.agent_llm_timeout_seconds,
                source_tools=sources, preferred=self.settings.preferred_sources(),
                saved_topics=self.settings.saved_topic_list(),
                style=self.settings.agent_plan_style,
                preamble=preamble,
            )
            evaluation_agent = LlmEvaluationAgent(
                gateway, max_iterations=limits.max_research_iterations,
                timeout_seconds=self.settings.agent_llm_timeout_seconds,
            )

        def charge_model_call(operation: str) -> None:
            harness.budget.before_call(OperationKind.MODEL, operation=operation)

        self._run_gateway, self._run_budget_hook = gateway, charge_model_call
        # The long-term memory (when enabled) wraps the repository to materialize report evidence
        # and index snapshots. PostgreSQL checkpointing is mandatory regardless of memory mode:
        # with memory off the orchestrator still receives the plain repository.
        memory = self.long_term_memory

        return MasterResearchOrchestrator(
            planning_agent=planning_agent,
            research_agent=self._wrap_research_agent(self._build_research_agent()),
            analysis_agent=self._analysis_agent(gateway, charge_model_call, preamble),
            evaluation_agent=evaluation_agent,
            report_agent=DeterministicReportAgent(
                verifier=ClaimVerifier(gateway, timeout_seconds=self.settings.agent_llm_timeout_seconds,
                                       budget_hook=charge_model_call if gateway is not None else None),
                live_verify=self.settings.live_citation_verification,
                live_verify_max_sources=self.settings.live_verify_max_sources,
                live_fetcher=WebFetchTool() if self.settings.live_citation_verification else None,
            ),
            max_iterations=limits.max_research_iterations,
            execution_harness=harness,
            session_repository=memory.repository if memory else self.session_repository,
            context_builder=ResearchContextBuilder(memory.memory) if memory else None,
            max_parallel_tasks=self.settings.agent_max_parallel_research_tasks,
            supervisor=(
                SafetySupervisor()
                if self.settings.agent_supervisor_enabled
                else None
            ),
        )

    def _wrap_research_agent(self, agent: ResearchAgent) -> ResearchAgent:
        learning, run = self.learning, self._learning_run
        return learning.wrap(agent, run) if learning is not None and run is not None else agent

    @property
    def session_repository(self) -> ResearchSessionRepository:
        """PostgreSQL session repository (always required; no in-memory or file fallback)."""
        if not self._session_repo_built:
            from deep_research.persistence.factory import build_session_repository

            self._session_repo = build_session_repository()
            self._session_repo_built = True
        # Built above on first access (and cached on later ones), so never None here.
        return cast(ResearchSessionRepository, self._session_repo)

    @property
    def learning(self) -> Any:
        """Lazily built self-improvement loop (``None`` when ``self_improvement`` is off)."""
        if self._learning is None and self.settings.self_improvement:
            from pathlib import Path

            from deep_research.learning import SelfImprovement

            self._learning = SelfImprovement(Path(self.settings.memory_dir) / "learning.db",
                                             top_k=self.settings.self_improvement_top_k,
                                             max_lessons=self.settings.self_improvement_max_lessons)
        return self._learning

    def _analysis_agent(self, gateway: Any, charge: Any, preamble: str = "") -> AnalysisAgent:
        """Live runs get source-grounded claims (LLM when configured, extractive otherwise)."""
        if self.settings.research_mode != "live":
            return DeterministicAnalysisAgent()
        from deep_research.core.agents.live_analysis_agent import LiveAnalysisAgent

        return LiveAnalysisAgent(gateway, timeout_seconds=self.settings.agent_llm_timeout_seconds,
                                 budget_hook=charge if gateway is not None else None, preamble=preamble)

    @property
    def long_term_memory(self) -> LongTermMemory | None:
        """Lazily built, cached long-term memory (``None`` when ``long_term_memory=off``)."""
        if not self._memory_built:
            self._memory = build_long_term_memory(self.settings.long_term_memory, self.settings.memory_dir)
            self._memory_built = True
        return self._memory

    def build_research_agent(self) -> ResearchAgent:
        """Public accessor used by the control API to re-run a single step.

        Ensure a limiter exists here too: the control re-run path does not call
        ``submit``/``_build_orchestrator``, which normally creates it (P2-05).
        """
        if self._model_limiter is None:
            import asyncio

            self._model_limiter = asyncio.Semaphore(self.settings.agent_max_parallel_model_calls)
        return self._build_research_agent()

    @property
    def agentic(self) -> bool:
        """True when LLM agents decide planning, evaluation and tool choice for this run."""
        if self.settings.research_mode != "live" or self.settings.agent_mode == "deterministic":
            return False
        key = self.settings.openrouter_api_key
        return bool(key and key.get_secret_value().strip())

    def _agent_gateway(self) -> ModelGateway | None:
        if not self.agentic:
            return None
        from deep_research.core.free_model_guard import ModelCapability

        return self._bounded_gateway(ModelCapability.TEXT_GENERATION)

    def _bounded_gateway(self, capability: Any) -> ModelGateway | None:
        """Build a provider gateway bounded by this run's shared model-call limiter (P2-05)."""
        from deep_research.core.provider_wiring import build_provider_gateway
        from deep_research.models.parallel import BoundedModelGateway

        gateway = build_provider_gateway(self.settings, capability=capability, metrics=self.metrics)
        if gateway is not None and self._model_limiter is not None:
            return BoundedModelGateway(gateway, limiter=self._model_limiter)
        return gateway

    def _build_research_agent(self) -> ResearchAgent:
        """Pick the research agent from ``settings.research_mode``.

        ``offline`` (default) keeps the deterministic, network-free agent.
        ``live`` uses real web search/fetch plus optional LLM synthesis via the
        free-model-guarded OpenRouter gateway (snippet summary when no key).
        """
        if self.settings.research_mode != "live":
            return DeterministicResearchAgent()
        from deep_research.core.agents.live_research_agent import LiveResearchAgent
        from deep_research.core.free_model_guard import ModelCapability
        from deep_research.tools.document_tool import DocumentReaderTool
        from deep_research.tools.image_tool import ImageAnalysisTool
        from deep_research.tools.pdf_tool import PdfReaderTool
        from deep_research.tools.web_page_tool import WebPageReaderTool
        from deep_research.tools.audio_transcription_tool import AudioTranscriptionTool
        from deep_research.tools.media_tool import MediaAnalysisTool
        from deep_research.tools.registry import build_source_tools
        from deep_research.tools.web_tools import WebFetchTool, WebSearchTool

        vision = self._bounded_gateway(ModelCapability.VISION)
        run = self._learning_run  # learned tool order/skips and identity preamble, when self-improvement is on
        sources = self.settings.enabled_source_tools()
        sources = [t for t in run.tool_order if t in sources] if run is not None else sources
        preamble = run.preamble if run is not None else ""

        return LiveResearchAgent(
            search_tool=WebSearchTool(
                provider=self.settings.search_provider,
                tavily_api_key=self.settings.tavily_api_key,
            ),
            fetch_tool=WebFetchTool(),
            gateway=self._bounded_gateway(ModelCapability.TEXT_GENERATION),
            max_results=self.settings.live_max_search_results,
            max_fetch=self.settings.live_max_fetch_pages,
            max_tokens=self.settings.max_tokens_per_call,
            media_tools={
                "pdf_reader": PdfReaderTool(vision_gateway=vision),
                "image_analyzer": ImageAnalysisTool(gateway=vision, use_settings=False),
                "document_parser": DocumentReaderTool(),
                "web_page_reader": WebPageReaderTool(WebFetchTool(max_chars=60_000)),
                "media_analyzer": MediaAnalysisTool(vision_gateway=vision),
                "audio_transcription": AudioTranscriptionTool(
                    gateway=self._bounded_gateway(ModelCapability.AUDIO_TRANSCRIPTION),
                ),
            },
            tool_gateway=self._run_gateway if self.settings.agent_tool_steps > 0 else None,
            tool_steps=self.settings.agent_tool_steps,
            max_searches=2,
            decision_budget_seconds=self.settings.agent_decision_budget_seconds,
            budget_hook=self._run_budget_hook,
            source_tools=build_source_tools(sources),
            blocked_domains=self.settings.blocked_domain_list(),
            preamble=preamble,
        )

    @staticmethod
    def _response(state: ResearchState) -> ResearchRunResponse:
        report = state.metadata.get("report")
        runtime = state.metadata.get("runtime")
        return ResearchRunResponse(
            session_id=state.id,
            request_id=state.request_id,
            status=state.status,
            error=state.error,
            report=_normalize_report(report) if isinstance(report, dict) else None,
            runtime=_normalize_runtime(runtime) if isinstance(runtime, dict) else None,
        )
