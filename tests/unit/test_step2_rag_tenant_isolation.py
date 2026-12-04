"""Step 2 / P0-1 / S-07 / D2: tenant-scoped RAG never falls back to the untenanted local index.

Also covers the research-service error handling around advisory RAG: a lost
tenant context (``PermissionError``) is re-raised, never swallowed into
"no RAG", and any other failure is recorded only by exception type. F-04: a
resume under a tenant-bound execution whose context was lost fails closed.
All offline: fake engines, fake RAG services, fake orchestrator.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from deep_research.api.research_service import ResearchApplication, ResearchSubmission
from deep_research.core.config import Settings
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchRequest
from deep_research.rag.config import RagSettings
from deep_research.rag.index import LocalIndex
from deep_research.rag.pg_store import PgVectorStore, RagStorageUnavailable, open_grounded_index
from deep_research.tenancy.context import (
    TenantContext,
    bind_tenant_context,
    reset_tenant_binding_required,
    reset_tenant_context,
    set_tenant_binding_required,
)
from tests.unit.test_rag_backend_policy import _Engine
from tests.unit.test_research_intelligence import make_snapshot


def _settings(tmp_path: Path, index: str) -> RagSettings:
    return RagSettings(_env_file=None, index_dir=str(tmp_path / "idx"), index=index, enabled=True)  # type: ignore[call-arg]


@contextmanager
def _bound(tenant_id: str) -> Iterator[None]:
    binding = bind_tenant_context(TenantContext(tenant_id=tenant_id, user_id="u1"))
    try:
        yield
    finally:
        reset_tenant_context(binding)


@contextmanager
def _lost_context() -> Iterator[None]:
    marker = set_tenant_binding_required()
    try:
        yield
    finally:
        reset_tenant_binding_required(marker)


# --- open_grounded_index policy ---------------------------------------------------------------


def test_legacy_auto_mode_may_still_use_local_index(tmp_path: Path) -> None:
    index, reason = open_grounded_index(_settings(tmp_path, "auto"), "m", engine=_Engine(vector=False, table=True))
    assert isinstance(index, LocalIndex)
    assert "using local index" in reason


def test_legacy_local_mode_unchanged(tmp_path: Path) -> None:
    index, reason = open_grounded_index(_settings(tmp_path, "local"), "m")
    assert isinstance(index, LocalIndex) and reason == "ADR_RAG_INDEX=local"


@pytest.mark.parametrize("engine", [_Engine(vector=False, table=True), _Engine(vector=True, table=False)])
def test_tenant_id_in_auto_mode_fails_closed_instead_of_local(tmp_path: Path, engine: Any) -> None:
    with pytest.raises(RagStorageUnavailable, match="tenant-scoped RAG"):
        open_grounded_index(_settings(tmp_path, "auto"), "m", engine=engine, tenant_id="tenant-a")


def test_tenant_id_in_local_mode_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(RagStorageUnavailable, match="no tenant isolation"):
        open_grounded_index(_settings(tmp_path, "local"), "m", tenant_id="tenant-a")


def test_bound_context_without_explicit_tenant_id_is_still_scoped(tmp_path: Path) -> None:
    """A caller that forgets ``tenant_id`` inside a bound request inherits the bound tenant."""
    with _bound("tenant-a"):
        with pytest.raises(RagStorageUnavailable):
            open_grounded_index(_settings(tmp_path, "auto"), "m", engine=_Engine(vector=False, table=True))
        index, _ = open_grounded_index(_settings(tmp_path, "auto"), "m", engine=_Engine(vector=True, table=True))
    assert isinstance(index, PgVectorStore)
    assert index.tenant_id == "tenant-a"


def test_lost_tenant_context_raises_permission_error(tmp_path: Path) -> None:
    with _lost_context():
        with pytest.raises(PermissionError):
            open_grounded_index(_settings(tmp_path, "auto"), "m", engine=_Engine(vector=True, table=True))


def test_tenant_scoped_pgvector_store_carries_the_tenant(tmp_path: Path) -> None:
    index, reason = open_grounded_index(_settings(tmp_path, "auto"), "m", engine=_Engine(vector=True, table=True),
                                        tenant_id="tenant-a")
    assert isinstance(index, PgVectorStore) and index.tenant_id == "tenant-a"
    assert reason == "pgvector (migration-backed)"


def test_failure_reason_never_leaks_the_url(tmp_path: Path) -> None:
    class _Leaky:
        def connect(self) -> Any:
            raise RuntimeError("connection to postgresql://user:s3cret@db.invalid:1/x refused")

    with pytest.raises(RagStorageUnavailable) as info:
        open_grounded_index(_settings(tmp_path, "auto"), "m", engine=_Leaky(), tenant_id="tenant-a")
    assert "s3cret" not in str(info.value) and "db.invalid" not in str(info.value)


# --- research service handling ----------------------------------------------------------------


class _Orchestrator:
    def __init__(self) -> None:
        self.state = ResearchState(request_id=uuid4(), status="completed")
        self.state.metadata["report"] = {"title": "t", "content": "c"}
        self.prior_work: list[str] = []
        self.step_gate: Any = None
        self.start_calls = 0
        self.resume_calls = 0

    async def start_research(self, request: ResearchRequest) -> ResearchState:
        self.start_calls += 1
        return self.state

    async def resume_research(self, session_id: UUID) -> ResearchState:
        self.resume_calls += 1
        return self.state


def _app(monkeypatch: pytest.MonkeyPatch, **settings: Any) -> tuple[ResearchApplication, _Orchestrator]:
    app = ResearchApplication(Settings(_env_file=None, **settings), session_repository=None)
    orchestrator = _Orchestrator()
    monkeypatch.setattr(app, "_build_orchestrator", lambda: orchestrator)
    return app, orchestrator


def _rag_env(monkeypatch: pytest.MonkeyPatch, *, context: bool, auto_index: bool) -> None:
    monkeypatch.setenv("ADR_RAG_ENABLED", "true")
    monkeypatch.setenv("ADR_RAG_RESEARCH_CONTEXT", "true" if context else "false")
    monkeypatch.setenv("ADR_RAG_AUTO_INDEX", "true" if auto_index else "false")


@pytest.mark.asyncio
async def test_advisory_rag_permission_error_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    _rag_env(monkeypatch, context=True, auto_index=False)

    def _build(*_a: Any, **_k: Any) -> None:
        raise PermissionError("tenant context required")

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)
    app, orchestrator = _app(monkeypatch)
    with _bound("tenant-a"):
        with pytest.raises(PermissionError):
            await app.submit(ResearchSubmission(objective="lost context"))
    assert orchestrator.start_calls == 0  # nothing ran on an unscoped fallback


@pytest.mark.asyncio
async def test_advisory_rag_storage_failure_is_recorded_without_details(monkeypatch: pytest.MonkeyPatch) -> None:
    _rag_env(monkeypatch, context=True, auto_index=False)

    def _build(*_a: Any, **_k: Any) -> None:
        raise RagStorageUnavailable("postgresql://user:s3cret@db.invalid/x unavailable")

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)
    app, orchestrator = _app(monkeypatch)
    with _bound("tenant-a"):
        response = await app.submit(ResearchSubmission(objective="storage down"))
    assert response.status == "completed"
    assert orchestrator.prior_work == []
    report = orchestrator.state.metadata["report"]
    assert report["rag_context_error"] == {"error_type": "RagStorageUnavailable"}
    assert "s3cret" not in repr(report)


@pytest.mark.asyncio
async def test_auto_index_permission_error_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    _rag_env(monkeypatch, context=False, auto_index=True)

    def _build(*_a: Any, **_k: Any) -> None:
        raise PermissionError("tenant context required")

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)
    app, _ = _app(monkeypatch)
    with _bound("tenant-a"):
        with pytest.raises(PermissionError):
            await app.submit(ResearchSubmission(objective="lost context at index time"))


@pytest.mark.asyncio
async def test_report_agent_rag_permission_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.api import research_service

    def _build(*_a: Any, **_k: Any) -> None:
        raise PermissionError("tenant context required")

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)
    with pytest.raises(PermissionError):
        research_service._rag_for_report_agent("tenant-a")

    def _down(*_a: Any, **_k: Any) -> None:
        raise RagStorageUnavailable("down")

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _down)
    assert research_service._rag_for_report_agent("tenant-a") is None  # no grounded context, never unscoped


# --- F-04 resume ownership --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resume_with_lost_tenant_context_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = make_snapshot(session_id=UUID(int=97_001), request_id=UUID(int=97_002))

    class _Repo:
        def session_tenant_id(self, session_id: UUID) -> str | None:
            raise AssertionError("ownership must not even be queried without a tenant")

    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=_Repo())
    orchestrator = _Orchestrator()
    submission = ResearchSubmission(objective="resume", resume_session_id=snapshot.state.id)
    with _lost_context():
        with pytest.raises(PermissionError):
            await app._resume_or_start(orchestrator, submission, ResearchRequest(objective="resume"))
    assert orchestrator.resume_calls == 0 and orchestrator.start_calls == 0


@pytest.mark.asyncio
async def test_resume_of_unknown_session_is_indistinguishable_from_foreign(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Repo:
        def session_tenant_id(self, session_id: UUID) -> str | None:
            return None  # unknown id or legacy NULL owner

    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=_Repo())
    orchestrator = _Orchestrator()
    submission = ResearchSubmission(objective="resume", resume_session_id=uuid4())
    with _bound("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant session access denied"):
            await app._resume_or_start(orchestrator, submission, ResearchRequest(objective="resume"))
    assert orchestrator.resume_calls == 0
