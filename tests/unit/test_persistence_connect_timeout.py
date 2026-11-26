"""Unreachable PostgreSQL must fail fast with a clear, secret-free error, never a fallback."""

from __future__ import annotations

import socket
import time

import pytest
from pg_gate import pg_importorskip

pg_importorskip("sqlalchemy")

from deep_research.persistence.contracts import PersistenceError  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import (  # noqa: E402
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DatabaseConfigurationError,
    SQLAlchemyResearchRepository,
)


def test_postgres_engine_gets_connect_timeout() -> None:
    pytest.importorskip("psycopg")
    repo = SQLAlchemyResearchRepository("postgresql://u:secretpw@127.0.0.1:1/db")
    assert repo.connect_args == {"connect_timeout": DEFAULT_CONNECT_TIMEOUT_SECONDS}
    assert repo.display_url == "postgresql+psycopg://127.0.0.1/db"
    repo.dispose()


def test_unreachable_postgres_fails_fast_without_secret() -> None:
    pytest.importorskip("psycopg")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    repo = SQLAlchemyResearchRepository(f"postgresql://u:secretpw@127.0.0.1:{port}/db")
    t = time.monotonic()
    with pytest.raises(PersistenceError) as err:
        repo.initialize()
    assert time.monotonic() - t < DEFAULT_CONNECT_TIMEOUT_SECONDS * 3 + 5
    msg = str(err.value)
    assert "secretpw" not in msg and "127.0.0.1" in msg and "ADR_DATABASE_URL" in msg
    repo.dispose()


def test_non_postgres_url_is_rejected_instead_of_falling_back(tmp_path) -> None:
    with pytest.raises(DatabaseConfigurationError):
        SQLAlchemyResearchRepository(f"sqlite:///{tmp_path / 'x.db'}")
