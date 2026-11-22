"""P8-02: bounded specialist delegation with explicit scope and tool budgets.

The orchestrator already delegates work to role agents. This module adds the
missing *contract* layer: a registry of specialist capabilities, an explicit
delegation record with a per-delegation tool budget, and an enforced
no-privilege-escalation rule (a delegate may never use a tool that its caller
was not granted). It is additive and opt-in: existing orchestration behaviour
is unchanged unless a caller constructs a registry and delegates through it.

Pure and deterministic — no network, model, database or I/O.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from deep_research.domain.research.agent_message import AgentRole

TASK_ID = "P8-02"
SCHEMA_VERSION = "1.0"

MAX_SCOPE_CHARS = 200
MAX_TOOL_CALLS_PER_DELEGATION = 20
MAX_DELEGATIONS_PER_RUN = 32
MAX_TOOL_ID_CHARS = 120

#: Roles that may originate a delegation in the default permission matrix.
_DELEGATING_ROLES = frozenset({AgentRole.COORDINATOR, AgentRole.SUPERVISOR, AgentRole.PLANNER})


class DelegationError(RuntimeError):
    """Base class for rejected or exhausted delegations."""


class SpecialistNotRegistered(DelegationError):
    """The requested specialist is not registered."""


class CallerNotPermitted(DelegationError):
    """The calling role may not delegate to the requested specialist."""


class PrivilegeEscalation(DelegationError):
    """The delegation would grant tools beyond the caller's own grants."""


class ToolBudgetExceeded(DelegationError):
    """The delegation's bounded tool-call budget is exhausted."""


class ToolNotAllowed(DelegationError):
    """The tool is outside the delegation's explicit allowlist."""


class SpecialistSpec(BaseModel):
    """Declared capability boundary for one specialist role."""

    model_config = ConfigDict(extra="forbid")

    role: AgentRole
    description: str = Field(..., min_length=1, max_length=MAX_SCOPE_CHARS)
    allowed_tools: frozenset[str] = Field(default_factory=frozenset)
    max_tool_calls: int = Field(default=5, ge=0, le=MAX_TOOL_CALLS_PER_DELEGATION)

    @field_validator("description")
    @classmethod
    def _clean_description(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("specialist description must not be blank")
        return cleaned

    @field_validator("allowed_tools")
    @classmethod
    def _valid_tool_ids(cls, value: frozenset[str]) -> frozenset[str]:
        for tool in value:
            if not tool or len(tool) > MAX_TOOL_ID_CHARS:
                raise ValueError("invalid tool identifier in specialist spec")
        return value


class ToolBudget(BaseModel):
    """Bounded, inspectable tool allowance for one delegation."""

    model_config = ConfigDict(extra="forbid")

    allowed_tools: frozenset[str] = Field(default_factory=frozenset)
    max_calls: int = Field(default=5, ge=0, le=MAX_TOOL_CALLS_PER_DELEGATION)
    calls_used: int = Field(default=0, ge=0)

    @property
    def remaining(self) -> int:
        """Calls still available in this delegation."""
        return max(0, self.max_calls - self.calls_used)

    def consume(self, tool: str) -> None:
        """Authorize one tool call or raise a bounded delegation error."""
        if tool not in self.allowed_tools:
            raise ToolNotAllowed(f"tool '{tool[:MAX_TOOL_ID_CHARS]}' is not in the delegation allowlist")
        if self.calls_used >= self.max_calls:
            raise ToolBudgetExceeded(f"delegation tool budget of {self.max_calls} calls exhausted")
        self.calls_used += 1


class Delegation(BaseModel):
    """One traceable, bounded specialist assignment."""

    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    schema_version: str = Field(default=SCHEMA_VERSION)
    caller: AgentRole
    specialist: AgentRole
    scope: str = Field(..., min_length=1, max_length=MAX_SCOPE_CHARS)
    task_ids: list[str] = Field(default_factory=list, max_length=MAX_DELEGATIONS_PER_RUN)
    budget: ToolBudget

    @field_validator("scope")
    @classmethod
    def _clean_scope(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("delegation scope must not be blank")
        return cleaned

    def allows(self, tool: str) -> bool:
        """Whether a tool is in this delegation's allowlist regardless of budget."""
        return tool in self.budget.allowed_tools

    def use_tool(self, tool: str) -> None:
        """Consume one call from the bounded tool budget."""
        self.budget.consume(tool)

    def as_dict(self) -> dict[str, Any]:
        """Sanitized, persistence-safe trace record (no credentials or content)."""
        return {
            "id": str(self.id),
            "caller": self.caller.value,
            "specialist": self.specialist.value,
            "scope": self.scope,
            "task_count": len(self.task_ids),
            "allowed_tools": sorted(self.budget.allowed_tools),
            "max_calls": self.budget.max_calls,
            "calls_used": self.budget.calls_used,
            "remaining": self.budget.remaining,
        }


class SpecialistRegistry:
    """Registered specialists plus bounded, privilege-safe delegation."""

    def __init__(self, specs: Iterable[SpecialistSpec] = ()) -> None:
        self._specs: dict[AgentRole, SpecialistSpec] = {}
        self._delegations: list[Delegation] = []
        for spec in specs:
            self.register(spec)

    @property
    def delegations(self) -> tuple[Delegation, ...]:
        """Ordered delegations issued by this registry."""
        return tuple(self._delegations)

    def register(self, spec: SpecialistSpec) -> None:
        """Register a specialist; duplicate roles are rejected deterministically."""
        if spec.role in self._specs:
            raise ValueError(f"specialist already registered: {spec.role.value}")
        self._specs[spec.role] = spec

    def get(self, role: AgentRole) -> SpecialistSpec | None:
        """Return a registered specialist spec, if any."""
        return self._specs.get(role)

    def delegate(
        self,
        *,
        caller: AgentRole,
        specialist: AgentRole,
        scope: str,
        tools: Iterable[str],
        caller_granted_tools: Iterable[str],
        max_calls: int = 5,
        task_ids: Iterable[str] = (),
    ) -> Delegation:
        """Create a bounded delegation without granting any new privilege.

        The effective tool set is the intersection of the specialist's declared
        tools, the caller's own grants and the explicitly requested tools. Any
        requested tool outside the caller's grants is a hard escalation error.
        """
        spec = self._specs.get(specialist)
        if spec is None:
            raise SpecialistNotRegistered(f"unregistered specialist: {specialist.value}")
        if caller not in _DELEGATING_ROLES:
            raise CallerNotPermitted(f"role '{caller.value}' may not delegate")
        if len(self._delegations) >= MAX_DELEGATIONS_PER_RUN:
            raise DelegationError(f"delegation bound of {MAX_DELEGATIONS_PER_RUN} reached")

        requested = frozenset(tools)
        caller_grants = frozenset(caller_granted_tools)
        escalation = requested - caller_grants
        if escalation:
            raise PrivilegeEscalation(
                f"caller lacks granted tools: {', '.join(sorted(escalation)[:4])}"
            )
        effective = frozenset(tool for tool in requested if tool in spec.allowed_tools)
        bounded_calls = min(max(0, max_calls), spec.max_tool_calls, MAX_TOOL_CALLS_PER_DELEGATION)
        delegation = Delegation(
            caller=caller,
            specialist=specialist,
            scope=scope,
            task_ids=list(task_ids)[:MAX_DELEGATIONS_PER_RUN],
            budget=ToolBudget(allowed_tools=effective, max_calls=bounded_calls),
        )
        self._delegations.append(delegation)
        return delegation
