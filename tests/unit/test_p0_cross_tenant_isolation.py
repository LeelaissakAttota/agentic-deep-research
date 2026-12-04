"""P0-1 regression tests: tenant-aware prior-work RAG and resume ownership."""

from __future__ import annotations

from contextlib import contextmanager
import time
from typing import Any, Iterator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deep_research.api.error_handlers import install_error_handlers
from deep_research.api.research_service import _CacheEntry, ResearchApplication, ResearchSubmission
from deep_research.core.config import Settings
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchRequest
from deep_research.rag.chunking import Chunk
from deep_research.rag.service import Hit
from deep_research.tenancy.context import (
    TenantContext,
    bind_tenant_context,
    require_tenant_id,
    reset_tenant_binding_required,
    reset_tenant_context,
    set_tenant_binding_required,
    set_tenant_context,
)
from tests.unit.test_research_intelligence import make_snapshot


@contextmanager
def _tenant(tenant_id: str) -> Iterator[None]:
    token = set_tenant_context(TenantContext(tenant_id=tenant_id, user_id="user-1"))
    try:
        yield
    finally:
        reset_tenant_context(token)


class _FakeOrchestrator:
    """Minimal orchestrator that records start/resume calls without running agents."""

    def __init__(self, state: ResearchState) -> None:
        self.state = state
        self.prior_work: list[str] = []
        self.step_gate: Any = None
        self.start_calls: list[ResearchRequest] = []
        self.resume_calls: list[UUID] = []

    async def start_research(self, request: ResearchRequest) -> ResearchState:
        self.start_calls.append(request)
        return self.state

    async def resume_research(self, session_id: UUID) -> ResearchState:
        self.resume_calls.append(session_id)
        return self.state


class _FakeRagService:
    """Tenant-aware test double for the grounded RAG service."""

    def __init__(self, tenant_id: str | None) -> None:
        self.tenant_id = tenant_id
        self.indexed: list[tuple[str, str | None]] = []

    def search(self, query: str) -> list[Hit]:
        # An unscoped service is deliberately treated like tenant B's view so
        # the regression fails if the caller stops passing the tenant id.
        visible_tenant = self.tenant_id or "tenant-b"
        text = "tenant-a prior finding" if visible_tenant == "tenant-a" else "tenant-b secret"
        chunk = Chunk(
            chunk_id=f"chunk-{visible_tenant}",
            run_id=f"run-{visible_tenant}",
            kind="report",
            ord=0,
            text=text,
        )
        return [Hit(chunk=chunk, score=1.0, bm25=1.0, cosine=1.0, overlap=1.0)]

    def index_report(self, run_id: str, report: dict[str, Any], *, title: str = "", force: bool = False) -> int:
        self.indexed.append((run_id, self.tenant_id))
        return 1


class _OwnerRepo:
    """Repository double exposing the same ownership hook used by production."""

    def __init__(self, snapshot: Any, owner: str | None) -> None:
        self.snapshot = snapshot
        self.owner = owner
        self.loads = 0

    def load_session(self, session_id: UUID) -> Any:
        self.loads += 1
        return self.snapshot

    def session_tenant_id(self, session_id: UUID) -> str | None:
        return self.owner

    def session_saved_at(self, session_id: UUID) -> str:
        return self.snapshot.saved_at.isoformat()


def _app_with_orchestrator(monkeypatch: pytest.MonkeyPatch, app: ResearchApplication) -> _FakeOrchestrator:
    orchestrator = _FakeOrchestrator(ResearchState(request_id=uuid4(), status="completed"))
    monkeypatch.setattr(app, "_build_orchestrator", lambda: orchestrator)
    return orchestrator


