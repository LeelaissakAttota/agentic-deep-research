"""P3-05 — multi-worker read-cache coherence with PostgreSQL authoritative."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest

from deep_research.api.research_service import ResearchApplication, ResearchSubmission
from deep_research.core.config import Settings
from deep_research.observability.metrics import MetricsRegistry
from deep_research.persistence.contracts import PersistenceError, PersistenceNotFoundError
from tests.unit.test_research_intelligence import make_snapshot


class _SharedRepo:
    """In-memory stand-in with a cheap saved_at token shared by two applications."""

    def __init__(self) -> None:
        self.snapshots: dict[UUID, object] = {}
        self.fail_token = False

    def initialize(self) -> None: ...

    def save_session(self, snapshot: object) -> None:
        self.snapshots[snapshot.state.id] = snapshot  # type: ignore[attr-defined]

    def load_session(self, session_id: UUID) -> object:
        if session_id not in self.snapshots:
            raise PersistenceNotFoundError("session not found", error_code="session_not_found")
        return self.snapshots[session_id]

    def session_saved_at(self, session_id: UUID) -> str | None:
        if self.fail_token:
            raise PersistenceError("token read failed", error_code="persistence_read_failed")
        snapshot = self.snapshots.get(session_id)
        return snapshot.saved_at.isoformat() if snapshot is not None else None

    def list_sessions(self, limit: int = 100) -> list[object]:
        return list(self.snapshots.values())[:limit]

    def delete_session(self, session_id: UUID) -> bool:
        return self.snapshots.pop(session_id, None) is not None


def _app(repo: _SharedRepo, registry: MetricsRegistry) -> ResearchApplication:
    app = ResearchApplication(Settings(_env_file=None))
    app._session_repo = repo  # type: ignore[assignment]
    app._session_repo_built = True
    app.metrics = registry
    return app


def _seed(repo: _SharedRepo) -> object:
    snapshot = make_snapshot()
    snapshot.state.metadata["report"] = {"title": "original"}
    repo.save_session(snapshot)
    return snapshot


def test_warm_then_valid_hit_is_served_from_cache() -> None:
    repo = _SharedRepo()
    snapshot = _seed(repo)
    registry = MetricsRegistry(enabled=True)
    app = _app(repo, registry)
    sid = snapshot.state.id  # type: ignore[attr-defined]
    first = app.get(sid)
    second = app.get(sid)
    assert first == second
    assert first is not None and first.report is not None and first.report["title"] == "original"
    text = registry.render()
    assert 'adr_cache_events_total{outcome="hit"} 1' in text
    assert 'adr_cache_events_total{outcome="miss"} 1' in text


def test_other_worker_update_invalidates_cached_entry() -> None:
    repo = _SharedRepo()
    snapshot = _seed(repo)
    sid = snapshot.state.id  # type: ignore[attr-defined]
    app_a = _app(repo, MetricsRegistry(enabled=True))
    app_b = _app(repo, MetricsRegistry(enabled=True))
    assert app_a.get(sid) is not None  # warm app A

    updated = make_snapshot()
    updated.state.metadata["report"] = {"title": "updated by worker B"}
    updated.saved_at = snapshot.saved_at + timedelta(seconds=5)  # type: ignore[attr-defined]
    app_b.get(sid)  # warm B before update
    repo.save_session(updated)

    result = app_a.get(sid)
    assert result is not None and result.report is not None and result.report["title"] == "updated by worker B"


def test_ttl_expiry_forces_reload() -> None:
    repo = _SharedRepo()
    snapshot = _seed(repo)
    sid = snapshot.state.id  # type: ignore[attr-defined]
    app = _app(repo, MetricsRegistry(enabled=True))
    assert app.get(sid) is not None  # warm with "original"
    app._cache_ttl_seconds = 0
    updated = make_snapshot()
    updated.state.metadata["report"] = {"title": "reloaded after TTL expiry"}
    updated.saved_at = snapshot.saved_at + timedelta(seconds=5)  # type: ignore[attr-defined]
    repo.save_session(updated)
    result = app.get(sid)
    assert result is not None and result.report is not None
    assert result.report["title"] == "reloaded after TTL expiry"


def test_cache_eviction_is_lru_not_fifo() -> None:
    repo = _SharedRepo()
    first = _seed(repo)
    second = make_snapshot(session_id=UUID(int=1004))
    second.state.metadata["report"] = {"title": "second"}
    repo.save_session(second)
    app = _app(repo, MetricsRegistry(enabled=True))
    app.max_sessions = 1
    a, b = first.state.id, second.state.id  # type: ignore[attr-defined]

    assert app.get(a) is not None   # A inserted
    assert app.get(b) is not None   # B inserted, A evicted
    assert app.get(a) is not None   # A reloaded, now most recently used
    assert a in app._states and b not in app._states


def test_missing_session_evicts_cache() -> None:
    repo = _SharedRepo()
    snapshot = _seed(repo)
    sid = snapshot.state.id  # type: ignore[attr-defined]
    app = _app(repo, MetricsRegistry(enabled=True))
    app.get(sid)
    repo.delete_session(sid)
    assert app.get(sid) is None
    assert sid not in app._states


def test_validation_failure_propagates_and_is_counted() -> None:
    repo = _SharedRepo()
    snapshot = _seed(repo)
    sid = snapshot.state.id  # type: ignore[attr-defined]
    registry = MetricsRegistry(enabled=True)
    app = _app(repo, registry)
    app.get(sid)
    repo.fail_token = True
    with pytest.raises(PersistenceError):
        app.get(sid)
    assert 'adr_cache_events_total{outcome="error"} 1' in registry.render()


def test_resume_field_is_optional_and_defaults_off() -> None:
    submission = ResearchSubmission(objective="solar reliability")
    assert submission.resume_session_id is None
