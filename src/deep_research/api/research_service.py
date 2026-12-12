"""Application service connecting the bounded orchestrator to product APIs."""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import math
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple, cast
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from deep_research.core.agents.analysis_agent import AnalysisAgent, DeterministicAnalysisAgent
from deep_research.demo.agent import DeterministicResearchAgent
from deep_research.core.agents.research_agent import ResearchAgent
from deep_research.core.agents.evaluation_agent import DeterministicEvaluationAgent, EvaluationAgent
from deep_research.core.agents.planning_agent import DeterministicPlanningAgent, PlanningAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent, ReportAgent
from deep_research.demo import DEMO_BANNER
from deep_research.demo.tools import DEMO_TOOL_IDS
from deep_research.verification.fact_check import ClaimVerifier
from deep_research.core.config import Settings
from deep_research.core.orchestration.master_research_orchestrator import (
    MasterResearchOrchestrator,
    ResumeNotAllowedError,
)
from deep_research.core.orchestration.step_gate import GateOutcome, StepGate
from deep_research.core.orchestration.supervisor import SafetySupervisor, researcher_permissions
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchAttachment, ResearchRequest
from deep_research.errors.base import ModelError
from deep_research.context.context_builder import ResearchContextBuilder
from deep_research.memory.factory import LongTermMemory, build_long_term_memory
from deep_research.models.model_gateway import ModelGateway
from deep_research.tools.web_tools import WebFetchTool
from deep_research.persistence.contracts import (
    PersistenceConflictError,
    PersistenceError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
    ResearchSessionRepository,
)
from deep_research.runtime.contracts import OperationKind, RuntimeControlError
from deep_research.runtime.token_ledger import TokenLedger, current_operation
from deep_research.runtime.harness import ExecutionHarness, InMemoryRuntimeObserver
from deep_research.security import find_sensitive_data_path

# P3-05: bounded staleness window for the process-local read cache.
_CACHE_TTL_SECONDS = 2.0


def _current_tenant_id() -> str | None:
    """Return the tenant id bound to this execution.

    ``None`` means a genuine legacy/self-hosted execution. A tenant-bound
    execution whose context was lost raises ``PermissionError`` instead of
    silently degrading to unscoped access (D1).
    """
    from deep_research.tenancy.context import require_tenant_id

    return require_tenant_id()


# Sentinel: an omitted session_repository means "real engine"; only an explicit None is cache-only.
_UNSET = object()
SessionRepositoryArg = ResearchSessionRepository | None | object


class _CacheOnlyRepository:
    """Explicit cache-only mode: no database, so every session lookup is a miss."""

    def session_saved_at(self, _session_id: UUID) -> None:
        return None

    def load_session(self, session_id: UUID) -> Any:
        from deep_research.persistence.contracts import PersistenceNotFoundError

        raise PersistenceNotFoundError(f"Research session not found: {session_id}", error_code="session_not_found")


class _CacheEntry(NamedTuple):
    state: ResearchState
    token: str | None  # authoritative saved_at; None = warmed by submit, not yet validated
    inserted: float
    tenant_id: str | None = None

    def __getattr__(self, name: str) -> Any:
        # Backward compatibility: existing callers read ResearchState fields from _states.
        return getattr(self.state, name)


@dataclass
class _RunContext:
    """All mutable state for one ``submit()`` call.

    Keeping this local to a submission (instead of on ``ResearchApplication``)
    prevents two concurrent runs from overwriting each other's gateway, budget
    hook, model limiter or learning run.
    """

    tenant_id: str | None = None
    learning_run: Any = None
    gateway: ModelGateway | None = None
    budget_hook: Callable[[str], None] | None = None
    limiter: Any = None  # asyncio.Semaphore bound to the running loop
    harness: Any = None  # ExecutionHarness for this run, used for token metering
    gateways: list[Any] = field(default_factory=list)  # provider gateways to close at run end
    rag_context_error: dict[str, str] | None = None  # advisory RAG failure (type only, never details)
    rag_context_info: dict[str, Any] | None = None  # which retrieval fed the run (labels/counts only)
    token_ledger: TokenLedger = field(default_factory=TokenLedger)  # Step 5: per-agent token counts
    llm_model: str | None = None
    llm_pricing: dict[str, str] | None = None
    llm_guarded: Any | None = None  # concrete-model, price-checked gateway (preflight)
    llm_gateway: ModelGateway | None = None  # bounded/budget-wrapped gateway used by the run
    llm_counter: list[int] = field(default_factory=list)  # logical LLM calls this run


# Per-run state lives in a ContextVar: concurrent submit() calls run in separate
# asyncio tasks with isolated contexts, and child tasks inherit the right one.
_RUN_CONTEXT: contextvars.ContextVar[_RunContext | None] = contextvars.ContextVar("adr_run_context", default=None)


def _current_run() -> _RunContext:
    """Return this task's run context.

    Direct builder calls (outside ``submit``) get a fresh detached context and
    never mutate the ContextVar, so no state leaks between runs or tests.
    """
    ctx = _RUN_CONTEXT.get()
    return ctx if ctx is not None else _RunContext()


def _rag_for_report_agent(tenant_id: str | None = None) -> Any | None:
    """Build the default grounded RAG service for report generation.

    `ADR_RAG_ENABLED` defaults to false, so no model or network call happens in
    the default path. Any unavailable backend degrades to no grounded context.
    A tenant-bound run passes its captured ``tenant_id`` so retrieval can never
    fall back to unscoped chunks.
    """
    try:
        from deep_research.rag.service import build_grounded_service

        if tenant_id is None:
            return build_grounded_service()
        return build_grounded_service(tenant_id=tenant_id)
    except PermissionError:
        raise  # a lost tenant context is an authorization failure, never "no RAG" (D1)
    except Exception:  # noqa: BLE001 - additive retrieval must never break a run
        return None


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
    "synthetic",
    "research_mode",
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


#: Strong, structured stored-data signals that a pre-H1 snapshot came from the
#: offline demo path. Free-text mentions are deliberately NOT in this list.
_DEMO_PLACEHOLDER_HOST = "example.com"
_OFFLINE_MODE_VALUES = frozenset({"offline", "offline_demo", "offline_deterministic", "demo"})
_TOOL_ID_FIELDS = frozenset(
    {
        "tool",
        "tool_id",
        "tool_name",
        "assigned_tool",
        "identifier",
        "tools",
        "tool_calls",
        "steps",
        "plan",
    }
)
_URL_FIELDS = frozenset(
    {
        "url",
        "source",
        "source_url",
        "link",
        "href",
        "citation_url",
        "citations",
        "sources",
        "sources_consulted",
        "references",
    }
)


