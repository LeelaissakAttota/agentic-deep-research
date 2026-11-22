"""P8-07: typed, bounded, traceable agent-to-agent messages.

Evaluation gap handoffs, research result handoffs and final report handoffs are
represented as explicit messages on ``ResearchState`` rather than read from
loose state fields. Messages are additive: the default research output is
unchanged and no existing state or report field is renamed or removed.

Pure domain contract — no network, model, database or I/O.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1.0"
TASK_ID = "P8-07"

#: Hard cap on messages retained on one research state.
MAX_MESSAGES = 60
MAX_SCOPE_CHARS = 200
MAX_SUMMARY_CHARS = 2000
MAX_PAYLOAD_ITEMS = 20
MAX_PAYLOAD_VALUE_CHARS = 500

_SECRET_KEY_PARTS = ("token", "password", "secret", "api_key", "apikey", "authorization", "credential")


class AgentRole(str, Enum):
    """Roles that may send or receive a message."""

    COORDINATOR = "coordinator"
    SUPERVISOR = "supervisor"
    PLANNER = "planner"
    RESEARCHER = "researcher"
    ANALYST = "analyst"
    EVALUATOR = "evaluator"
    CRITIC = "critic"
    REPORTER = "reporter"


class MessageKind(str, Enum):
    """Purpose of a handoff."""

    DELEGATION = "delegation"
    GAP_HANDOFF = "gap_handoff"
    CRITIQUE = "critique"
    EVIDENCE_HANDOFF = "evidence_handoff"
    RESULT = "result"


class MessageBudgetExceeded(RuntimeError):
    """Raised when a research state would exceed its bounded message log."""


class AgentMessage(BaseModel):
    """One validated inter-agent handoff."""

    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=uuid4, description="Stable message identifier")
    schema_version: str = Field(default=SCHEMA_VERSION, description="Contract version")
    sender: AgentRole
    recipient: AgentRole
    kind: MessageKind
    scope: str = Field(..., min_length=1, max_length=MAX_SCOPE_CHARS)
    summary: str = Field(..., min_length=1, max_length=MAX_SUMMARY_CHARS)
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list, max_length=MAX_PAYLOAD_ITEMS)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("scope", "summary")
    @classmethod
    def _single_line(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("message text must not be blank")
        return cleaned

    @field_validator("schema_version")
    @classmethod
    def _known_version(cls, value: str) -> str:
        if value != SCHEMA_VERSION:
            raise ValueError(f"unsupported message schema version: {value[:40]}")
        return value

    @field_validator("payload")
    @classmethod
    def _safe_payload(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > MAX_PAYLOAD_ITEMS:
            raise ValueError("message payload has too many fields")
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in _SECRET_KEY_PARTS):
                raise ValueError("message payload must not carry credential-like fields")
            if not isinstance(item, (str, int, float, bool, type(None), list)):
                raise ValueError("message payload values must be simple JSON-like values")
            if isinstance(item, list):
                if len(item) > MAX_PAYLOAD_ITEMS:
                    raise ValueError("message payload list is too long")
                if any(not isinstance(entry, str) or len(entry) > MAX_PAYLOAD_VALUE_CHARS for entry in item):
                    raise ValueError("message payload list entries must be bounded strings")
            if isinstance(item, str) and len(item) > MAX_PAYLOAD_VALUE_CHARS:
                raise ValueError("message payload string is too long")
        return value

    @field_validator("evidence_ids")
    @classmethod
    def _bounded_ids(cls, value: list[str]) -> list[str]:
        if any(not isinstance(item, str) or len(item) > MAX_PAYLOAD_VALUE_CHARS for item in value):
            raise ValueError("evidence identifiers must be bounded strings")
        return value


def build_message(
    *,
    sender: AgentRole,
    recipient: AgentRole,
    kind: MessageKind,
    scope: str,
    summary: str,
    payload: dict[str, Any] | None = None,
    evidence_ids: list[str] | None = None,
) -> AgentMessage:
    """Build a validated message from explicit handoff fields."""
    return AgentMessage(
        sender=sender,
        recipient=recipient,
        kind=kind,
        scope=scope,
        summary=summary,
        payload=payload or {},
        evidence_ids=evidence_ids or [],
    )


def add_message(
    state: Any,
    message: AgentMessage,
    *,
    max_messages: int = MAX_MESSAGES,
) -> AgentMessage:
    """Append a message to a ``ResearchState`` with a hard bound.

    ``state`` is typed as ``Any`` to avoid an import cycle with ``ResearchState``
    (which imports this module). The attribute is validated at runtime.
    """
    if max_messages < 1:
        raise ValueError("max_messages must be at least 1")
    messages = getattr(state, "messages", None)
    if not isinstance(messages, list):
        raise TypeError("state does not carry a message log")
    if len(messages) >= max_messages:
        raise MessageBudgetExceeded(f"message bound of {max_messages} reached")
    messages.append(message)
    return message


def messages_for(state: Any, recipient: AgentRole) -> list[AgentMessage]:
    """Return the bounded, ordered messages addressed to one role."""
    messages = getattr(state, "messages", None)
    if not isinstance(messages, list):
        return []
    return [item for item in messages if isinstance(item, AgentMessage) and item.recipient == recipient]
