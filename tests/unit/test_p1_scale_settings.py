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


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p%40ss@fake.invalid/db?x=a@b",
        "postgresql+psycopg://u:p%40ss@fake.invalid/db?redirect=a@b#c",
    ],
)
def test_at_only_in_query_string_is_accepted(url: str) -> None:
    assert not userinfo_needs_encoding(url)
    assert safe_url(url) == "postgresql+psycopg://fake.invalid/db"


@pytest.mark.parametrize(
    "url,expected_safe",
    [
        (
            "postgresql+psycopg://fake.invalid/db?application_name=foo@bar",
            "postgresql+psycopg://fake.invalid/db",
        ),
        (
            "postgresql+psycopg://fake.invalid/db#fragment@tail",
            "postgresql+psycopg://fake.invalid/db",
        ),
        (
            "postgresql://fake.invalid/db?x=a@b#c",
            "postgresql://fake.invalid/db",
        ),
        (
            "postgresql://fake.invalid?application_name=foo@bar",
            "postgresql://fake.invalid",
        ),
    ],
)
def test_no_userinfo_with_at_in_query_or_fragment_is_accepted(url: str, expected_safe: str) -> None:
    """A query/fragment '@' is data, not userinfo (Bugbot 4711302804)."""
    assert not userinfo_needs_encoding(url)
    assert safe_url(url) == expected_safe
    # Construction must not reject the URL before touching the driver.
    repo = SQLAlchemyResearchRepository(url, engine=object())
    assert repo.display_url == expected_safe.replace("postgresql://", "postgresql+psycopg://")


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p/ss@fake.invalid/db",
        "postgresql+psycopg://u:p?ss@fake.invalid/db",
        "postgresql+psycopg://u:p#ss@fake.invalid/db",
    ],
)
def test_raw_delimiter_in_password_is_rejected_without_leaking_tail(url: str) -> None:
    """A raw / ? # inside real userinfo stays userinfo (PR #24 Bugbot follow-up)."""
    with pytest.raises(PersistenceError) as caught:
        SQLAlchemyResearchRepository(url, engine=object())
    blob = _blobs(str(caught.value), caught.value.message, json.dumps(caught.value.details))
    assert "Percent-encode" in blob or "percent-encode" in blob
    for tail in ("p/ss", "p?ss", "p#ss", "ss@fake.invalid"):
        assert tail not in blob


@pytest.mark.parametrize(
    "url,expected",
    [
        (
            "postgresql+psycopg://fake.invalid:5432/db?x=a@b",
            "postgresql+psycopg://fake.invalid/db",
        ),
        (
            "postgresql+psycopg://fake.invalid:5432?application_name=foo@bar",
            "postgresql+psycopg://fake.invalid",
        ),
    ],
)
def test_host_with_port_and_at_in_query_is_accepted(url: str, expected: str) -> None:
    """A numeric port must not be mistaken for a password."""
    assert not userinfo_needs_encoding(url)
    assert safe_url(url) == expected


@pytest.mark.parametrize(
    "url,expected",
    [
        (
            "postgresql+psycopg://[::1]?application_name=foo@bar",
            "postgresql+psycopg://[::1]",
        ),
        (
            "postgresql+psycopg://[::1]/db?x=a@b",
            "postgresql+psycopg://[::1]/db",
        ),
        (
            "postgresql+psycopg://[2001:db8::1]:5432/db?x=a@b",
            "postgresql+psycopg://[2001:db8::1]/db",
        ),
    ],
)
def test_ipv6_authority_with_at_in_query_is_accepted(url: str, expected: str) -> None:
    """A bracketed IPv6 host must not be mistaken for a password (PR #24 Bugbot)."""
    assert not userinfo_needs_encoding(url)
    assert safe_url(url) == expected
    repo = SQLAlchemyResearchRepository(url, engine=object())
    assert repo.display_url == expected


def test_unencoded_userinfo_still_rejected_when_query_has_at() -> None:
    """Existing unencoded-password rejection still wins over a query '@'."""
    url = "postgresql+psycopg://u:p@ss@fake.invalid/db?x=a@b"
    with pytest.raises(PersistenceError) as caught:
        SQLAlchemyResearchRepository(url, engine=object())
    assert "Percent-encode" in caught.value.message or "percent-encode" in caught.value.message
    assert "p@ss" not in caught.value.message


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
