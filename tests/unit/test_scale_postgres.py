"""PostgreSQL-only session repository, configuration and migration validation."""

from __future__ import annotations

# ruff: noqa: E402  (pg_importorskip must run before importing the adapter)

import json
from pathlib import Path
from uuid import UUID

import pytest
from pg_gate import pg_importorskip

pg_importorskip("sqlalchemy")

from deep_research.memory.factory import build_long_term_memory
from deep_research.persistence.contracts import (
    PersistenceConflictError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
    ResearchSessionRepository,
    SecretDataError,
)
from deep_research.persistence.factory import build_session_repository
from deep_research.persistence.sqlalchemy_repository import (
    DatabaseConfigurationError,
    SQLAlchemyResearchRepository,
    normalize_database_url,
    safe_url,
)
from deep_research.scale import backend_status
from tests.unit.test_research_intelligence import make_snapshot


@pytest.fixture()
def repo(postgres_repo: SQLAlchemyResearchRepository) -> SQLAlchemyResearchRepository:
    return postgres_repo


def test_postgresql_is_the_only_backend() -> None:
    r = build_session_repository()
    assert isinstance(r, SQLAlchemyResearchRepository) and isinstance(r, ResearchSessionRepository)
    row = backend_status()[1]
    assert row["configured"] and row["detail"] != ""
    mem = build_long_term_memory("lexical", Path("."))
    assert mem is not None
    inner = getattr(mem.repository, "inner", mem.repository)
    assert isinstance(inner, SQLAlchemyResearchRepository)


def test_missing_database_url_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    with pytest.raises(DatabaseConfigurationError, match="ADR_DATABASE_URL is required"):
        build_session_repository()


@pytest.mark.parametrize("bad_url", ["sqlite:///x.db", "mysql://u:p@h/db", ":memory:", "/tmp/x.db", ""])
def test_non_postgres_urls_are_rejected(bad_url: str) -> None:
    with pytest.raises(DatabaseConfigurationError):
        normalize_database_url(bad_url)


def test_contract_roundtrip(repo: SQLAlchemyResearchRepository) -> None:
    repo.initialize()
    repo.initialize()
    snap = make_snapshot()
    repo.save_session(snap)
    repo.save_session(snap)  # idempotent upsert
    assert repo.load_session(snap.state.id) == snap
    other = make_snapshot(session_id=UUID(int=2000), request_id=UUID(int=2001))
    repo.save_session(other)
    assert len(repo.list_sessions()) == 2 and len(repo.list_sessions(limit=1)) == 1
    with pytest.raises(ValueError):
        repo.list_sessions(limit=0)
    assert repo.delete_session(other.state.id) and not repo.delete_session(other.state.id)
    with pytest.raises(PersistenceNotFoundError):
        repo.load_session(other.state.id)


def test_immutable_history_and_secret_rejection(repo: SQLAlchemyResearchRepository) -> None:
    snap = make_snapshot()
    repo.save_session(snap)
    changed = snap.model_copy(deep=True)
    changed.evidence[0].content = "rewritten"
    with pytest.raises(PersistenceConflictError, match="historical evidence"):
        repo.save_session(changed)
    leaky = make_snapshot(session_id=UUID(int=3000))
    leaky.request.metadata["api_key"] = "must-not-be-written"
    with pytest.raises(SecretDataError):
        repo.save_session(leaky)


def test_schema_version_mismatch(repo: SQLAlchemyResearchRepository) -> None:
    repo.initialize()
    import sqlalchemy as sa

    with repo.engine.begin() as conn:
        conn.execute(sa.text("UPDATE schema_metadata SET version = 999 WHERE component = 'research_sessions'"))
    fresh = SQLAlchemyResearchRepository("postgresql+psycopg://invalid/invalid", engine=repo.engine)
    with pytest.raises(PersistenceSchemaError):
        fresh.initialize()


def test_url_helpers_hide_credentials() -> None:
    assert normalize_database_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("postgresql://u:p@h/db").startswith("postgresql+psycopg://")
    shown = safe_url("postgresql://adr:s3cretpw@db.local:5432/adr")
    assert "s3cretpw" not in shown and "adr:" not in shown and "db.local" in shown


def test_status_hides_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_DATABASE_URL", "postgresql://adr:s3cretpw@db.local:5432/adr")
    row = backend_status()[1]
    assert row["configured"] and "s3cretpw" not in json.dumps(row)
