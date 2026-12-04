"""Step 2 / F-01: the runtime refuses SUPERUSER/BYPASSRLS connections when the guard is on.

Real PostgreSQL only (``ADR_TEST_DATABASE_URL``). Each test creates a throwaway
login role with a random password, connects as it, and drops it afterwards. If
the test URL's user may not create roles, the tests skip rather than weaken.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

sa = pytest.importorskip("sqlalchemy")

from deep_research.persistence.contracts import PersistenceSchemaError  # noqa: E402
from deep_research.persistence.migrations import ensure_restricted_role  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import normalize_database_url  # noqa: E402


@contextmanager
def _role_engine(pg_test_url: str, attributes: str) -> Iterator[sa.Engine]:
    name = "adr_step2_" + secrets.token_hex(6)
    password = secrets.token_hex(16)
    admin = sa.create_engine(normalize_database_url(pg_test_url))
    try:
        try:
            with admin.begin() as conn:
                conn.execute(sa.text(f"CREATE ROLE {name} LOGIN {attributes} PASSWORD '{password}'"))
        except sa.exc.SQLAlchemyError:
            pytest.skip("test database user may not create roles (F-01 role tests need CREATEROLE)")
        url = sa.engine.make_url(normalize_database_url(pg_test_url)).set(username=name, password=password)
        engine = sa.create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()
    finally:
        try:
            with admin.begin() as conn:
                conn.execute(sa.text(f"DROP ROLE IF EXISTS {name}"))
        finally:
            admin.dispose()


def test_restricted_role_passes(pg_test_url: str) -> None:
    with _role_engine(pg_test_url, "NOSUPERUSER NOBYPASSRLS") as engine:
        assert ensure_restricted_role(engine).startswith("adr_step2_")


def test_bypassrls_role_is_refused(pg_test_url: str) -> None:
    with _role_engine(pg_test_url, "NOSUPERUSER BYPASSRLS") as engine:
        with pytest.raises(PersistenceSchemaError, match="BYPASSRLS"):
            ensure_restricted_role(engine)


def test_superuser_role_is_refused(pg_test_url: str) -> None:
    with _role_engine(pg_test_url, "SUPERUSER") as engine:
        with pytest.raises(PersistenceSchemaError, match="SUPERUSER") as info:
            ensure_restricted_role(engine)
    assert "PASSWORD" not in str(info.value)


def test_repository_initialize_enforces_guard_only_when_enabled(
    postgres_repo, pg_schema, pg_test_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``postgres_repo`` connects as the test user; the guard is opt-in and off by default."""
    from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository

    engine, _schema = pg_schema  # the search_path-pinned engine postgres_repo migrated
    with engine.connect() as conn:
        is_super, bypass = conn.execute(
            sa.text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
    if not (is_super or bypass):
        pytest.skip("test user is already restricted; nothing to refuse")
    repo = SQLAlchemyResearchRepository(pg_test_url, engine=engine)
    repo.initialize()  # guard off: unchanged behaviour
    monkeypatch.setenv("ADR_DB_REQUIRE_RESTRICTED_ROLE", "true")
    guarded = SQLAlchemyResearchRepository(pg_test_url, engine=engine)
    with pytest.raises(PersistenceSchemaError, match="bypasses row-level security"):
        guarded.initialize()
