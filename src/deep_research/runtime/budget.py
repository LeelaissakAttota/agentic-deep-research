"""Deterministic, session-scoped runtime budget accounting."""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextvars import ContextVar

from deep_research.runtime.contracts import (
    BudgetUsage,
    FailureKind,
    OperationKind,
    RuntimeControlError,
    RuntimeLimits,
)


class _ExternalRequestScope:
    """Per-attempt scope for one harness-charged external tool operation.

    ``before_call(external_api=True)`` pays for the first provider request of
    each harness attempt. ``free_requests`` tracks that prepaid request; every
    additional HTTP request (provider retry, fallback backend or redirect) is
    charged explicitly against the shared manager.
    """

    __slots__ = ("budget", "free_requests")

    def __init__(self, budget: RuntimeBudgetManager, free_requests: int = 1) -> None:
        self.budget = budget
        self.free_requests = free_requests


_active_external_scope: ContextVar[_ExternalRequestScope | None] = ContextVar(
    "adr_active_external_request_scope", default=None
)


def charge_active_external_request(operation: str) -> None:
    """Charge one actual external provider request against the active budget.

    The first request of a harness attempt is already covered by ``before_call``;
    retries and other extra requests consume further budget units. Outside an
    external harness attempt this is a no-op, so standalone reliable calls and
    deterministic offline tools keep their existing behaviour. Budget exhaustion
    raises :class:`RuntimeControlError` before the request is sent.
    """
    scope = _active_external_scope.get()
    if scope is None:
        return
    if scope.free_requests > 0:
        scope.free_requests -= 1
        return
    scope.budget.charge_external_request(operation)