@pytest.mark.asyncio
async def test_submit_prior_work_rag_is_tenant_scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_RAG_ENABLED", "true")
    monkeypatch.setenv("ADR_RAG_RESEARCH_CONTEXT", "true")
    monkeypatch.setenv("ADR_RAG_AUTO_INDEX", "false")

    builder_tenants: list[str | None] = []
    service = _FakeRagService("tenant-a")

    def _build(settings: Any, **kwargs: Any) -> _FakeRagService:
        builder_tenants.append(kwargs.get("tenant_id"))
        service.tenant_id = kwargs.get("tenant_id")
        return service

    def _unexpected_build_service(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("submit must not use the tenant-blind build_service()")

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)
    monkeypatch.setattr("deep_research.rag.service.build_service", _unexpected_build_service)

    app = ResearchApplication(Settings(_env_file=None), session_repository=None)
    orchestrator = _app_with_orchestrator(monkeypatch, app)

    with _tenant("tenant-a"):
        response = await app.submit(ResearchSubmission(objective="prior work isolation"))

    assert response.status == "completed"
    assert builder_tenants == ["tenant-a"]
    assert orchestrator.prior_work == ["[prior run run-tenant-a] tenant-a prior finding (advisory, not evidence)"]
    assert "tenant-b secret" not in "\n".join(orchestrator.prior_work)


@pytest.mark.asyncio
async def test_submit_auto_index_records_the_current_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_RAG_ENABLED", "true")
    monkeypatch.setenv("ADR_RAG_RESEARCH_CONTEXT", "false")
    monkeypatch.setenv("ADR_RAG_AUTO_INDEX", "true")

    builder_tenants: list[str | None] = []
    service = _FakeRagService(None)

    def _build(settings: Any, **kwargs: Any) -> _FakeRagService:
        builder_tenants.append(kwargs.get("tenant_id"))
        service.tenant_id = kwargs.get("tenant_id")
        return service

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)

    app = ResearchApplication(Settings(_env_file=None), session_repository=None)
    orchestrator = _app_with_orchestrator(monkeypatch, app)
    orchestrator.state.metadata["report"] = {"title": "tenant report", "content": "scoped report evidence"}

    with _tenant("tenant-a"):
        response = await app.submit(ResearchSubmission(objective="auto index isolation"))

    assert response.status == "completed"
    assert builder_tenants == ["tenant-a"]
    assert service.indexed and service.indexed[0][1] == "tenant-a"


def test_same_tenant_cache_read_succeeds_and_cross_tenant_cache_read_is_denied() -> None:
    snapshot = make_snapshot(session_id=UUID(int=92_001), request_id=UUID(int=92_002))
    repo = _OwnerRepo(snapshot, owner="tenant-a")
    app = ResearchApplication(Settings(_env_file=None), session_repository=repo)
    session_id = snapshot.state.id

    with _tenant("tenant-a"):
        assert app.get(session_id) is not None
        assert app.get(session_id) is not None  # warm cache path

    with _tenant("tenant-b"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            app.get(session_id)


@pytest.mark.asyncio
async def test_resume_denies_cross_tenant_session_without_running_or_overwriting() -> None:
    snapshot = make_snapshot(session_id=UUID(int=93_001), request_id=UUID(int=93_002))
    repo = _OwnerRepo(snapshot, owner="tenant-b")
    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=repo)
    orchestrator = _FakeOrchestrator(snapshot.state)
    submission = ResearchSubmission(objective="resume attempt", resume_session_id=snapshot.state.id)

    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            await app._resume_or_start(orchestrator, submission, ResearchRequest(objective="resume attempt"))

    assert orchestrator.resume_calls == []
    assert orchestrator.start_calls == []


@pytest.mark.asyncio
async def test_resume_allows_same_tenant_session() -> None:
    snapshot = make_snapshot(session_id=UUID(int=94_001), request_id=UUID(int=94_002))
    repo = _OwnerRepo(snapshot, owner="tenant-a")
    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=repo)
    orchestrator = _FakeOrchestrator(snapshot.state)
    submission = ResearchSubmission(objective="resume attempt", resume_session_id=snapshot.state.id)

    with _tenant("tenant-a"):
        state = await app._resume_or_start(orchestrator, submission, ResearchRequest(objective="resume attempt"))

    assert state is snapshot.state
    assert orchestrator.resume_calls == [snapshot.state.id]


