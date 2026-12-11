"""P8-07: typed, bounded inter-agent handoffs."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from pydantic import ValidationError

from deep_research.core.agents.evaluation_agent import EvaluationResult
from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.domain.research.agent_message import (
    MAX_MESSAGES,
    AgentMessage,
    AgentRole,
    MessageBudgetExceeded,
    MessageKind,
    add_message,
    build_message,
    messages_for,
)
from deep_research.domain.research.research_state import ResearchState


def _state() -> ResearchState:
    return ResearchState(request_id=UUID(int=1))


def test_message_carries_sender_recipient_scope_and_payload() -> None:
    message = build_message(
        sender=AgentRole.EVALUATOR,
        recipient=AgentRole.PLANNER,
        kind=MessageKind.GAP_HANDOFF,
        scope="iteration-0",
        summary="  Evidence gaps handed to planner  ",
        payload={"gaps": ["pricing", "adoption"]},
        evidence_ids=["e-1"],
    )
    assert message.sender is AgentRole.EVALUATOR
    assert message.recipient is AgentRole.PLANNER
    assert message.kind is MessageKind.GAP_HANDOFF
    assert message.scope == "iteration-0"
    assert message.summary == "Evidence gaps handed to planner"
    assert message.payload == {"gaps": ["pricing", "adoption"]}
    assert message.evidence_ids == ["e-1"]


def test_message_rejects_secret_like_payload_and_blank_scope() -> None:
    with pytest.raises(ValidationError):
        build_message(
            sender=AgentRole.CRITIC,
            recipient=AgentRole.PLANNER,
            kind=MessageKind.CRITIQUE,
            scope="scope",
            summary="s",
            payload={"api_key": "should-not-appear"},
        )
    with pytest.raises(ValidationError):
        build_message(sender=AgentRole.CRITIC, recipient=AgentRole.PLANNER, kind=MessageKind.CRITIQUE, scope="   ", summary="s")


def test_message_bound_is_enforced() -> None:
    state = _state()
    message = build_message(sender=AgentRole.RESEARCHER, recipient=AgentRole.ANALYST, kind=MessageKind.RESULT, scope="s", summary="r")
    for _ in range(MAX_MESSAGES):
        add_message(state, message.model_copy(deep=True))
    assert len(state.messages) == MAX_MESSAGES
    with pytest.raises(MessageBudgetExceeded):
        add_message(state, message)


def test_messages_for_filters_by_recipient() -> None:
    state = _state()
    add_message(
        state,
        build_message(
            sender=AgentRole.RESEARCHER, recipient=AgentRole.ANALYST, kind=MessageKind.EVIDENCE_HANDOFF, scope="a", summary="one"
        ),
    )
    add_message(
        state,
        build_message(sender=AgentRole.EVALUATOR, recipient=AgentRole.PLANNER, kind=MessageKind.GAP_HANDOFF, scope="b", summary="two"),
    )
    assert len(messages_for(state, AgentRole.ANALYST)) == 1
    assert messages_for(state, AgentRole.PLANNER)[0].summary == "two"


def test_state_round_trip_preserves_messages_without_removing_existing_fields() -> None:
    state = _state()
    add_message(
        state,
        build_message(
            sender=AgentRole.RESEARCHER, recipient=AgentRole.ANALYST, kind=MessageKind.EVIDENCE_HANDOFF, scope="a", summary="one"
        ),
    )
    restored = ResearchState.model_validate(state.model_dump(mode="json"))
    assert isinstance(restored.messages[0], AgentMessage)
    assert restored.status_history == ["initialized"]
    assert "last_evaluation_gaps" in restored.model_dump()


def test_orchestrator_emits_typed_gap_handoff_on_continue() -> None:
    orch = MasterResearchOrchestrator(
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),
        MagicMock(),  # type: ignore[arg-type]
    )
    orch.research_state.status = "evaluating"
    asyncio.run(orch._handle_evaluation_result(EvaluationResult(decision="CONTINUE", confidence=0.6, gaps=["gap one", "gap two"])))
    handoffs = messages_for(orch.research_state, AgentRole.PLANNER)
    assert len(handoffs) == 1
    assert handoffs[0].kind is MessageKind.GAP_HANDOFF
    assert handoffs[0].payload["gaps"] == ["gap one", "gap two"]
