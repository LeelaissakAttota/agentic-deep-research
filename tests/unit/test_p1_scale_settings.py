"""RT-3.4: database URL userinfo must never leak through settings or errors."""

from __future__ import annotations

import json
from typing import Any

import pytest

from deep_research.persistence.contracts import PersistenceError
from deep_research.persistence.sqlalchemy_repository import (
    SQLAlchemyResearchRepository,
    safe_url,
    userinfo_needs_encoding,
)
from deep_research.scale.config import ScaleSettings, backend_status

_TAIL = "S3cr3tTail"
_ENCODED = [
    f"postgresql+psycopg://u:{_TAIL}%40zz@fake.invalid/db",  # @
    f"postgresql+psycopg://u:{_TAIL}%2Fzz@fake.invalid/db",  # /
    f"postgresql+psycopg://u:{_TAIL}%3Fzz@fake.invalid/db",  # ?
    f"postgresql+psycopg://u:{_TAIL}%23zz@fake.invalid/db",  # #
    f"postgresql+psycopg://u:{_TAIL}%3Azz@fake.invalid/db",  # :
    f"postgresql+psycopg://u:{_TAIL}zz@fake.invalid/db",  # plain
]


def _blobs(*values: object) -> str:
    return " ".join(str(value) for value in values)


@pytest.mark.parametrize("url", _ENCODED)
def test_no_password_fragment_in_repr_str_status_or_safe_url(url: str) -> None:
    scale = ScaleSettings(_env_file=None, database_url=url)  # type: ignore[call-arg]
    rendered = repr(scale)
    status = json.dumps(backend_status(scale, probe=False))
    shown = safe_url(url)
    blob = _blobs(rendered, str(scale), status, shown)
    assert _TAIL not in blob
    assert "zz@" not in blob
    assert shown == "postgresql+psycopg://fake.invalid/db"
    assert "fake.invalid" in shown


def test_unencoded_userinfo_is_rejected_without_leaking() -> None:
    url = "postgresql+psycopg://u:p@ss@fake.invalid/db"
    with pytest.raises(PersistenceError) as caught:
        SQLAlchemyResearchRepository(url)
    error = caught.value
    blob = _blobs(str(error), repr(error), error.message, json.dumps(error.details))
    assert "p@ss" not in blob and "ss@" not in blob
    assert "Percent-encode" in blob or "percent-encode" in blob
    assert error.__cause__ is None
    assert error.error_code == "persistence_initialization_failed"
    assert "fake.invalid" in error.message


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://u:p%40ss@fake.invalid/db?x=a@b",
    "postgresql+psycopg://u:p%40ss@fake.invalid/db?redirect=a@b#c",
])
def test_at_only_in_query_string_is_accepted(url: str) -> None:
    assert not userinfo_needs_encoding(url)
    assert safe_url(url) == "postgresql+psycopg://fake.invalid/db"


def test_create_engine_error_is_redacted_and_cause_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    import deep_research.persistence.sqlalchemy_repository as repo_module

    def _boom(_url: str, **_kwargs: object) -> object:
        raise ValueError("could not parse fake-secret@host")

    monkeypatch.setattr(repo_module, "_create_engine", _boom, raising=False)
    with pytest.raises(PersistenceError) as caught:
        SQLAlchemyResearchRepository("postgresql+psycopg://u:p%40ss@fake.invalid/db")
    error = caught.value
    blob = _blobs(str(error), repr(error), error.message, json.dumps(error.details))
    assert error.__cause__ is None
    assert "fake-secret" not in blob
    assert "fake.invalid" in error.message


def test_missing_driver_error_is_redacted_and_cause_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    import deep_research.persistence.sqlalchemy_repository as repo_module

    def _boom(_url: str, **_kwargs: object) -> object:
        raise ImportError("No module named psycopg (url fake-secret@host)")

    monkeypatch.setattr(repo_module, "_create_engine", _boom, raising=False)
    with pytest.raises(PersistenceError) as caught:
        SQLAlchemyResearchRepository("postgresql+psycopg://u:p%40ss@fake.invalid/db")
    error = caught.value
    blob: Any = _blobs(str(error), repr(error), error.message, json.dumps(error.details))
    assert error.__cause__ is None
    assert "fake-secret" not in blob
    assert error.details.get("exception_type") == "ImportError"
