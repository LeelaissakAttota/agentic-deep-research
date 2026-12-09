"""SEC-01: privileged PostgreSQL roles are guarded in tenant mode."""

from __future__ import annotations

import logging

import pytest

import deep_research.persistence.sqlalchemy_repository as repository_module
from deep_research.persistence.contracts import PersistenceError
from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository


@pytest.fixture
def repository(monkeypatch: pytest.MonkeyPatch) -> SQLAlchemyResearchRepository:
    monkeypatch.setattr(repository_module, "ensure_schema_at_head", lambda _engine: "0007_hnsw_rag_embedding")
    return SQLAlchemyResearchRepository("postgresql://localhost/research", engine=object())


def _role(monkeypatch: pytest.MonkeyPatch, *, superuser: bool, bypass: bool, owner: bool = False) -> None:
    monkeypatch.setattr(
        repository_module,
        "inspect_database_role",
        lambda _engine: ("secret_role_name", superuser, bypass, owner),
    )


def _policy(
    monkeypatch: pytest.MonkeyPatch,
    *,
    guard: bool,
    tenants: bool,
    override: bool = False,
) -> None:
    monkeypatch.setattr(repository_module, "_restricted_role_required", lambda: guard)
    monkeypatch.setattr(repository_module, "_tenant_scoped_tokens_configured", lambda: tenants)
    monkeypatch.setattr(repository_module, "_privileged_role_override", lambda: override)


def test_multitenant_guard_off_refuses_startup(repository: SQLAlchemyResearchRepository, monkeypatch: pytest.MonkeyPatch) -> None:
    _role(monkeypatch, superuser=False, bypass=False)
    _policy(monkeypatch, guard=False, tenants=True)

    with pytest.raises(PersistenceError, match="tenant-scoped tokens require ADR_DB_REQUIRE_RESTRICTED_ROLE=1"):
        repository.initialize()


def test_multitenant_override_warns_and_starts(
    repository: SQLAlchemyResearchRepository, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _role(monkeypatch, superuser=True, bypass=True, owner=True)
    _policy(monkeypatch, guard=False, tenants=True, override=True)

    with caplog.at_level(logging.WARNING, logger=repository_module.__name__):
        repository.initialize()

    assert repository._initialized
    assert "privileged role" in caplog.text
    assert "secret_role_name" not in caplog.text
    assert "password" not in caplog.text.lower()


def test_guard_on_privileged_role_refuses_startup(
    repository: SQLAlchemyResearchRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _role(monkeypatch, superuser=False, bypass=False, owner=True)
    _policy(monkeypatch, guard=True, tenants=True)

    with pytest.raises(PersistenceError, match="DATABASE_OR_TABLE_OWNER"):
        repository.initialize()


def test_single_user_privileged_role_warns_only(
    repository: SQLAlchemyResearchRepository, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _role(monkeypatch, superuser=True, bypass=False, owner=True)
    _policy(monkeypatch, guard=False, tenants=False)

    with caplog.at_level(logging.WARNING, logger=repository_module.__name__):
        repository.initialize()

    assert repository._initialized
    assert "privileged role" in caplog.text
    assert "secret_role_name" not in caplog.text
