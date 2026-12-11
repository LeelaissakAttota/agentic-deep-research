"""P8-02: bounded specialist delegation with no privilege escalation."""

from __future__ import annotations

import pytest

from deep_research.core.agents.coordination import (
    CallerNotPermitted,
    PrivilegeEscalation,
    SpecialistNotRegistered,
    SpecialistRegistry,
    SpecialistSpec,
    ToolBudgetExceeded,
    ToolNotAllowed,
)
from deep_research.domain.research.agent_message import AgentRole


def _registry() -> SpecialistRegistry:
    return SpecialistRegistry(
        [
            SpecialistSpec(
                role=AgentRole.RESEARCHER,
                description="Gather evidence",
                allowed_tools=frozenset({"web_search", "pdf_read"}),
                max_tool_calls=2,
            ),
            SpecialistSpec(role=AgentRole.ANALYST, description="Synthesise evidence"),
        ]
    )


def test_delegation_has_explicit_scope_and_bounded_tool_budget() -> None:
    delegation = _registry().delegate(
        caller=AgentRole.COORDINATOR,
        specialist=AgentRole.RESEARCHER,
        scope="pricing research",
        tools=["web_search", "pdf_read", "unknown_tool"],
        caller_granted_tools=["web_search", "pdf_read", "unknown_tool"],
        max_calls=10,
        task_ids=["t1"],
    )
    assert delegation.scope == "pricing research"
    assert delegation.budget.allowed_tools == frozenset({"web_search", "pdf_read"})
    assert delegation.budget.max_calls == 2  # capped by the specialist spec
    delegation.use_tool("web_search")
    assert delegation.budget.remaining == 1
    assert delegation.as_dict()["calls_used"] == 1


def test_tool_budget_and_allowlist_are_enforced() -> None:
    delegation = _registry().delegate(
        caller=AgentRole.COORDINATOR,
        specialist=AgentRole.RESEARCHER,
        scope="s",
        tools=["web_search"],
        caller_granted_tools=["web_search"],
        max_calls=1,
    )
    delegation.use_tool("web_search")
    with pytest.raises(ToolBudgetExceeded):
        delegation.use_tool("web_search")
    with pytest.raises(ToolNotAllowed):
        delegation.use_tool("pdf_read")


def test_no_privilege_escalation_beyond_caller_grants() -> None:
    with pytest.raises(PrivilegeEscalation):
        _registry().delegate(
            caller=AgentRole.COORDINATOR,
            specialist=AgentRole.RESEARCHER,
            scope="s",
            tools=["secret_tool"],
            caller_granted_tools=["web_search"],
        )


def test_unregistered_specialist_and_unpermitted_caller_are_rejected() -> None:
    with pytest.raises(SpecialistNotRegistered):
        _registry().delegate(
            caller=AgentRole.COORDINATOR,
            specialist=AgentRole.REPORTER,
            scope="s",
            tools=[],
            caller_granted_tools=[],
        )
    with pytest.raises(CallerNotPermitted):
        _registry().delegate(
            caller=AgentRole.ANALYST,
            specialist=AgentRole.RESEARCHER,
            scope="s",
            tools=[],
            caller_granted_tools=[],
        )


def test_delegations_are_traceable_and_bounded() -> None:
    registry = _registry()
    first = registry.delegate(
        caller=AgentRole.SUPERVISOR, specialist=AgentRole.RESEARCHER, scope="one", tools=["web_search"], caller_granted_tools=["web_search"]
    )
    assert registry.delegations == (first,)
    trace = first.as_dict()
    assert trace["caller"] == "supervisor" and trace["specialist"] == "researcher"
    assert "web_search" in trace["allowed_tools"]
    with pytest.raises(ValueError):
        registry.register(SpecialistSpec(role=AgentRole.RESEARCHER, description="duplicate"))