def _string_leaves(node: Any, key: str = "") -> Iterator[tuple[str, str]]:
    """Yield ``(enclosing_field, value)`` for every string leaf in stored data.

    The enclosing field name is carried through lists so that string-list
    shapes (e.g. ``sources_consulted: ["https://example.com/..."]`` or
    ``tools: ["demo_web_search"]``) keep their structured context.
    """
    if isinstance(node, str):
        if key:
            yield key.casefold(), node
    elif isinstance(node, Mapping):
        for child_key, value in node.items():
            yield from _string_leaves(value, str(child_key))
    elif isinstance(node, (list, tuple, set)):
        for item in node:
            yield from _string_leaves(item, key)


def _is_demo_placeholder_url(value: str) -> bool:
    """True only when a URL/source field's HOST is exactly the demo placeholder."""
    candidate = value.strip()
    if not candidate:
        return False
    try:
        host = urlsplit(candidate).hostname
    except ValueError:
        return False
    if host is not None:
        return host.casefold() == _DEMO_PLACEHOLDER_HOST
    return candidate.casefold() == _DEMO_PLACEHOLDER_HOST


def _has_structured_demo_signal(report: Mapping[str, Any], state: ResearchState) -> bool:
    """Look only in typed fields: demo tool ids, URL hosts and stored modes.

    Titles, content and snippets are never scanned as evidence: a live report
    may legitimately mention example.com in prose.
    """
    leaves = list(_string_leaves(report))
    for key, value in leaves:
        if key in _TOOL_ID_FIELDS and value.strip().casefold() in DEMO_TOOL_IDS:
            return True
    for key, value in leaves:
        if key in _URL_FIELDS and _is_demo_placeholder_url(value):
            return True
    metadata = state.metadata if isinstance(state.metadata, dict) else {}
    mode_values: list[Any] = [metadata.get("mode"), metadata.get("research_mode")]
    mode_values.extend(value for key, value in leaves if key == "mode")
    return any(isinstance(value, str) and value.strip().casefold() in _OFFLINE_MODE_VALUES for value in mode_values)


def _snapshot_provenance(report: Mapping[str, Any], state: ResearchState) -> tuple[bool | None, str]:
    """Infer honesty fields for a stored report that predates H1 metadata.

    Explicit stored honesty fields are authoritative. Otherwise only strong,
    structured signals count: a known demo tool id, a citation/source URL whose
    host is exactly the demo placeholder, or a stored offline mode. A prose
    mention of "example.com" is never evidence. If the signals are absent or
    ambiguous the provenance is explicitly unknown -- never guessed live.
    """
    stored_synthetic = report.get("synthetic")
    stored_mode = report.get("research_mode")
    synthetic = stored_synthetic if isinstance(stored_synthetic, bool) else None
    mode = str(stored_mode).strip() if isinstance(stored_mode, str) and stored_mode.strip() else None

    if synthetic is not None and mode is not None:
        return synthetic, mode
    if synthetic is None and mode is not None:
        normalized = mode.casefold()
        if normalized in _OFFLINE_MODE_VALUES:
            return True, mode
        if normalized == "live":
            return False, mode
        return None, mode
    if synthetic is not None and mode is None:
        return synthetic, "offline" if synthetic else "live"

    # No explicit honesty metadata: infer only from structured stored evidence.
    if _has_structured_demo_signal(report, state):
        return True, "offline"
    return None, "unknown"


def _normalize_report(report: dict[str, Any]) -> dict[str, Any]:
    """Return report with canonical key order, preserving all original keys."""
    result = _ordered(report, _REPORT_KEY_ORDER)
    if isinstance(result.get("claims"), list):
        result["claims"] = _normalize_claims(result["claims"])
    # H1/M10: never assert "deterministic" for a report whose mode is unknown.
    # submit() writes the resolved mode explicitly.
    result.setdefault("agent_mode", "unknown")
    # A partial-report path can prepend "Partial report:" after the report
    # agent added the banner. Put the honesty banner back at the very top.
    if result.get("synthetic") is True and isinstance(result.get("content"), str):
        content = str(result["content"])
        banner = f"**{DEMO_BANNER}**"
        if banner in content and not content.startswith(banner):
            body = content.replace(banner, "", 1).strip()
            result["content"] = f"{banner}\n\n{body}" if body else banner
    return result


class ResearchSubmission(BaseModel):
    """Validated product request for one bounded research run."""

    # A-03: pydantic otherwise echoes the rejected input dict (which can hold
    # credential values) in ``str(ValidationError)``. The HTTP handler already
    # emits only loc/msg/type; this keeps raw exceptions equally non-leaking.
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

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
    def validate_metadata(cls, value: dict[str, str | int | float | bool | None]) -> dict[str, str | int | float | bool | None]:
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
    # H1: top-level honesty signals, mirroring the report metadata.
    synthetic: bool | None = None
    research_mode: str | None = None
    agent_mode: str | None = None


#: Approver signature: ``(kind, name, inputs) -> bool`` (sync or awaitable).
Approver = Callable[[str, str, dict[str, Any]], Any]


class HumanApprovalGate:
    """Opt-in human-approval ``StepGate`` for direct application submissions (A-08).

    Every gated step is offered to ``approver``. The callback may be synchronous or
    async and must return a truthy value to approve. With no callback the gate fails
    closed (denies), so opting in can never silently auto-approve a run. Explicit
    gates supplied to ``submit`` (e.g. the control API's ``ControlGate``) take
    precedence and never go through this class.
    """

    def __init__(self, approver: Approver | None = None, *, max_decisions: int = 1_000) -> None:
        if max_decisions < 1:
            raise ValueError("max_decisions must be at least 1")
        self.approver = approver
        self.max_decisions = max_decisions
        self.decisions: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def _remember(self, entry: dict[str, Any]) -> None:
        with self._lock:
            if len(self.decisions) >= self.max_decisions:
                self.decisions.pop(0)  # bounded audit of gate decisions
            self.decisions.append(entry)

    async def before(self, kind: str, name: str, inputs: dict[str, Any]) -> GateOutcome:
        safe_inputs = dict(inputs)
        approved = False
        if self.approver is not None:
            verdict = self.approver(kind, name, dict(safe_inputs))
            if inspect.isawaitable(verdict):
                verdict = await verdict
            approved = bool(verdict)
        self._remember({"kind": kind, "name": name, "approved": approved})
        return GateOutcome(approved=approved, inputs=safe_inputs)

    async def after(self, outcome: GateOutcome, *, ok: bool, output: Any = None, error: str | None = None) -> None:
        self._remember({"outcome_recorded": True, "approved": outcome.approved, "ok": ok, "error": error[:200] if error else None})