@pytest.mark.asyncio
async def test_cached_session_cannot_be_used_to_bypass_resume_ownership(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = make_snapshot(session_id=UUID(int=95_001), request_id=UUID(int=95_002))
    repo = _OwnerRepo(snapshot, owner="tenant-a")
    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=repo)
    orchestrator = _app_with_orchestrator(monkeypatch, app)

    with _tenant("tenant-a"):
        assert app.get(snapshot.state.id) is not None  # warm the tenant-a cache entry

    submission = ResearchSubmission(objective="resume attempt", resume_session_id=snapshot.state.id)
    with _tenant("tenant-b"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            await app.submit(submission)

    assert orchestrator.resume_calls == []
    assert orchestrator.start_calls == []


class _UnknownRepo:
    """Repository double whose id has no row (no owner, no checkpoint)."""

    def load_session(self, session_id: UUID) -> Any:
        from deep_research.persistence.contracts import PersistenceNotFoundError

        raise PersistenceNotFoundError("session not found", error_code="session_not_found")

    def session_tenant_id(self, session_id: UUID) -> str | None:
        return None

    def session_saved_at(self, session_id: UUID) -> str:
        return "1970-01-01T00:00:00+00:00"


# --- D1: fail closed when a tenant-bound execution loses its context ---------


def test_tenant_bound_execution_without_context_fails_closed() -> None:
    token = set_tenant_binding_required()
    try:
        with pytest.raises(PermissionError, match="tenant context required"):
            require_tenant_id()
    finally:
        reset_tenant_binding_required(token)


def test_low_level_context_set_is_not_treated_as_tenant_bound() -> None:
    """Direct ``set_tenant_context`` keeps legacy opt-in behaviour for tests/callers."""
    token = set_tenant_context(TenantContext(tenant_id="tenant-a"))
    try:
        assert require_tenant_id() == "tenant-a"
    finally:
        reset_tenant_context(token)


def test_bind_then_reset_restores_legacy_mode() -> None:
    binding = bind_tenant_context(TenantContext(tenant_id="tenant-a"))
    try:
        assert require_tenant_id() == "tenant-a"
    finally:
        reset_tenant_context(binding)
    # After unbinding, an unmarked execution is legacy again (no fail-closed error).
    assert require_tenant_id() is None


@pytest.mark.asyncio
async def test_rag_retrieval_without_context_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_RAG_ENABLED", "true")
    monkeypatch.setenv("ADR_RAG_RESEARCH_CONTEXT", "true")
    monkeypatch.setenv("ADR_RAG_AUTO_INDEX", "false")

    built: list[dict[str, Any]] = []

    def _build(*_args: Any, **kwargs: Any) -> _FakeRagService:
        built.append(kwargs)
        return _FakeRagService(kwargs.get("tenant_id"))

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)

    app = ResearchApplication(Settings(_env_file=None), session_repository=None)
    orchestrator = _app_with_orchestrator(monkeypatch, app)

    token = set_tenant_binding_required()
    try:
        with pytest.raises(PermissionError, match="tenant context required"):
            await app.submit(ResearchSubmission(objective="must not run unscoped"))
    finally:
        reset_tenant_binding_required(token)

    assert built == []
    assert orchestrator.start_calls == []
    assert orchestrator.resume_calls == []


# --- D2: cache entries can never bypass ownership ---------------------------


def _warm_entry(app: ResearchApplication, snapshot: Any, tenant_id: str | None) -> None:
    app._states[snapshot.state.id] = _CacheEntry(
        snapshot.state.model_copy(deep=True),
        snapshot.saved_at.isoformat(),
        time.monotonic(),
        tenant_id,
    )


def test_null_owner_cache_entry_is_denied_for_tenant_caller() -> None:
    snapshot = make_snapshot(session_id=UUID(int=96_001), request_id=UUID(int=96_002))
    repo = _OwnerRepo(snapshot, owner="tenant-a")
    app = ResearchApplication(Settings(_env_file=None), session_repository=repo)
    _warm_entry(app, snapshot, tenant_id=None)  # legacy entry written before tenancy

    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            app.get(snapshot.state.id)


