"""Bounded retry, timeout, budget, and observability execution harness."""

from __future__ import annotations

import asyncio
import time
import traceback
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from deep_research.observability.redaction import exception_where, redact_text

from deep_research.runtime.budget import (
    RuntimeBudgetManager,
    _active_external_scope,
    _ExternalRequestScope,
)
from deep_research.runtime.contracts import (
    FailureKind,
    OperationKind,
    PermanentExecutionError,
    RetryPolicy,
    RuntimeControlError,
    RuntimeEvent,
    RuntimeLimits,
    RuntimeObserver,
    RuntimeReport,
    TransientExecutionError,
)

T = TypeVar("T")


@dataclass
class _AttemptFailure(Exception):
    failure_kind: FailureKind
    retryable: bool
    cause: BaseException


class InMemoryRuntimeObserver:
    """Bounded in-memory event sink suitable for reports and deterministic tests."""

    def __init__(self, max_events: int = 1_000) -> None:
        if max_events < 1:
            raise ValueError("max_events must be at least 1")
        self.max_events = max_events
        self.events: list[RuntimeEvent] = []

    def record(self, event: RuntimeEvent) -> None:
        if len(self.events) < self.max_events:
            self.events.append(event.model_copy(deep=True))


class ExecutionHarness:
    """Session-scoped execution boundary with no unbounded retry path."""

    def __init__(
        self,
        limits: RuntimeLimits | None = None,
        *,
        observer: RuntimeObserver | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
        metrics: Any | None = None,
        cost_catalog: Any | None = None,
    ) -> None:
        self.limits = limits or RuntimeLimits()
        self.observer = observer or InMemoryRuntimeObserver()
        self._sleeper = sleeper
        self._monotonic = monotonic
        self.metrics = metrics
        self._cost_catalog = cost_catalog
        self.budget = RuntimeBudgetManager(self.limits, monotonic)
        self._last_failure: dict[str, Any] | None = None
        self._failure_count = 0
        self._model_ids: list[str] = []

    def start_session(self) -> None:
        self.budget.reset()
        self._last_failure = None
        self._failure_count = 0
        self._model_ids = []
        if isinstance(self.observer, InMemoryRuntimeObserver):
            self.observer.events.clear()
        self.emit("session_started")

    def restore_session(self, usage: Any, runtime: dict[str, Any] | None = None) -> None:
        """Restore accounting from a persisted checkpoint without resetting it (P3-04)."""
        from deep_research.runtime.contracts import BudgetUsage

        restored = usage if isinstance(usage, BudgetUsage) else BudgetUsage.model_validate(usage)
        self.budget.restore(restored)
        metadata = runtime or {}
        failure_count = metadata.get("failure_count", 0)
        self._failure_count = failure_count if isinstance(failure_count, int) and failure_count >= 0 else 0
        last_failure = metadata.get("last_failure")
        self._last_failure = dict(last_failure) if isinstance(last_failure, dict) else None
        model_ids = metadata.get("model_ids", [])
        self._model_ids = [str(value) for value in model_ids] if isinstance(model_ids, list) else []

    def begin_iteration(self) -> None:
        try:
            self.budget.begin_iteration()
        except RuntimeControlError as exc:
            self._record_terminal_failure(exc)
            raise
        self.emit(
            "iteration_started",
            metadata={"iteration": self.budget.snapshot().iterations_started - 1},
        )

    def _note_model_id(self, value: str | None) -> None:
        if value and value not in self._model_ids:
            self._model_ids.append(value)

    def _record_operation_metrics(self, kind: OperationKind, started: float) -> None:
        if self.metrics is None:
            return
        try:
            self.metrics.increment("adr_operations_total", kind=kind.value)
            self.metrics.observe("adr_operation_duration_seconds", self._monotonic() - started, kind=kind.value)
        except Exception:  # metrics must never change research execution semantics
            return

    def _record_failure_metric(self, kind: OperationKind, failure_kind: FailureKind) -> None:
        if self.metrics is None:
            return
        try:
            self.metrics.increment("adr_operation_failures_total", kind=kind.value, failure_kind=failure_kind.value)
        except Exception:  # metrics must never change research execution semantics
            return

    def _charge(
        self,
        kind: OperationKind,
        operation: str,
        external_api: bool,
        requested_tokens: int,
        meter: bool,
    ) -> None:
        if meter:
            self.budget.before_call(
                kind,
                operation=operation,
                external_api=external_api,
                requested_tokens=requested_tokens,
            )

    async def execute_tool(
        self,
        operation: str,
        call: Callable[[], Awaitable[T]],
        *,
        external_api: bool = False,
    ) -> T:
        policy = RetryPolicy(
            max_retries=self.limits.max_tool_retry_attempts,
            timeout_seconds=self.limits.max_tool_call_time_seconds,
            backoff_seconds=self.limits.retry_backoff_seconds,
            max_backoff_seconds=self.limits.retry_backoff_max_seconds,
        )
        return await self._execute(
            OperationKind.TOOL,
            operation,
            call,
            policy,
            external_api=external_api,
        )

    async def execute_model(
        self,
        operation: str,
        call: Callable[[], Awaitable[T]],
        *,
        requested_tokens: int = 0,
        meter: bool = True,
    ) -> T:
        policy = RetryPolicy(
            max_retries=self.limits.max_model_retry_attempts,
            timeout_seconds=self.limits.max_model_call_time_seconds,
            backoff_seconds=self.limits.retry_backoff_seconds,
            max_backoff_seconds=self.limits.retry_backoff_max_seconds,
        )
        result = await self._execute(
            OperationKind.MODEL,
            operation,
            call,
            policy,
            requested_tokens=requested_tokens,
            meter=meter,
        )
        usage = getattr(result, "usage", None)
        if isinstance(usage, dict):
            raw_tokens = usage.get("total_tokens", 0)
            if isinstance(raw_tokens, int):
                try:
                    self.budget.record_tokens(raw_tokens, operation=operation)
                except RuntimeControlError as exc:
                    self._record_terminal_failure(exc)
                    raise
        return result

    def emit(
        self,
        event: str,
        *,
        operation: str | None = None,
        operation_kind: OperationKind | None = None,
        attempt: int | None = None,
        failure_kind: FailureKind | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.observer.record(
            RuntimeEvent(
                event=event,
                operation=operation,
                operation_kind=operation_kind,
                attempt=attempt,
                failure_kind=failure_kind,
                metadata=dict(metadata or {}),
            )
        )

    def report(self) -> RuntimeReport:
        events = (
            self.observer.events
            if isinstance(self.observer, InMemoryRuntimeObserver)
            else []
        )
        usage = self.budget.snapshot()
        cost_estimate = None
        if self._cost_catalog is not None:
            from deep_research.runtime.cost import estimate

            cost_estimate = estimate(usage, list(self._model_ids), self._cost_catalog)
        return RuntimeReport(
            usage=usage,
            event_count=len(events),
            failure_count=self._failure_count,
            last_failure=dict(self._last_failure) if self._last_failure else None,
            model_ids=list(self._model_ids),
            cost_estimate=cost_estimate,
        )

    async def _execute(
        self,
        kind: OperationKind,
        operation: str,
        call: Callable[[], Awaitable[T]],
        policy: RetryPolicy,
        *,
        external_api: bool = False,
        requested_tokens: int = 0,
        meter: bool = True,
    ) -> T:
        max_attempts = policy.max_retries + 1
        for attempt in range(1, max_attempts + 1):
            delay = policy.delay_before_attempt(attempt)
            if delay:
                delay = min(delay, self.budget.remaining_seconds())
                self.emit(
                    "operation_backoff",
                    operation=operation,
                    operation_kind=kind,
                    attempt=attempt,
                    metadata={"delay_seconds": delay},
                )
                await self._sleeper(delay)
            try:
                # Controls (emergency stop / wall clock) apply to every operation,
                # even when the caller disables call counting via meter=False.
                self.budget.check_controls()
                self._charge(kind, operation, external_api, requested_tokens, meter)
            except RuntimeControlError as exc:
                self._record_terminal_failure(exc)
                raise

            self.emit(
                "operation_started",
                operation=operation,
                operation_kind=kind,
                attempt=attempt,
            )
            started = self._monotonic()
            timeout = min(policy.timeout_seconds, self.budget.remaining_seconds())
            if timeout <= 0:
                error = RuntimeControlError(
                    "Research wall-clock budget exhausted",
                    failure_kind=FailureKind.BUDGET,
                    operation=operation,
                    operation_kind=kind,
                    attempts=attempt - 1,
                )
                self._record_terminal_failure(error)
                raise error
            try:
                result = await self._execute_attempt(call, timeout, external_api)
            except _AttemptFailure as failure:
                failure_kind = failure.failure_kind
                retryable = failure.retryable
                cause = failure.cause
                self._record_failure_metric(kind, failure_kind)
            else:
                result_failure = self._retryable_result_failure(kind, result)
                if result_failure is None:
                    self._note_model_id(_model_id_of(result))
                    if (
                        kind is OperationKind.TOOL
                        and getattr(result, "success", None) is False
                    ):
                        self.emit(
                            "operation_completed_with_failure",
                            operation=operation,
                            operation_kind=kind,
                            attempt=attempt,
                            failure_kind=FailureKind.PERMANENT,
                        )
                        self._record_operation_metrics(kind, started)
                        return result
                    self.emit(
                        "operation_succeeded",
                        operation=operation,
                        operation_kind=kind,
                        attempt=attempt,
                    )
                    self._record_operation_metrics(kind, started)
                    return result
                failure_kind = result_failure.failure_kind
                retryable = result_failure.retryable
                cause = result_failure.cause
                self._record_failure_metric(kind, failure_kind)

            self._record_operation_metrics(kind, started)
            self._note_model_id(_model_id_of(cause))
            self.emit(
                "operation_failed",
                operation=operation,
                operation_kind=kind,
                attempt=attempt,
                failure_kind=failure_kind,
                metadata={"exception_type": type(cause).__name__},
            )
            if retryable and attempt < max_attempts:
                self.emit(
                    "operation_retry_scheduled",
                    operation=operation,
                    operation_kind=kind,
                    attempt=attempt,
                    failure_kind=failure_kind,
                )
                continue

            error = RuntimeControlError(
                f"{kind.value.capitalize()} operation '{operation}' failed after "
                f"{attempt} attempt(s)",
                failure_kind=failure_kind,
                operation=operation,
                operation_kind=kind,
                attempts=attempt,
                details={
                    **_exception_details(cause),
                    **({"stage": kind.value, "limit_seconds": timeout}
                       if failure_kind is FailureKind.TIMEOUT else {}),
                },
            )
            self._record_terminal_failure(error)
            raise error from cause

        raise AssertionError("Bounded execution loop exited without a result")

    async def _execute_attempt(
        self,
        call: Callable[[], Awaitable[T]],
        timeout: float,
        external_api: bool,
    ) -> T:
        """Run one attempt with an active external-request scope when charged.

        The ``before_call`` charge pays for the first provider request of this
        attempt; nested retries/fallbacks consume more of the same budget via
        the context-local scope. The scope is always reset, including on
        cancellation, so concurrent attempts cannot leak state.
        """
        if not external_api:
            return await self._execute_once(call, timeout)
        token = _active_external_scope.set(_ExternalRequestScope(self.budget))
        try:
            return await self._execute_once(call, timeout)
        finally:
            _active_external_scope.reset(token)

    @staticmethod
    async def _execute_once(
        call: Callable[[], Awaitable[T]], timeout: float
    ) -> T:
        try:
            return await asyncio.wait_for(call(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise _AttemptFailure(FailureKind.TIMEOUT, True, exc) from exc
        except (TransientExecutionError, ConnectionError) as exc:
            raise _AttemptFailure(FailureKind.TRANSIENT, True, exc) from exc
        except PermanentExecutionError as exc:
            raise _AttemptFailure(FailureKind.PERMANENT, False, exc) from exc
        except RuntimeControlError as exc:
            # Run-level stops are control results, not retryable provider
            # failures. Preserve the true kind (and message) for callers.
            if exc.failure_kind in (FailureKind.BUDGET, FailureKind.EMERGENCY_STOP):
                raise
            raise _AttemptFailure(FailureKind.PERMANENT, False, exc) from exc
        except Exception as exc:
            raise _AttemptFailure(FailureKind.PERMANENT, False, exc) from exc

    @staticmethod
    def _retryable_result_failure(
        kind: OperationKind, result: object
    ) -> _AttemptFailure | None:
        if (
            kind is not OperationKind.TOOL
            or getattr(result, "success", None) is not False
        ):
            return None
        metadata = getattr(result, "metadata", None)
        if not isinstance(metadata, dict):
            return None
        raw_kind = metadata.get("failure_kind")
        retryable = metadata.get("retryable") is True or raw_kind in {
            FailureKind.TRANSIENT.value,
            FailureKind.TIMEOUT.value,
        }
        if not retryable:
            return None
        failure_kind = (
            FailureKind.TIMEOUT
            if raw_kind == FailureKind.TIMEOUT.value
            else FailureKind.TRANSIENT
        )
        return _AttemptFailure(
            failure_kind,
            True,
            TransientExecutionError("Tool returned a retryable failure result"),
        )

    def note_budget_violation(self, error: RuntimeControlError) -> None:
        """Record a budget breach raised by an external metering callback."""
        self._record_terminal_failure(error)

    def _record_terminal_failure(self, error: RuntimeControlError) -> None:
        self._failure_count += 1
        self._last_failure = {
            "error_code": error.error_code,
            "message": error.message,
            "failure_kind": error.failure_kind.value,
            "operation": error.operation,
            "operation_kind": (
                error.operation_kind.value if error.operation_kind else None
            ),
            "attempts": error.attempts,
            "details": error.details,
        }
        self.emit(
            "operation_terminal_failure",
            operation=error.operation,
            operation_kind=error.operation_kind,
            failure_kind=error.failure_kind,
            metadata={
                "error_code": error.error_code,
                "attempts": error.attempts,
            },
        )


def _model_id_of(obj: object) -> str | None:
    mid = getattr(obj, "model_id", None)
    if isinstance(mid, str) and mid.strip():
        return mid.strip()
    details = getattr(obj, "details", None)
    if isinstance(details, dict):
        for key in ("model_id", "model"):
            val = details.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _exception_details(cause: BaseException) -> dict[str, Any]:
    tb = "".join(traceback.format_exception(type(cause), cause, cause.__traceback__))
    details = {
        "exception_type": type(cause).__name__,
        "exception_message": redact_text(str(cause)),
        "where": exception_where(cause.__traceback__),
        "traceback": redact_text(tb),
    }
    model_id = _model_id_of(cause)
    if model_id:
        details["model_id"] = model_id
    return details
