"""H1/H3 acceptance tests: fail-closed config, DB-outage 503s, readiness and SQLSTATE."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from deep_research.api import main as api_main
from deep_research.api.research_service import ResearchApplication
from deep_research.core.config import Settings
from deep_research.persistence.contracts import PersistenceError
from deep_research.persistence.factory import build_session_repository
from deep_research.persistence.sqlalchemy_repository import (
    DatabaseConfigurationError,
    SQLAlchemyResearchRepository,
)

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SESSION_ID = "00000000-0000-4000-8000-000000000001"


def _down_repo() -> Any:
    class DownRepo:
        def session_saved_at(self, _session_id: UUID) -> str | None:
            raise PersistenceError(
                "PostgreSQL database postgresql+psycopg://fake.invalid/db is unreachable",
                error_code="database_unreachable",
                details={"sqlstate": "08006", "exception_type": "OperationalError"},
            )

        def load_session(self, _session_id: UUID) -> Any:
            raise PersistenceError("unreachable", error_code="database_unreachable")

    return DownRepo()


def test_missing_url_raises_typed_error_without_creating_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    monkeypatch.delenv("ADR_TEST_DATABASE_URL", raising=False)
    with pytest.raises(DatabaseConfigurationError) as caught:
        build_session_repository()
    assert "ADR_DATABASE_URL" in str(caught.value)
    assert list(tmp_path.iterdir()) == []


def test_missing_url_raises_typed_error_from_app_and_lifespan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    monkeypatch.delenv("ADR_TEST_DATABASE_URL", raising=False)
    app = ResearchApplication(Settings(_env_file=None, memory_dir=str(tmp_path)))
    with pytest.raises(DatabaseConfigurationError) as caught:
        _ = app.session_repository
    assert "ADR_DATABASE_URL" in str(caught.value)
    assert list(tmp_path.iterdir()) == []

    with pytest.raises(DatabaseConfigurationError):
        with TestClient(api_main.app):
            pass


def test_db_outage_get_returns_503_credential_free_and_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    monkeypatch.setattr(api_main.research_application, "_session_repo", _down_repo(), raising=False)
    monkeypatch.setattr(api_main.research_application, "_session_repo_built", True, raising=False)
    started = time.monotonic()
    response = TestClient(api_main.app).get(
        f"/research/{SESSION_ID}", headers=AUTH
    )
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert elapsed < 10
    assert "fake.invalid" not in response.text and "08006" not in response.text
    assert "credential" not in response.text.lower()


def test_ready_pings_database_and_health_stays_live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    client = TestClient(api_main.app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200

    def _down() -> None:
        raise PersistenceError("db down", error_code="database_unreachable")

    monkeypatch.setattr(ResearchApplication, "ping_database", lambda self: _down())
    down = client.get("/ready")
    assert down.status_code == 503
    assert "db down" not in down.text
    assert client.get("/health").status_code == 200

    def _missing() -> None:
        from deep_research.persistence.sqlalchemy_repository import DatabaseConfigurationError

        raise DatabaseConfigurationError(
            "ADR_DATABASE_URL is required: PostgreSQL is the mandatory persistence backend",
            error_code="database_not_configured",
        )

    monkeypatch.setattr(ResearchApplication, "ping_database", lambda self: _missing())
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    monkeypatch.delenv("ADR_TEST_DATABASE_URL", raising=False)
    missing = client.get("/ready")
    assert missing.status_code == 503
    assert "ADR_DATABASE_URL" in missing.text


def test_fail_preserves_sqlstate() -> None:
    repo = SQLAlchemyResearchRepository(
        "postgresql+psycopg://u:p%40ss@fake.invalid/db", engine=object()
    )
    wrapped = SimpleNamespace(orig=SimpleNamespace(sqlstate="23505"))
    error = repo._fail("duplicate", "persistence_write_failed", wrapped)
    assert error.details.get("sqlstate") == "23505"
    assert error.details.get("exception_type") == "SimpleNamespace"
