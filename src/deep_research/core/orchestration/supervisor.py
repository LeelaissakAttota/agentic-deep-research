"""P8-06: named supervisor for budget, permission and cancellation control.

The runtime harness already enforces validated iteration/tool/token/time limits.
This module adds the missing named control surface: a per-agent tool permission
matrix, bounded limit assertions over the harness's own usage snapshot, and a
cooperative cancellation token. It never re-implements or weakens harness
budgets, and it cannot bypass authentication, SSRF guards or the step gate.

Opt-in: the orchestrator behaves exactly as before unless a supervisor is
supplied. No network, model, database or I/O.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Mapping
from typing import Any

from deep_research.domain.research.agent_message import AgentRole
from deep_research.errors.base import DeepResearchError
from deep_research.runtime.contracts import (
    BudgetUsage,
    FailureKind,
    RuntimeControlError,
    RuntimeLimits,
)

TASK_ID = "P8-06"
SCHEMA_VERSION = "1.0"

#: Wildcard permission: all tools registered for the run (still harness-gated).
ALL_TOOLS = "*"

#: Default least-privilege matrix: only the researcher role invokes tools.
DEFAULT_PERMISSIONS: Mapping[AgentRole, frozenset[str]] = {
    AgentRole.COORDINATOR: frozenset({ALL_TOOLS}),
    AgentRole.SUPERVISOR: frozenset({ALL_TOOLS}),
    AgentRole.RESEARCHER: frozenset({ALL_TOOLS}),
    AgentRole.PLANNER: frozenset(),
    AgentRole.ANALYST: frozenset(),
    AgentRole.EVALUATOR: frozenset(),
    AgentRole.CRITIC: frozenset(),
    AgentRole.REPORTER: frozenset(),
}


def researcher_tool_allowlist(extra: Iterable[str] = ()) -> frozenset[str]:
    """Explicit, finite researcher tool allowlist (A-08); never the ``ALL_TOOLS`` wildcard.

    Production wiring uses this instead of the legacy wildcard matrix. ``extra`` lets a
    deployment add a known tool id without weakening the default set. Import of the
    registry policy is lazy to keep this module import-light and avoid a cycle.
    """
    from deep_research.tools.registry import RESEARCHER_TOOL_IDS

    return frozenset({*RESEARCHER_TOOL_IDS, *extra})


def researcher_permissions(extra: Iterable[str] = ()) -> Mapping[AgentRole, frozenset[str]]:
    """Supervisor permission matrix with a narrow, explicit researcher grant.

    Every other role keeps its legacy grant, so default ``SafetySupervisor()`` callers
    (offline/demo/tests) are unaffected; only the opted-in production wiring narrows it.
    """
    return {**DEFAULT_PERMISSIONS, AgentRole.RESEARCHER: researcher_tool_allowlist(extra)}


class ToolPermissionDenied(DeepResearchError):
    """A role attempted to use a tool outside its granted permission set."""

    def __init__(self, role: AgentRole, tool: str) -> None:
        super().__init__(
            f"role '{role.value}' is not permitted to use tool '{tool[:80]}'",
            error_code="supervisor_permission_denied",
            details={"role": role.value},
        )


class CancellationToken:
    """Thread-safe cooperative cancellation flag."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        """True once cancellation has been requested."""
        return self._event.is_set()

    def cancel(self) -> None:
        """Request cooperative cancellation; safe to call more than once."""
        self._event.set()

    def check(self) -> None:
        """Raise a normalized run-level control error when cancelled."""
        if self.cancelled:
            raise RuntimeControlError(
                "Research run cancelled by supervisor",
                failure_kind=FailureKind.EMERGENCY_STOP,
                operation="supervisor.cancellation",
            )


class SafetySupervisor:
    """Bounded, auditable control surface over an existing harness."""

    def __init__(
        self,
        *,
        token: CancellationToken | None = None,
        permissions: Mapping[AgentRole, frozenset[str]] | None = None,
    ) -> None:
        self.token = token or CancellationToken()
        self._permissions: Mapping[AgentRole, frozenset[str]] = dict(
            permissions if permissions is not None else DEFAULT_PERMISSIONS
        )

    def check_cancellation(self) -> None:
        """Honor a cancellation request at a control boundary."""
        self.token.check()

    def check_tool_permission(self, role: AgentRole, tool: str) -> None:
        """Deny any tool use outside the role's granted set."""
        granted = self._permissions.get(role)
        if granted is None or (tool not in granted and ALL_TOOLS not in granted):
            raise ToolPermissionDenied(role, tool)

    def assert_limits(
        self,
        usage: BudgetUsage,
        limits: RuntimeLimits,
        *,
        iteration: int | None = None,
    ) -> None:
        """Fail closed if the harness usage crossed a configured limit."""
        if limits.emergency_stop:
            raise RuntimeControlError(
                "Research execution halted by emergency stop",
                failure_kind=FailureKind.EMERGENCY_STOP,
                operation="supervisor.limits",
            )
        breaches: list[str] = []
        if iteration is not None and iteration >= limits.max_research_iterations:
            breaches.append("iterations")
        if usage.tool_calls > limits.max_tool_calls_total:
            breaches.append("tool_calls")
        if usage.model_calls > limits.max_model_calls_total:
            breaches.append("model_calls")
        if usage.tokens > limits.max_tokens_total:
            breaches.append("tokens")
        if usage.external_api_calls > limits.max_external_api_calls:
            breaches.append("external_api_calls")
        if usage.elapsed_seconds > limits.max_research_time_seconds:
            breaches.append("elapsed_seconds")
        if breaches:
            raise RuntimeControlError(
                f"Supervisor limit exceeded: {', '.join(sorted(breaches)[:4])}",
                failure_kind=FailureKind.BUDGET,
                operation="supervisor.limits",
            )

    def snapshot(self) -> dict[str, Any]:
        """Sanitized supervisor state: no tool details, content or credentials."""
        return {
            "schema_version": SCHEMA_VERSION,
            "task": TASK_ID,
            "cancellation_requested": self.token.cancelled,
            "permissioned_roles": sorted(role.value for role in self._permissions),
            "roles_without_tool_access": sorted(
                role.value for role, granted in self._permissions.items() if not granted
            ),
        }