def test_foreign_tenant_cache_entry_is_denied() -> None:
    snapshot = make_snapshot(session_id=UUID(int=97_001), request_id=UUID(int=97_002))
    repo = _OwnerRepo(snapshot, owner="tenant-a")
    app = ResearchApplication(Settings(_env_file=None), session_repository=repo)
    _warm_entry(app, snapshot, tenant_id="tenant-b")

    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            app.get(snapshot.state.id)


def test_cache_hit_revalidates_repository_ownership() -> None:
    """A cache entry must not outlive an ownership change (D2 cache bypass)."""
    snapshot = make_snapshot(session_id=UUID(int=98_001), request_id=UUID(int=98_002))
    repo = _OwnerRepo(snapshot, owner="tenant-a")
    app = ResearchApplication(Settings(_env_file=None), session_repository=repo)

    with _tenant("tenant-a"):
        assert app.get(snapshot.state.id) is not None  # warm tenant-a entry

    repo.owner = "tenant-b"
    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            app.get(snapshot.state.id)


def test_repository_without_ownership_hook_is_denied_for_tenant_caller() -> None:
    snapshot = make_snapshot(session_id=UUID(int=99_001), request_id=UUID(int=99_002))
    app = ResearchApplication(Settings(_env_file=None), session_repository=None)
    _warm_entry(app, snapshot, tenant_id="tenant-a")

    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            app.get(snapshot.state.id)


def test_unknown_session_is_indistinguishable_from_foreign_for_tenant() -> None:
    """Unknown ids must not be enumerable: both unknown and foreign are 403."""
    repo = _UnknownRepo()
    app = ResearchApplication(Settings(_env_file=None), session_repository=repo)

    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            app.get(UUID(int=100_001))


@pytest.mark.asyncio
async def test_resume_denies_legacy_null_owner_under_active_tenant() -> None:
    snapshot = make_snapshot(session_id=UUID(int=101_001), request_id=UUID(int=101_002))
    repo = _OwnerRepo(snapshot, owner=None)  # legacy/NULL-owned checkpoint
    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=repo)
    orchestrator = _FakeOrchestrator(snapshot.state)
    submission = ResearchSubmission(objective="resume attempt", resume_session_id=snapshot.state.id)

    with _tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            await app._resume_or_start(orchestrator, submission, ResearchRequest(objective="resume attempt"))

    assert orchestrator.resume_calls == []
    assert orchestrator.start_calls == []
    assert repo.loads == 0  # denied before any payload load/overwrite


@pytest.mark.asyncio
async def test_legacy_unbound_resume_still_works() -> None:
    snapshot = make_snapshot(session_id=UUID(int=102_001), request_id=UUID(int=102_002))
    repo = _OwnerRepo(snapshot, owner=None)
    app = ResearchApplication(Settings(_env_file=None, resume_from_checkpoint=True), session_repository=repo)
    orchestrator = _FakeOrchestrator(snapshot.state)
    submission = ResearchSubmission(objective="resume attempt", resume_session_id=snapshot.state.id)

    state = await app._resume_or_start(orchestrator, submission, ResearchRequest(objective="resume attempt"))

    assert state is snapshot.state
    assert orchestrator.resume_calls == [snapshot.state.id]
    assert orchestrator.start_calls == []


# --- D3: tenant denials map to a non-enumerating 403 ------------------------


def test_permission_error_maps_to_generic_403() -> None:
    app = FastAPI()
    install_error_handlers(app)
    secret_session = "group-42-session-7"

    @app.get("/research/{session_id}")
    async def _read(session_id: str) -> dict[str, str]:
        raise PermissionError(f"cross-tenant session access denied: {secret_session}")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(f"/research/{secret_session}")

    assert response.status_code == 403
    assert response.json() == {"detail": "permission denied"}
    assert secret_session not in response.text