class RuntimeBudgetManager:
    """Enforces independent iteration, request, token, and wall-clock budgets."""

    def __init__(
        self,
        limits: RuntimeLimits,
        monotonic: Callable[[], float],
    ) -> None:
        self.limits = limits
        self._monotonic = monotonic
        self._started_at = monotonic()
        self._paused_at: float | None = None
        self._paused_total = 0.0
        self._usage = BudgetUsage()
        # Shared across concurrent tool attempts: check + charge must be atomic.
        self._external_lock = threading.Lock()

    def reset(self) -> None:
        self._started_at = self._monotonic()
        self._paused_at = None
        self._paused_total = 0.0
        self._usage = BudgetUsage()

    def restore(self, usage: BudgetUsage) -> None:
        """Continue a persisted budget instead of starting a fresh one (P3-04).

        ``elapsed_seconds`` is replayed so the remaining wall-clock budget is the
        same as at the checkpoint; iterations/calls/tokens remain charged. Invalid
        usage is rejected before any state is changed.
        """
        if not 0 <= usage.elapsed_seconds <= self.limits.max_research_time_seconds:
            raise ValueError("invalid persisted research budget")
        self._started_at = self._monotonic() - usage.elapsed_seconds
        self._paused_at = None
        self._paused_total = 0.0
        self._usage = usage.model_copy(deep=True)

    def pause_clock(self) -> None:
        """Stop charging wall-clock (step-approval wait). Nested pauses are ignored."""
        if self._paused_at is None:
            self._paused_at = self._monotonic()

    def resume_clock(self) -> None:
        if self._paused_at is None:
            return
        self._paused_total += max(0.0, self._monotonic() - self._paused_at)
        self._paused_at = None

    def begin_iteration(self) -> None:
        self._check_emergency_stop()
        self.check_time()
        if self._usage.iterations_started >= self.limits.max_research_iterations:
            self._raise_budget("Research iteration budget exhausted")
        self._usage.iterations_started += 1
        self._usage.tool_calls_this_iteration = 0
        self._usage.model_calls_this_iteration = 0

    def check_controls(self) -> None:
        """Run stop/wall-clock checks without charging a call.

        Called at the start of every harness attempt, including metered-off
        model operations, so an emergency stop or expired budget can never be
        ignored simply because an agent decision opted out of counting.
        """
        self._check_emergency_stop()
        self.check_time()

    def before_call(
        self,
        kind: OperationKind,
        *,
        operation: str,
        external_api: bool = False,
        requested_tokens: int = 0,
    ) -> None:
        self.check_controls()
        if requested_tokens < 0:
            raise ValueError("requested_tokens cannot be negative")
        if requested_tokens > self.limits.max_tokens_per_call:
            self._raise_budget(
                "Requested model tokens exceed the per-call budget",
                operation=operation,
                operation_kind=kind,
            )

        if kind is OperationKind.TOOL:
            if (
                self._usage.tool_calls_this_iteration
                >= self.limits.max_tool_calls_per_iteration
            ):
                self._raise_budget(
                    "Tool-call iteration budget exhausted",
                    operation=operation,
                    operation_kind=kind,
                )
            if self._usage.tool_calls >= self.limits.max_tool_calls_total:
                self._raise_budget(
                    "Tool-call session budget exhausted",
                    operation=operation,
                    operation_kind=kind,
                )
            if external_api:
                # This pays for the first actual provider request of the
                # attempt. Later requests are charged by
                # ``charge_active_external_request`` against this same counter.
                with self._external_lock:
                    if (
                        self._usage.external_api_calls
                        >= self.limits.max_external_api_calls
                    ):
                        self._raise_budget(
                            "External API-call budget exhausted",
                            operation=operation,
                            operation_kind=kind,
                        )
                    self._usage.external_api_calls += 1
            self._usage.tool_calls += 1
            self._usage.tool_calls_this_iteration += 1
        else:
            if (
                self._usage.model_calls_this_iteration
                >= self.limits.max_model_calls_per_iteration
            ):
                self._raise_budget(
                    "Model-call iteration budget exhausted",
                    operation=operation,
                    operation_kind=kind,
                )
            if self._usage.model_calls >= self.limits.max_model_calls_total:
                self._raise_budget(
                    "Model-call session budget exhausted",
                    operation=operation,
                    operation_kind=kind,
                )
            self._usage.model_calls += 1
            self._usage.model_calls_this_iteration += 1

    def charge_external_request(self, operation: str) -> None:
        """Atomically charge one extra external provider HTTP request.

        Called by the request layer for retries, fallback providers and
        redirects. A request must never be sent when the budget is exhausted.
        """
        with self._external_lock:
            if self._usage.external_api_calls >= self.limits.max_external_api_calls:
                self._raise_budget(
                    "External API-call budget exhausted",
                    operation=operation,
                    operation_kind=OperationKind.TOOL,
                )
            self._usage.external_api_calls += 1

    def record_tokens(self, tokens: int, *, operation: str) -> None:
        if tokens < 0:
            raise ValueError("tokens cannot be negative")
        if tokens > self.limits.max_tokens_per_call:
            self._raise_budget(
                "Model response exceeded the per-call token budget",
                operation=operation,
                operation_kind=OperationKind.MODEL,
            )
        if self._usage.tokens + tokens > self.limits.max_tokens_total:
            self._raise_budget(
                "Model token session budget exhausted",
                operation=operation,
                operation_kind=OperationKind.MODEL,
            )
        self._usage.tokens += tokens

    def remaining_seconds(self) -> float:
        now = self._monotonic()
        paused = self._paused_total
        if self._paused_at is not None:
            paused += max(0.0, now - self._paused_at)
        elapsed = max(0.0, now - self._started_at - paused)
        return max(0.0, self.limits.max_research_time_seconds - elapsed)

    def check_time(self) -> None:
        if self.remaining_seconds() <= 0:
            self._raise_budget("Research wall-clock budget exhausted")

    def snapshot(self) -> BudgetUsage:
        usage = self._usage.model_copy(deep=True)
        usage.elapsed_seconds = self.limits.max_research_time_seconds - self.remaining_seconds()
        return usage

    def _check_emergency_stop(self) -> None:
        if self.limits.emergency_stop:
            raise RuntimeControlError(
                "Research execution halted by emergency stop",
                failure_kind=FailureKind.EMERGENCY_STOP,
            )

    @staticmethod
    def _raise_budget(
        message: str,
        *,
        operation: str | None = None,
        operation_kind: OperationKind | None = None,
    ) -> None:
        raise RuntimeControlError(
            message,
            failure_kind=FailureKind.BUDGET,
            operation=operation,
            operation_kind=operation_kind,
        )
