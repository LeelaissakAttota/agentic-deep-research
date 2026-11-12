"""Unreachable ADR_DATABASE_URL must fail fast with a clear, secret-free error (run stuck 'Running' ~4 min)."""

from __future__ import annotations

import socket
import time

import pytest

pytest.importorskip("sqlalchemy")

from deep_research.persistence.contracts import PersistenceError  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import (  # noqa: E402
    CONNECT_TIMEOUT_SECONDS,
    SQLAlchemyResearchRepository,
)


def test_postgres_engine_gets_connect_timeout() -> None:
    pytest.importorskip("psycopg")
    repo = SQLAlchemyResearchRepository("postgresql://u:secretpw@127.0.0.1:1/db")
    assert repo.connect_args == {"connect_timeout": CONNECT_TIMEOUT_SECONDS}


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
    assert time.monotonic() - t < CONNECT_TIMEOUT_SECONDS * 3 + 5
    msg = str(err.value)
    assert "secretpw" not in msg and "127.0.0.1" in msg and "ADR_DATABASE_URL" in msg


def test_sqlite_url_has_no_connect_timeout(tmp_path) -> None:
    repo = SQLAlchemyResearchRepository(f"sqlite:///{tmp_path / 'x.db'}")
    assert repo.connect_args == {}
    repo.initialize()
