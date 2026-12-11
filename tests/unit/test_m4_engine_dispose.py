"""M4: the application disposes its PostgreSQL engine on shutdown."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from deep_research.api import main as api_main


class _FakeRepository:
    def __init__(self) -> None:
        self.dispose_calls = 0

    def dispose(self) -> None:
        self.dispose_calls += 1


def test_lifespan_disposes_repository_engine(monkeypatch: Any) -> None:
    fake = _FakeRepository()
    monkeypatch.setattr(api_main.research_application, "_session_repo", fake)
    monkeypatch.setattr(
        api_main.ScaleSettings,
        "require_database_url",
        lambda self: None,
    )

    with TestClient(api_main.app) as client:
        assert client.get("/health").status_code == 200
        assert fake.dispose_calls == 0

    assert fake.dispose_calls == 1


def test_lifespan_without_repository_does_not_create_one(monkeypatch: Any) -> None:
    class _NoRepository:
        @property
        def session_repository(self) -> Any:
            raise AssertionError("shutdown must not create a repository")

    monkeypatch.setattr(api_main, "research_application", _NoRepository())
    monkeypatch.setattr(
        api_main.ScaleSettings,
        "require_database_url",
        lambda self: None,
    )

    with TestClient(api_main.app):
        pass