class ResearchApplication:
    """Application boundary for submitting and reading runs with persistent session storage."""

    def __init__(
        self,
        settings: Settings,
        max_sessions: int = 100,
        *,
        step_gate: StepGate | None = None,
        approval_callback: Approver | None = None,
        session_repository: SessionRepositoryArg = _UNSET,
    ) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be at least 1")
        self.settings = settings
        self.max_sessions = max_sessions
        # A-08: optional application-level gate/approver. Both default to None so the
        # offline/demo path is identical to the pre-fix behaviour.
        self._injected_step_gate = step_gate
        self._approval_callback = approval_callback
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
        self._session_repo_explicit = session_repository is not _UNSET
        if self._session_repo_explicit:
            self._session_repo = (
                cast(ResearchSessionRepository, _CacheOnlyRepository())
                if session_repository is None
                else cast(ResearchSessionRepository, session_repository)
            )
            self._session_repo_built = True
        self._model_limiter: Any = None  # asyncio.Semaphore, created per run (avoids cross-loop binding)
        from deep_research.observability.metrics import build_metrics
        from deep_research.scale.config import ScaleSettings

        self.metrics = build_metrics(ScaleSettings())

    async def submit(  # noqa: C901 - single bounded orchestration path
        self, submission: ResearchSubmission, *, step_gate: StepGate | None = None, run_id: str | None = None
    ) -> ResearchRunResponse:
        """Run one research. ``run_id`` (the control run id) tags every span for the local trace timeline."""
        # P8-06: opt-in hard monetary cap. No-op by default; keeps the response schema.
        cost_rejection = self._cost_cap_rejection()
        if cost_rejection is not None:
            return cost_rejection
        ctx = _RunContext()
        run_token = _RUN_CONTEXT.set(ctx)
        try:
            # Capture the authenticated tenant once. Every RAG/cache operation in
            # this run uses this value, so an execution that loses its context
            # mid-run can never fall back to unscoped access (D1).
            ctx.tenant_id = _current_tenant_id()
            # Phase 2: resolve and price-check the free model before any work.
            # A refusal here starts no run and spends no model calls.
            try:
                await self._preflight_llm_policy(ctx)
            except ModelError as exc:
                return self._rejected_response(submission, exc)
            learning = self.learning
            sources = self.settings.enabled_source_tools() if self.settings.research_mode == "live" else []
            ctx.learning_run = learning.before_run(submission.objective, sources) if learning else None
            orchestrator = self._build_orchestrator()
            try:
                from deep_research.rag.config import RagSettings
                from deep_research.rag.service import build_grounded_service

                rag_settings = RagSettings()
                if rag_settings.enabled and rag_settings.research_context:
                    service = build_grounded_service(rag_settings, tenant_id=ctx.tenant_id)
                    if service is not None:
                        lines: list[str] = []
                        used = 0
                        for hit in service.search(submission.objective):
                            text = f"[prior run {hit.chunk.run_id}] {hit.chunk.text} (advisory, not evidence)"
                            if used + len(text) > rag_settings.max_context_chars:
                                break
                            lines.append(text)
                            used += len(text)
                        orchestrator.prior_work = lines
                        # Step 4: say which retrieval fed the run (labels and counts only).
                        ctx.rag_context_info = {
                            "retrieval": str(getattr(service, "label", "unknown")),
                            "kg": bool(getattr(rag_settings, "kg", False)),
                            "advisory_hits": len(lines),
                        }
            except PermissionError:
                raise  # lost tenant context: fail closed (D1), never an unscoped fallback
            except Exception as exc:  # noqa: BLE001 - advisory context must never fail a run
                orchestrator.prior_work = []
                # Only the exception type is kept: no URL, driver text or chunk content (S-07).
                ctx.rag_context_error = {"error_type": type(exc).__name__}
            # A-08: an explicit gate (control API) always wins; otherwise use the
            # injected application gate or the opt-in human gate from settings.
            orchestrator.step_gate = self._effective_step_gate(step_gate)
            request = ResearchRequest(
                objective=submission.objective.strip(),
                metadata=dict(submission.metadata),
                attachments=list(submission.attachments),
            )
            from deep_research.scale.tracing import aspan, run_context

            with run_context(run_id):
                async with aspan(
                    "adr.run",
                    **{
                        "adr.mode": self.settings.research_mode,
                        "adr.agentic": self.agentic,
                        "adr.objective_chars": len(request.objective),
                        "adr.attachments": [a.kind for a in request.attachments],
                    },
                ) as run_span:
                    state = await self._resume_or_start(orchestrator, submission, request)
                    run_span.set("adr.status", str(state.status))
                    run_span.set("adr.iterations", int(getattr(state, "iteration", 0) or 0))
            report = state.metadata.get("report")
            if isinstance(report, dict):
                # H1/M10: report the mode that actually ran, not a hard-coded label.
                report["agent_mode"] = self.resolved_agent_mode
                report["research_mode"] = self.settings.research_mode
                if ctx.rag_context_error is not None:
                    report["rag_context_error"] = dict(ctx.rag_context_error)
                if ctx.rag_context_info is not None:
                    report["rag_context"] = dict(ctx.rag_context_info)
                token_usage = self._token_usage_report(ctx, str(run_id or state.id))
                if token_usage is not None:
                    report["token_usage"] = token_usage
                report["synthetic"] = bool(report.get("synthetic", self.settings.research_mode != "live"))
                # Phase 2: model/call accounting and the offline synthetic label.
                calls = len(ctx.llm_counter)
                report["llm_model"] = ctx.llm_model
                report["llm_model_id"] = ctx.llm_model
                report["llm_calls"] = calls
                report["llm_calls_limit"] = self.settings.llm_max_calls_per_run
                report["llm_budget"] = {
                    "limit": self.settings.llm_max_calls_per_run,
                    "calls": calls,
                    "exhausted": calls >= self.settings.llm_max_calls_per_run,
                }
                report["model_selection"] = (
                    "live_catalog" if (self.settings.llm_model or self.settings.openrouter_model) in ("", "auto") else "configured"
                )
                if ctx.llm_pricing is not None:
                    report["llm_pricing"] = dict(ctx.llm_pricing)
                if self.settings.research_mode != "live":
                    label = f"SYNTHETIC — not about {submission.objective.strip()}"
                    report["synthetic_label"] = label
                    report["run_metadata"] = {
                        "synthetic": True,
                        "research_mode": "offline",
                        "synthetic_label": label,
                        "fixture": "demo_synthetic",
                    }
                    metadata = report.get("metadata")
                    if isinstance(metadata, dict):
                        metadata["synthetic_label"] = label
                state.metadata["llm_model"] = ctx.llm_model
                state.metadata["llm_model_id"] = ctx.llm_model
                state.metadata["llm_calls"] = calls
                state.metadata["llm_budget"] = report["llm_budget"]
                state.metadata["model_selection"] = report["model_selection"]
            if isinstance(report, dict):
                # Opt-in: index the finished report so the next run can reuse it
                # as advisory prior work. Retrieval never changes this report.
                try:
                    from deep_research.rag.config import RagSettings
                    from deep_research.rag.service import build_grounded_service

                    rag_settings = RagSettings()
                    if rag_settings.enabled and rag_settings.auto_index:
                        service = build_grounded_service(rag_settings, tenant_id=ctx.tenant_id)
                        if service is not None:
                            service.index_report(str(run_id or state.id), report, title=request.objective)
                except PermissionError:
                    raise  # lost tenant context: fail closed (D1)
                except Exception as exc:  # noqa: BLE001 - optional index must never fail a report
                    report["rag_index_error"] = {"error_type": type(exc).__name__}
            if learning is not None and ctx.learning_run is not None:
                summary = await learning.after_run(
                    ctx.learning_run,
                    run_id=run_id or str(state.id),
                    objective=request.objective,
                    status=str(state.status),
                    report=report if isinstance(report, dict) else None,
                    runtime=state.metadata.get("runtime"),
                    metadata=state.metadata,
                    gateway=ctx.gateway,
                    timeout_seconds=self.settings.agent_llm_timeout_seconds,
                )
                state.metadata["learning"] = summary
                if isinstance(report, dict):
                    report["learning"] = summary
            # Phase checkpoints happen before submit() adds the resolved honesty
            # labels above. Persist the final snapshot so a later lookup sees the
            # same agent_mode/research_mode/synthetic values as this response.
            self._persist_final_labels(orchestrator)
            with self._cache_lock:
                # Re-insert so a hit/refresh moves the entry to the tail:
                # dict preserves insertion order, making eviction LRU, not FIFO.
                self._states.pop(state.id, None)
                self._states[state.id] = _CacheEntry(state.model_copy(deep=True), None, time.monotonic(), ctx.tenant_id)
                while len(self._states) > self.max_sessions:
                    oldest_session_id = next(iter(self._states))
                    del self._states[oldest_session_id]
            # The orchestrator checkpoints each phase to PostgreSQL (wired in _build_orchestrator), so
            # the database is authoritative even when long-term memory is off; a restart can recover.
            return self._response(state)
        finally:
            # Per-run provider clients must not outlive the run (otherwise pools accumulate).
            for gateway in ctx.gateways:
                aclose = getattr(gateway, "aclose", None)
                if callable(aclose):
                    try:
                        await aclose()
                    except Exception:  # cleanup must never change the run result
                        pass
            _RUN_CONTEXT.reset(run_token)

    def _verified_session_owner(self, session_id: UUID) -> str | None:
        """Return the persisted owner, or fail closed when it cannot be verified.

        A repository without the ownership hook is treated exactly like a
        foreign/NULL owner under an active tenant: access is denied (D2/R1).
        """
        owner_check = getattr(self.session_repository, "session_tenant_id", None)
        if not callable(owner_check):
            raise PermissionError("cross-tenant session access denied")
        owner = owner_check(session_id)
        return None if owner is None else str(owner)

    def _assert_resume_ownership(self, session_id: UUID) -> None:
        """Fail closed when resuming a session owned by another tenant (F-04)."""
        tenant_id = _current_tenant_id()
        if tenant_id is None:
            return
        if self._verified_session_owner(session_id) != tenant_id:
            # Missing, legacy/NULL-owner and foreign sessions all fail closed
            # before the orchestrator can load or overwrite them.
            raise PermissionError("cross-tenant session access denied")

    async def _resume_or_start(
        self, orchestrator: MasterResearchOrchestrator, submission: ResearchSubmission, request: ResearchRequest
    ) -> ResearchState:
        """Normalize resume failures to typed client errors; never to a database outage."""
        if submission.resume_session_id is None or not self.settings.resume_from_checkpoint:
            return await orchestrator.start_research(request)
        self._assert_resume_ownership(submission.resume_session_id)
        try:
            return await orchestrator.resume_research(submission.resume_session_id)
        except ResumeNotAllowedError as exc:
            # A terminal/inconsistent checkpoint is a 409, not an outage.
            raise ResumeNotAllowedError("requested checkpoint cannot be resumed", error_code="resume_not_allowed") from exc
        except PersistenceNotFoundError as exc:
            # An unknown resume session is a 404.
            raise PersistenceNotFoundError("resume session not found", error_code="session_not_found") from exc
        except PersistenceConflictError as exc:
            raise PersistenceConflictError("resume conflicts with persisted research state", error_code="persistence_conflict") from exc
        except PersistenceSchemaError as exc:
            raise PersistenceSchemaError("resume checkpoint has an incompatible schema", error_code="persistence_schema") from exc

    def _effective_step_gate(self, explicit: StepGate | None) -> StepGate | None:
        """Resolve the gate for one submission without changing default behaviour.

        Precedence: an explicit per-call gate (control API) > an injected application
        gate > the opt-in human gate > ``None`` (legacy/offline path). The setting is
        off by default, so ordinary submissions stay ungated.
        """
        if explicit is not None:
            return explicit
        if self._injected_step_gate is not None:
            return self._injected_step_gate
        if not self.settings.agent_human_approval_enabled:
            return None
        return HumanApprovalGate(self._approval_callback)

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

    def _deny_tenant_access(self, detail: str) -> None:
        self._record_cache_event("denied")
        raise PermissionError(detail)

    def _assert_visible_to_tenant(self, session_id: UUID, entry: _CacheEntry | None, tenant_id: str | None) -> None:
        """Reject NULL/legacy or foreign cache entries and re-verify the owner (D2)."""
        if entry is None or tenant_id is None:
            return
        if entry.tenant_id != tenant_id:
            self._deny_tenant_access("cross-tenant cache access denied")
        # Ownership is re-verified against PostgreSQL on every cache read.
        if self._verified_session_owner(session_id) != tenant_id:
            self._deny_tenant_access("cross-tenant cache access denied")

    def _assert_session_owner(self, session_id: UUID, tenant_id: str | None) -> None:
        if tenant_id is not None and self._verified_session_owner(session_id) != tenant_id:
            self._deny_tenant_access("cross-tenant session access denied")

    def get(self, session_id: UUID) -> ResearchRunResponse | None:
        """Read with bounded coherence: fresh + token-valid entries are served from cache.

        PostgreSQL remains authoritative. A stale token, expired TTL or cold cache
        triggers a full reload; database failures propagate (fail closed). The public
        API contract is unchanged. A tenant-bound caller can only ever read entries
        and rows owned by its own tenant: NULL/legacy owners and entries written by
        another tenant are denied (D2).
        """
        now = time.monotonic()
        tenant_id = _current_tenant_id()
        with self._cache_lock:
            entry = self._states.get(session_id)
        self._assert_visible_to_tenant(session_id, entry, tenant_id)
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

        # Checked before loading so an unknown id and a foreign id are
        # indistinguishable (both 403), preserving tenant-enumeration resistance.
        self._assert_session_owner(session_id, tenant_id)

        try:
            snapshot = self.session_repository.load_session(session_id)
        except PersistenceNotFoundError:
            with self._cache_lock:
                self._states.pop(session_id, None)
            return None
        # The repository also checks ownership in the same statement as the
        # payload read; this guards simpler repository implementations.
        self._assert_session_owner(session_id, tenant_id)
        response = self._response(snapshot.state)
        with self._cache_lock:
            self._states.pop(session_id, None)  # refresh recency before eviction
            self._states[session_id] = _CacheEntry(
                snapshot.state.model_copy(deep=True), snapshot.saved_at.isoformat(), time.monotonic(), tenant_id
            )
            while len(self._states) > self.max_sessions:
                oldest_session_id = next(iter(self._states))
                del self._states[oldest_session_id]
        return response

    def _new_harness(self, limits: Any) -> ExecutionHarness:
        """Build this run's harness, including an optional cost catalog."""

        cost_catalog = None
        if self.settings.cost_estimation_enabled:
            from deep_research.runtime.cost import load_catalog

            cost_catalog = load_catalog(self.settings.cost_catalog_path)
        return ExecutionHarness(
            limits,
            observer=InMemoryRuntimeObserver(max_events=1_000),
            metrics=self.metrics,
            cost_catalog=cost_catalog,
        )

    async def _select_free_model(self, catalog: Any, policy: Any) -> tuple[str, Any]:
        """Pick a currently-zero-priced ``:free`` model, skipping recently-paid ones."""
        from deep_research.models.openrouter_catalog import AUTO_MODEL_ID

        configured = (self.settings.llm_model or "").strip() or self.settings.openrouter_model
        if configured in ("", AUTO_MODEL_ID):
            candidates = await catalog.ranked("text")
            if not candidates:
                raise ModelError("No free OpenRouter models with zero pricing", error_code="no_free_models")
            last_error: ModelError | None = None
            for candidate in candidates[:10]:
                try:
                    pricing = await policy.assert_zero_price(candidate)
                    return candidate, pricing
                except ModelError as exc:
                    last_error = exc
            raise last_error or ModelError("No free OpenRouter models with zero pricing", error_code="no_free_models")
        pricing = await policy.assert_zero_price(configured)
        return configured, pricing

    async def _preflight_llm_policy(self, ctx: _RunContext) -> None:
        """Resolve the free model and verify 0/0 pricing before any run work.

        Fail-closed: a missing policy, a non-``:free`` id, a model absent from
        the live catalogue or any non-zero price raises ``ModelError`` and the
        caller returns a rejected response without starting the run.
        """
        if not self.agentic or self.settings.research_mode != "live":
            return
        settings = self.settings
        if settings.openrouter_api_key is None:
            return
        from deep_research.core.free_model_guard import FreeModelGuard, ModelCapability
        from deep_research.core.provider_wiring import _shared_catalog
        from deep_research.models.guarded_gateway import GuardedModelGateway
        from deep_research.models.openrouter_pricing import OpenRouterPricingPolicy
        from deep_research.models.providers.openrouter_gateway import OpenRouterModelGateway

        policy = OpenRouterPricingPolicy(
            api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
            timeout=15.0,
            cache_ttl_seconds=300.0,
        )
        try:
            catalog = _shared_catalog(settings, metrics=self.metrics)
            # Force the live catalogue: a cached zero price must not let a
            # changed/non-zero price through (fail closed).
            await policy.pricing(force=True)
            model_id, pricing = await self._select_free_model(catalog, policy)
            raw_gateway = OpenRouterModelGateway(
                api_key=settings.openrouter_api_key,
                model=model_id,
                base_url=settings.openrouter_base_url,
                catalog=catalog,
                pricing_policy=policy,
                kind="text",
            )
            ctx.llm_guarded = GuardedModelGateway(
                raw_gateway,
                model_id=model_id,
                provider="openrouter",
                capability=ModelCapability.TEXT_GENERATION,
                guard=FreeModelGuard(pricing_policy=policy),
                metrics=self.metrics,
            )
            ctx.llm_model = model_id
            ctx.llm_pricing = {"prompt": pricing.prompt or "0", "completion": pricing.completion or "0"}
        except Exception:
            await policy.aclose()
            raise

    @staticmethod
    def _rejected_response(submission: ResearchSubmission, exc: BaseException) -> ResearchRunResponse:
        """A refused run: terminal failure, no report, no model calls."""
        return ResearchRunResponse(
            session_id=uuid4(),
            request_id=uuid4(),
            status="failed",
            error=f"{type(exc).__name__}: {str(exc)[:500]}",
            report={"error_code": getattr(exc, "error_code", None)},
        )

    def _wrap_run_gateway(self, inner: ModelGateway) -> ModelGateway:
        """Add the per-run limiter, metering and LLM call budget to a run gateway."""
        ctx = _current_run()
        limiter = ctx.limiter if ctx.limiter is not None else self._model_limiter
        if limiter is None:
            limiter = self._model_limiter = asyncio.Semaphore(self.settings.agent_max_parallel_model_calls)
        from deep_research.models.call_budget import CallBudgetModelGateway
        from deep_research.models.metered_gateway import MeteredModelGateway
        from deep_research.models.parallel import BoundedModelGateway

        # The budget is the innermost layer: callers still see the bounded
        # (and, with a harness, metered) gateway type while every provider call
        # is charged against the per-run LLM cap.
        budgeted: ModelGateway = CallBudgetModelGateway(
            inner,
            max_calls=self.settings.llm_max_calls_per_run,
            counter=ctx.llm_counter,
        )
        bounded: ModelGateway = BoundedModelGateway(budgeted, limiter=limiter)
        if ctx.harness is not None:
            bounded = MeteredModelGateway(
                bounded,
                lambda tokens: self._record_run_tokens(ctx, tokens),
                record_usage=lambda model_id, usage: ctx.token_ledger.record(current_operation(), model_id, usage),
            )
        ctx.llm_gateway = bounded
        ctx.gateways.append(bounded)
        return bounded

    def _build_orchestrator(self) -> MasterResearchOrchestrator:
        ctx = _current_run()
        limits = self.settings.runtime_limits()
        ctx.limiter = asyncio.Semaphore(self.settings.agent_max_parallel_model_calls)
        if self.agentic:
            # LLM tool choice runs inside one research task: leave room for its decision window
            # plus search, page reads and synthesis so the harness does not cut it off.
            floor = self.settings.agent_decision_budget_seconds + 45.0
            if limits.max_tool_call_time_seconds < floor:
                limits = limits.model_copy(update={"max_tool_call_time_seconds": floor})
        harness = self._new_harness(limits)

        def charge_model_call(operation: str) -> None:
            harness.budget.before_call(OperationKind.MODEL, operation=operation)
            self._check_run_spend(ctx, operation)

        # The harness must be visible in the run context BEFORE the gateway is
        # built: _bounded_gateway() only wraps a gateway with MeteredModelGateway
        # when ctx.harness is already set. Otherwise the main planning/evaluation/
        # analysis/verification path is charged by call count but not by tokens.
        ctx.harness, ctx.gateway, ctx.budget_hook = harness, None, charge_model_call
        gateway = self._agent_gateway()
        ctx.gateway = gateway
        sources = self.settings.enabled_source_tools() if self.settings.research_mode == "live" else []
        run = ctx.learning_run
        if run is not None:  # learned tool reliability: reorder, and skip tools that keep failing
            sources = [t for t in run.tool_order if t in sources]
        preamble = run.preamble if run is not None else ""
        planning_agent: PlanningAgent = DeterministicPlanningAgent(
            sources,
            self.settings.preferred_sources(),
            self.settings.saved_topic_list(),
            max_tasks=self.settings.agent_max_plan_tasks,
            web_tool="web_search" if self.settings.research_mode == "live" else "demo_web_search",
        )
        evaluation_agent: EvaluationAgent = DeterministicEvaluationAgent(
            max_iterations=limits.max_research_iterations,
        )
        if gateway is not None:
            from deep_research.core.agents.llm_agents import LlmEvaluationAgent, LlmPlanningAgent

            planning_agent = LlmPlanningAgent(
                gateway,
                max_tasks=self.settings.agent_max_plan_tasks,
                max_iterations=limits.max_research_iterations,
                timeout_seconds=self.settings.agent_llm_timeout_seconds,
                source_tools=sources,
                preferred=self.settings.preferred_sources(),
                saved_topics=self.settings.saved_topic_list(),
                style=self.settings.agent_plan_style,
                preamble=preamble,
                budget_hook=charge_model_call,
                refine_queries=self.settings.research_mode == "live",
            )
            evaluation_agent = LlmEvaluationAgent(
                gateway,
                max_iterations=limits.max_research_iterations,
                timeout_seconds=self.settings.agent_llm_timeout_seconds,
                budget_hook=charge_model_call,
            )
        # The long-term memory (when enabled) wraps the repository to materialize report evidence
        # and index snapshots. PostgreSQL checkpointing is mandatory regardless of memory mode:
        # with memory off the orchestrator still receives the plain repository.
        memory = self.long_term_memory
        # Prefer the tenant captured by submit(); a direct builder call resolves
        # the ambient binding (and fails closed when it is bound but missing).
        rag_tenant_id = ctx.tenant_id if ctx.tenant_id is not None else _current_tenant_id()

        return MasterResearchOrchestrator(
            planning_agent=planning_agent,
            research_agent=self._wrap_research_agent(self._build_research_agent()),
            analysis_agent=self._analysis_agent(gateway, charge_model_call, preamble),
            evaluation_agent=evaluation_agent,
            report_agent=self._report_agent(gateway, charge_model_call)(
                # Reuse the run's guarded/metered gateway for live claim judging.
                # ClaimVerifier catches provider errors/timeouts and H5 keeps every
                # heuristic fallback advisory and unverified.
                verifier=self._claim_verifier(gateway, charge_model_call),
                live_verify=self.settings.live_citation_verification,
                live_verify_max_sources=self.settings.live_verify_max_sources,
                live_fetcher=WebFetchTool() if self.settings.live_citation_verification else None,
                synthetic=self.settings.research_mode != "live",
                rag=_rag_for_report_agent(rag_tenant_id),
            ),
            max_iterations=limits.max_research_iterations,
            live_mode=self.settings.research_mode == "live",
            execution_harness=harness,
            session_repository=memory.repository if memory else self.session_repository,
            context_builder=ResearchContextBuilder(memory.memory) if memory else None,
            max_parallel_tasks=self.settings.agent_max_parallel_research_tasks,
            adaptive_extra_iterations=self.settings.agent_adaptive_extra_iterations,
            supervisor=(
                # A-08: explicit finite researcher allowlist, never the "*" wildcard.
                SafetySupervisor(permissions=researcher_permissions()) if self.settings.agent_supervisor_enabled else None
            ),
        )

    def _wrap_research_agent(self, agent: ResearchAgent) -> ResearchAgent:
        learning, run = self.learning, _current_run().learning_run
        return learning.wrap(agent, run) if learning is not None and run is not None else agent

    def _uses_ephemeral_repository(self) -> bool:
        """A-12: only an explicit opt-in on a deterministic offline run selects memory storage.

        PostgreSQL remains mandatory otherwise; requesting the ephemeral backend for a
        live/agentic run is rejected rather than silently falling back to either backend.
        """
        if not self.settings.ephemeral_session_repository:
            return False
        if self.settings.research_mode != "offline" or self.agentic:
            from deep_research.persistence.sqlalchemy_repository import DatabaseConfigurationError

            raise DatabaseConfigurationError(
                "ephemeral_session_repository is only supported for deterministic offline runs",
                error_code="ephemeral_repository_not_allowed",
            )
        return True

    @property
    def session_repository(self) -> ResearchSessionRepository:
        """Session repository: PostgreSQL by default (no silent fallback).

        The in-memory backend is selected only when the named
        ``ephemeral_session_repository`` setting is opted into on an offline run.
        """
        if not self._session_repo_built:
            if self._uses_ephemeral_repository():
                from deep_research.persistence.factory import build_ephemeral_session_repository

                self._session_repo = build_ephemeral_session_repository()
            else:
                from deep_research.persistence.factory import build_session_repository

                self._session_repo = build_session_repository()
            self._session_repo_built = True
        # Built above on first access (and cached on later ones), so never None here.
        return cast(ResearchSessionRepository, self._session_repo)

    def ping_database(self) -> None:
        """Readiness probe: ping PostgreSQL only for a real-engine app.

        An explicitly injected repository (including cache-only mode) is not a
        database dependency, so /ready must not try to reach a database for it.
        """
        if self._session_repo_explicit:
            return
        ping = getattr(self.session_repository, "ping", None)
        if callable(ping):
            ping()

    @property
    def learning(self) -> Any:
        """Lazily built self-improvement loop (``None`` when ``self_improvement`` is off)."""
        if self._learning is None and self.settings.self_improvement:
            from pathlib import Path

            from deep_research.learning import SelfImprovement

            self._learning = SelfImprovement(
                Path(self.settings.memory_dir) / "learning.db",
                top_k=self.settings.self_improvement_top_k,
                max_lessons=self.settings.self_improvement_max_lessons,
            )
        return self._learning

    def _report_agent(self, gateway: Any, charge: Any) -> Callable[..., ReportAgent]:
        """Step 3: the LLM report agent when a gateway exists, else the deterministic one.

        Returned as a factory so both receive the same verification/RAG arguments.
        """
        if gateway is None:
            return DeterministicReportAgent
        from functools import partial

        from deep_research.core.agents.llm_report_agent import LlmReportAgent

        return partial(LlmReportAgent, gateway, timeout_seconds=self.settings.agent_llm_timeout_seconds, budget_hook=charge)

    def _claim_verifier(self, gateway: Any, budget_hook: Any) -> ClaimVerifier:
        """Reuse the guarded live run gateway; offline verification stays heuristic-only."""
        judge = gateway if self.settings.research_mode == "live" else None
        return ClaimVerifier(
            judge,
            timeout_seconds=min(self.settings.agent_llm_timeout_seconds, 8.0),
            budget_hook=budget_hook if judge is not None else None,
        )

    def _analysis_agent(self, gateway: Any, charge: Any, preamble: str = "") -> AnalysisAgent:
        """Live runs get source-grounded claims (LLM when configured, extractive otherwise)."""
        if self.settings.research_mode != "live":
            return DeterministicAnalysisAgent()
        from deep_research.core.agents.live_analysis_agent import LiveAnalysisAgent

        return LiveAnalysisAgent(
            gateway,
            timeout_seconds=self.settings.agent_llm_timeout_seconds,
            budget_hook=charge if gateway is not None else None,
            preamble=preamble,
        )

    @property
    def long_term_memory(self) -> LongTermMemory | None:
        """Lazily built, cached long-term memory (``None`` when ``long_term_memory=off``)."""
        if not self._memory_built:
            self._memory = build_long_term_memory(self.settings.long_term_memory, self.settings.memory_dir)
            self._memory_built = True
        return self._memory

    def build_research_agent(self) -> ResearchAgent:
        """Public accessor used by the control API to re-run a single step.

        Ensure a limiter and harness exist here too: the control re-run path does
        not call ``submit``/``_build_orchestrator``, which normally create them
        (P2-05). Without a harness, ``_bounded_gateway`` silently skips token
        metering for the re-run's gateways.
        """
        ctx = _current_run()
        if ctx.harness is None:
            harness = self._new_harness(self.settings.runtime_limits())

            def charge(operation: str) -> None:
                harness.budget.before_call(OperationKind.MODEL, operation=operation)
                self._check_run_spend(ctx, operation)

            ctx.harness, ctx.budget_hook = harness, charge
        if self._model_limiter is None:
            self._model_limiter = asyncio.Semaphore(self.settings.agent_max_parallel_model_calls)
        ctx.limiter = self._model_limiter
        return self._build_research_agent()

    @property
    def resolved_agent_mode(self) -> str:
        """M10: the agent policy actually used by a run (not the raw setting).

        ``llm_with_fallback`` only when LLM planning/evaluation/tool choice is
        active; otherwise deterministic. Offline runs are always deterministic.
        """
        return "llm_with_fallback" if self.agentic else "deterministic"

    @property
    def agentic(self) -> bool:
        """True when LLM agents decide planning, evaluation and tool choice for this run."""
        if self.settings.research_mode != "live" or self.settings.agent_mode == "deterministic":
            return False
        # Step 3 / F-10: any configured text provider enables the LLM agents, not only
        # OpenRouter. Paid native providers additionally require the explicit
        # ``DEEP_RESEARCH_AGENT_MODE=llm`` so a stray key can never start paid calls.
        from deep_research.core.provider_wiring import PAID_TEXT_PROVIDERS, text_provider_name

        provider = text_provider_name(self.settings)
        if provider is None:
            return False
        return provider not in PAID_TEXT_PROVIDERS or self.settings.agent_mode == "llm"

    def _agent_gateway(self) -> ModelGateway | None:
        if not self.agentic:
            return None
        from deep_research.core.free_model_guard import ModelCapability

        return self._bounded_gateway(ModelCapability.TEXT_GENERATION)

    @staticmethod
    def _collect_closables(gateway: Any, seen: set[int] | None = None) -> list[Any]:
        """Find owned HTTP clients through gateway wrapper chains."""
        seen = seen if seen is not None else set()
        found: list[Any] = []
        if gateway is None or id(gateway) in seen:
            return found
        seen.add(id(gateway))
        aclose = getattr(gateway, "aclose", None)
        if callable(aclose):
            found.append(gateway)
        for attr in ("inner", "_inner"):
            found.extend(ResearchApplication._collect_closables(getattr(gateway, attr, None), seen))
        return found

    def _bounded_gateway(self, capability: Any) -> ModelGateway | None:
        """Build a provider gateway bounded by this run's shared model-call limiter (P2-05)."""
        from deep_research.core.provider_wiring import build_provider_gateway
        from deep_research.core.free_model_guard import ModelCapability
        from deep_research.models.call_budget import CallBudgetModelGateway
        from deep_research.models.metered_gateway import MeteredModelGateway
        from deep_research.models.parallel import BoundedModelGateway

        ctx = _current_run()
        if capability == ModelCapability.TEXT_GENERATION:
            # Reuse the preflighted, price-checked gateway so planning/evaluation/
            # research/report all share one budget and one concrete model.
            if ctx.llm_gateway is not None:
                return ctx.llm_gateway
            if ctx.llm_guarded is not None:
                return self._wrap_run_gateway(ctx.llm_guarded)
        gateway = build_provider_gateway(self.settings, capability=capability, metrics=self.metrics)
        if gateway is None:
            return None
        limiter = ctx.limiter if ctx.limiter is not None else self._model_limiter
        if limiter is None:
            # Direct builder call (control re-run path): create a lazily shared limiter.
            limiter = self._model_limiter = asyncio.Semaphore(self.settings.agent_max_parallel_model_calls)
        inner: ModelGateway = gateway
        if capability == ModelCapability.TEXT_GENERATION:
            # Charge inside the limiter/meter so callers keep the established
            # bounded/metered gateway contract while the cap still applies.
            inner = CallBudgetModelGateway(
                inner,
                max_calls=self.settings.llm_max_calls_per_run,
                counter=ctx.llm_counter,
            )
        bounded: ModelGateway = BoundedModelGateway(inner, limiter=limiter)
        if ctx.harness is not None:
            bounded = MeteredModelGateway(
                bounded,
                lambda tokens: self._record_run_tokens(ctx, tokens),
                record_usage=lambda model_id, usage: ctx.token_ledger.record(current_operation(), model_id, usage),
            )
        if capability == ModelCapability.TEXT_GENERATION:
            ctx.llm_gateway = bounded
            ctx.gateways.append(bounded)
        else:
            ctx.gateways.extend(self._collect_closables(gateway))
        return bounded

    def _price_catalog(self) -> Any:
        from deep_research.runtime.cost import load_catalog

        return load_catalog(self.settings.cost_catalog_path)

    def _check_run_spend(self, ctx: _RunContext, operation: str) -> None:
        """Step 5: stop the run before the next model call once known spend reaches the cap.

        Raises :class:`CostBudgetExceeded` (``FailureKind.BUDGET``), the same run-level
        stop the token budget uses: the orchestrator ends the run safely and keeps
        what it already has. ``cost_hard_cap_usd=0`` (default) disables this.
        """
        cap = self.settings.cost_hard_cap_usd
        if cap <= 0 or not len(ctx.token_ledger):
            return
        from deep_research.runtime.cost import CostBudgetExceeded

        spent = ctx.token_ledger.spent_usd(self._price_catalog())
        if spent >= cap - 1e-12:
            raise CostBudgetExceeded(spent, 0.0, cap, operation=f"run_budget.{operation}")

    def _token_usage_report(self, ctx: _RunContext, run_id: str) -> dict[str, Any] | None:
        """Per-agent token/cost table for the report (+ optional PostgreSQL ledger)."""
        if not len(ctx.token_ledger):
            return None
        summary = ctx.token_ledger.summary(self._price_catalog())
        summary["budget_usd"] = self.settings.cost_hard_cap_usd or None
        if self.settings.token_usage_store == "postgres":
            from deep_research.persistence.token_usage_store import persist
            from deep_research.tenancy.db import tenancy_engine

            error = persist(tenancy_engine, ctx.tenant_id, run_id, summary["rows"])
            summary["persisted"] = error is None
            if error is not None:
                summary["persist_error"] = error
        return summary

    @staticmethod
    def _record_run_tokens(ctx: _RunContext, tokens: int) -> None:
        harness = ctx.harness
        if harness is None:
            return
        try:
            harness.budget.record_tokens(tokens, operation="model.generate")
        except RuntimeControlError as exc:
            # Metering runs *after* a successful provider response. Recording the
            # violation here keeps it observable in runtime.usage/failure_count,
            # but re-raising would fail an already-answered call mid-agent-decision.
            # The budget's before_call() check blocks the next model call instead.
            harness.note_budget_violation(exc)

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
        from deep_research.tools.registry import build_source_tools_from_registry
        from deep_research.tools.web_tools import WebFetchTool, WebSearchTool

        ctx = _current_run()
        vision = self._bounded_gateway(ModelCapability.VISION)
        run = ctx.learning_run  # learned tool order/skips and identity preamble, when self-improvement is on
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
            tool_gateway=ctx.gateway if self.settings.agent_tool_steps > 0 else None,
            tool_steps=self.settings.agent_tool_steps,
            max_searches=2,
            decision_budget_seconds=self.settings.agent_decision_budget_seconds,
            budget_hook=ctx.budget_hook,
            # A-11: live source tools come from the registry policy, not a direct
            # builder call. IDs/order are unchanged (see build_source_tools_from_registry).
            source_tools=build_source_tools_from_registry(sources),
            blocked_domains=self.settings.blocked_domain_list(),
            preamble=preamble,
        )

    @staticmethod
    def _persist_final_labels(orchestrator: Any) -> None:
        """Checkpoint the final honesty labels written by ``submit``.

        Injected/stub orchestrators in tests may not implement persistence; a
        database failure must not change the in-memory response of a finished run.
        """
        persist = getattr(orchestrator, "_persist_checkpoint", None)
        if not callable(persist):
            return
        try:
            persist()
        except PersistenceError:
            pass

    def _response(self, state: ResearchState) -> ResearchRunResponse:
        report = state.metadata.get("report")
        runtime = state.metadata.get("runtime")
        report_dict: dict[str, Any] | None = None
        synthetic: bool | None = None
        research_mode: str | None = None
        agent_mode: str | None = None
        if isinstance(report, dict):
            # Bugbot MEDIUM: a reloaded pre-H1 snapshot has no honesty keys.
            # Derive them from stored evidence, never from today's settings.
            synthetic, research_mode = _snapshot_provenance(report, state)
            labeled = dict(report)
            labeled["synthetic"] = synthetic
            labeled["research_mode"] = research_mode
            report_dict = _normalize_report(labeled)
            # H1/M10: preserve the stored agent_mode (including "unknown"); the
            # current application's policy must not rewrite a historical run.
            if report_dict.get("agent_mode"):
                agent_mode = str(report_dict["agent_mode"])
        else:
            agent_mode = None
        return ResearchRunResponse(
            session_id=state.id,
            request_id=state.request_id,
            status=state.status,
            error=state.error,
            report=report_dict,
            runtime=_normalize_runtime(runtime) if isinstance(runtime, dict) else None,
            synthetic=synthetic,
            research_mode=research_mode,
            agent_mode=agent_mode,
        )
