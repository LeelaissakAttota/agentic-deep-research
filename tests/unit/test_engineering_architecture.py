"""Regression tests for audit findings A-08, A-11 and A-12 (engineering architecture)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from deep_research.api.research_service import (
    HumanApprovalGate,
    ResearchApplication,
    ResearchSubmission,
)
from deep_research.core.config import Settings
from deep_research.core.orchestration.supervisor import (
    ALL_TOOLS,
    SafetySupervisor,
    ToolPermissionDenied,
    researcher_permissions,
    researcher_tool_allowlist,
)
from deep_research.domain.research.agent_message import AgentRole
from deep_research.persistence.contracts import (
    PersistenceConflictError,
    PersistenceNotFoundError,
)
from deep_research.persistence.ephemeral import EphemeralSessionRepository
from deep_research.persistence.factory import build_ephemeral_session_repository
from deep_research.persistence.sqlalchemy_repository import DatabaseConfigurationError
from deep_research.tools.registry import (
    SOURCE_TOOL_IDS,
    ToolRegistry,
    build_source_tools,
    build_source_tools_from_registry,
    source_tool_registry,
)
from tests.unit.test_research_intelligence import make_snapshot


# ---------------------------------------------------------------------------
# A-08 — opt-in human gate + explicit researcher allowlist
# ---------------------------------------------------------------------------

def test_safety_defaults_are_disabled() -> None:
    settings = Settings(_env_file=None)
    assert settings.agent_human_approval_enabled is False
    assert settings.agent_supervisor_enabled is False
    assert settings.ephemeral_session_repository is False


def test_effective_gate_precedence_and_default_none() -> None:
    plain = ResearchApplication(Settings(_env_file=None))
    assert plain._effective_step_gate(None) is None

    explicit = HumanApprovalGate()
    assert plain._effective_step_gate(explicit) is explicit

    injected = HumanApprovalGate()
    with_injected = ResearchApplication(Settings(_env_file=None), step_gate=injected)
    assert with_injected._effective_step_gate(None) is injected
    assert with_injected._effective_step_gate(explicit) is explicit  # explicit still wins

    opted_in = ResearchApplication(Settings(_env_file=None, agent_human_approval_enabled=True))
    gate = opted_in._effective_step_gate(None)
    assert isinstance(gate, HumanApprovalGate)
    assert gate.approver is None  # no callback => fail closed, never auto-approve


@pytest.mark.asyncio
async def test_human_gate_calls_approver_and_never_auto_approves() -> None:
    calls: list[tuple[str, str, dict[str, object]]] = []

    def approver(kind: str, name: str, inputs: dict[str, object]) -> bool:
        calls.append((kind, name, dict(inputs)))
        return name == "allowed"

    gate = HumanApprovalGate(approver)
    allowed = await gate.before("task", "allowed", {"query": "q"})
    assert allowed.approved is True and allowed.inputs == {"query": "q"}
    denied = await gate.before("task", "rejected", {})
    assert denied.approved is False
    assert [(c[0], c[1]) for c in calls] == [("task", "allowed"), ("task", "rejected")]
    await gate.after(denied, ok=False, error="rejected by operator")
    assert gate.decisions[-1]["error"] == "rejected by operator"
    assert (await HumanApprovalGate().before("task", "anything", {})).approved is False


@pytest.mark.asyncio
async def test_human_gate_supports_async_approver() -> None:
    async def approver(kind: str, name: str, inputs: dict[str, object]) -> bool:
        return name == "plan"

    gate = HumanApprovalGate(approver)
    assert (await gate.before("phase", "plan", {})).approved is True
    assert (await gate.before("phase", "report", {})).approved is False


@pytest.mark.asyncio
async def test_submit_wires_opt_in_gate_to_orchestrator() -> None:
    captured: dict[str, object] = {}

    class FakeOrchestrator:
        step_gate: object = None

        async def start_research(self, request: object) -> object:  # type: ignore[no-untyped-def]
            from deep_research.domain.research.research_state import ResearchState

            captured["gate"] = self.step_gate
            return ResearchState(  # type: ignore[attr-defined]
                request_id=request.id,  # type: ignore[attr-defined]
                status="completed",
                metadata={"report": {"title": "offline"}},
            )

    app = ResearchApplication(
        Settings(_env_file=None, agent_human_approval_enabled=True),
        approval_callback=lambda *_: True,
    )
    app._build_orchestrator = lambda: FakeOrchestrator()  # type: ignore[assignment]
    response = await app.submit(ResearchSubmission(objective="deterministic question"))
    assert response.status == "completed"
    assert isinstance(captured["gate"], HumanApprovalGate)


def test_researcher_permissions_are_explicit_not_wildcard() -> None:
    # Direct/default SafetySupervisor() callers keep the legacy wildcard (backward compatible).
    SafetySupervisor().check_tool_permission(AgentRole.RESEARCHER, "any_legacy_tool")
    narrow = SafetySupervisor(permissions=researcher_permissions())
    narrow.check_tool_permission(AgentRole.RESEARCHER, "web_search")
    narrow.check_tool_permission(AgentRole.RESEARCHER, "academic_search")
    with pytest.raises(ToolPermissionDenied):
        narrow.check_tool_permission(AgentRole.RESEARCHER, "unregistered_tool")
    assert ALL_TOOLS not in researcher_permissions()[AgentRole.RESEARCHER]


def test_researcher_allowlist_matches_registry_policy() -> None:
    allowlist = researcher_tool_allowlist()
    assert set(SOURCE_TOOL_IDS) <= allowlist
    assert "web_search" in allowlist
    # The live web tools are registered under their real ids, not the planner
    # labels; the narrow policy must permit both.
    assert {"live_web_search", "live_web_fetch"} <= allowlist
    assert ALL_TOOLS not in allowlist
    assert "extra_tool" not in allowlist
    assert "extra_tool" in researcher_tool_allowlist(["extra_tool"])


def test_opted_in_supervisor_uses_narrow_permissions() -> None:
    app = ResearchApplication(
        Settings(_env_file=None, agent_supervisor_enabled=True, ephemeral_session_repository=True)
    )
    supervisor = app._build_orchestrator().supervisor
    assert isinstance(supervisor, SafetySupervisor)
    supervisor.check_tool_permission(AgentRole.RESEARCHER, "web_search")
    with pytest.raises(ToolPermissionDenied):
        supervisor.check_tool_permission(AgentRole.RESEARCHER, "unregistered_tool")


# ---------------------------------------------------------------------------
# A-11 — live source tools built through ToolRegistry, stable IDs
# ---------------------------------------------------------------------------

def test_source_tools_are_built_through_registry_with_stable_ids() -> None:
    ids = ["youtube_transcript", "academic_search"]
    registry = source_tool_registry(ids)
    assert set(registry.list_tools()) == set(ids)
    built = build_source_tools_from_registry(ids, registry=registry)
    legacy = build_source_tools(ids)
    assert list(built) == ids == list(legacy)  # stable ids and policy order
    assert [type(t) for t in built.values()] == [type(t) for t in legacy.values()]
    assert isinstance(built["academic_search"], type(legacy["academic_search"]))


def test_registry_lookup_is_actually_used(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    registry = source_tool_registry(["academic_search"])
    original = ToolRegistry.get

    def spy(self: ToolRegistry, identifier: str) -> object:
        seen.append(identifier)
        return original(self, identifier)

    monkeypatch.setattr(ToolRegistry, "get", spy)
    built = build_source_tools_from_registry(["academic_search"], registry=registry)
    assert list(built) == ["academic_search"]
    assert seen == ["academic_search"]


def test_live_application_routes_source_tools_through_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []
    real = build_source_tools_from_registry

    def spy(enabled: list[str] | None = None, *, registry: ToolRegistry | None = None) -> dict[str, Any]:
        seen.append(list(enabled or []))
        return real(enabled, registry=registry)  # type: ignore[return-value]

    monkeypatch.setattr("deep_research.tools.registry.build_source_tools_from_registry", spy)
    app = ResearchApplication(
        Settings(_env_file=None, research_mode="live", live_source_tools="reddit_search")
    )
    agent = app._build_research_agent()
    assert list(agent.source_tools) == ["reddit_search"]  # type: ignore[attr-defined]
    assert seen == [["reddit_search"]]


# ---------------------------------------------------------------------------
# A-12 — explicitly opt-in ephemeral repository, PostgreSQL mandatory by default
# ---------------------------------------------------------------------------

def test_default_repository_still_selects_postgresql(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.persistence import factory

    calls: list[str] = []

    def refusing_pg(database_url: str | None = None) -> object:
        calls.append("postgresql")
        raise DatabaseConfigurationError("no database", error_code="database_not_configured")

    monkeypatch.setattr(factory, "build_session_repository", refusing_pg)
    app = ResearchApplication(Settings(_env_file=None))
    with pytest.raises(DatabaseConfigurationError):
        _ = app.session_repository
    assert calls == ["postgresql"]


def test_ephemeral_repository_is_explicit_opt_in() -> None:
    assert isinstance(build_ephemeral_session_repository(), EphemeralSessionRepository)
    app = ResearchApplication(Settings(_env_file=None, ephemeral_session_repository=True))
    assert isinstance(app.session_repository, EphemeralSessionRepository)


def test_ephemeral_repository_rejected_for_live_mode() -> None:
    app = ResearchApplication(
        Settings(_env_file=None, ephemeral_session_repository=True, research_mode="live")
    )
    with pytest.raises(DatabaseConfigurationError):
        _ = app.session_repository


@pytest.mark.asyncio
async def test_offline_run_uses_ephemeral_repository_without_postgres() -> None:
    app = ResearchApplication(Settings(_env_file=None, ephemeral_session_repository=True))
    response = await app.submit(ResearchSubmission(objective="deterministic offline question"))
    assert response.report is not None
    assert isinstance(app.session_repository, EphemeralSessionRepository)
    assert app.get(response.session_id) is not None


def test_ephemeral_repository_roundtrip_is_isolated_and_tokened() -> None:
    repo = EphemeralSessionRepository()
    snapshot = make_snapshot()
    with pytest.raises(PersistenceNotFoundError):
        repo.load_session(snapshot.state.id)
    repo.save_session(snapshot)
    assert repo.session_saved_at(snapshot.state.id) == snapshot.saved_at.isoformat()
    loaded = repo.load_session(snapshot.state.id)
    assert loaded.state.status == snapshot.state.status
    loaded.state.metadata["injected"] = True
    assert "injected" not in repo.load_session(snapshot.state.id).state.metadata


def test_ephemeral_repository_preserves_immutable_history() -> None:
    repo = EphemeralSessionRepository()
    snapshot = make_snapshot()
    repo.save_session(snapshot)
    rewritten = snapshot.model_copy(deep=True)
    rewritten.sources = []
    with pytest.raises(PersistenceConflictError):
        repo.save_session(rewritten)


def test_ephemeral_repository_is_bounded_and_deletable() -> None:
    repo = EphemeralSessionRepository(max_sessions=2)
    snapshots = [
        make_snapshot(session_id=UUID(int=2001 + i), request_id=UUID(int=3001 + i))
        for i in range(3)
    ]
    for snapshot in snapshots:
        repo.save_session(snapshot)
    kept = {item.state.id for item in repo.list_sessions()}
    assert len(kept) == 2 and snapshots[0].state.id not in kept
    assert repo.delete_session(snapshots[1].state.id) is True
    assert repo.delete_session(snapshots[1].state.id) is False
    assert len(repo.list_sessions()) == 1
