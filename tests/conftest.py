"""Keep the test suite hermetic: never read the developer's .env or DEEP_RESEARCH_* shell variables.

A local .env with DEEP_RESEARCH_RESEARCH_MODE=live and real keys would otherwise make
offline tests perform live network calls (and hang or cost quota).
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

# Exact legacy auxiliary-store schema shape. Used for read-only counts and to
# validate every name a test asks the cleanup fixture to drop (no pattern drops).
_LEGACY_STORE_SCHEMA_SQL = "^adr_(assistant|learning|tracing)_[0-9a-f]{12}$"
_LEGACY_STORE_SCHEMA_RE = re.compile(_LEGACY_STORE_SCHEMA_SQL)

# Test helpers live beside conftest so unit/integration dirs need no package.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pg_gate import pg_skip  # noqa: E402

# Load pytest-asyncio plugin for async test support
pytest_plugins = ["pytest_asyncio"]

# Disable .env loading entirely for Settings and ScaleSettings
os.environ["DEEP_RESEARCH_DISABLE_DOTENV"] = "1"

# The disposable test database URL is the one safe exception to the hermetic env:
# read only this key from a local .env so contributors need no shell export.
# Every DEEP_RESEARCH_* / ADR_* key that could switch on live mode is still stripped below.
if not os.environ.get("ADR_TEST_DATABASE_URL"):
    _env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    try:
        # utf-8-sig: an editor-saved BOM must not hide the first key from this reader.
        with open(_env_path, encoding="utf-8-sig") as _env_file:
            for _line in _env_file:
                if _line.strip().startswith("ADR_TEST_DATABASE_URL="):
                    os.environ["ADR_TEST_DATABASE_URL"] = (
                        _line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                    )
                    break
    except OSError:
        pass

# ADR_* scale backends (Redis, Postgres, S3, OTel, Neo4j) are off in tests; integration tests opt in with
# ADR_TEST_* variables and pass them explicitly.
for _name in [n for n in os.environ if n.upper().startswith(("DEEP_RESEARCH_", "ADR_"))
              and not n.upper().startswith("ADR_TEST_") and n.upper() not in ("ADR_LIVE_TESTS", "ADR_REQUIRE_PG", "ADR_REQUIRE_ALL_EXTRAS")
              and n.upper() != "DEEP_RESEARCH_DISABLE_DOTENV"]:
    del os.environ[_name]
# Long-term memory writes only vector files (state lives in PostgreSQL); tests opt in with a tmp dir.
os.environ["DEEP_RESEARCH_LONG_TERM_MEMORY"] = "off"
# Self-improvement uses the PostgreSQL store (logical id data/learning.db); tests opt in with a tmp dir.
os.environ["DEEP_RESEARCH_SELF_IMPROVEMENT"] = "false"
# Assistant store (profile/notes/shares): use an isolated logical id, never the developer's data/assistant.db.
os.environ["DEEP_RESEARCH_ASSISTANT_DB"] = os.path.join(
    __import__("tempfile").mkdtemp(prefix="adr-test-assistant-"), "assistant.db")
# Hermetic env pin: several config modules (Settings, GraphSettings, MediaSettings, RagSettings, ...)
# resolve their ``env_file`` from this variable at import time. Point it at a non-existent file so a
# developer's real .env can never leak into the test suite. Explicit ``_env_file=...`` still win.
os.environ["DEEP_RESEARCH_ENV_FILE"] = os.path.join(os.path.dirname(__file__), "__no_env_file__")

# PostgreSQL is the mandatory persistence backend. Tests opt in with ADR_TEST_DATABASE_URL; when
# present it becomes the application URL so the whole suite exercises the same real database.
_PG_TEST_URL = os.environ.get("ADR_TEST_DATABASE_URL", "").strip()
if _PG_TEST_URL:
    os.environ["ADR_DATABASE_URL"] = _PG_TEST_URL


import pytest  # noqa: E402  (import after hermetic env setup is intentional)


@pytest.fixture(scope="session")
def pg_test_url() -> str:
    """URL of the real PostgreSQL instance used by all persistence integration tests."""
    if not _PG_TEST_URL:
        pg_skip("ADR_TEST_DATABASE_URL is not set (PostgreSQL integration tests)")
    return _PG_TEST_URL


@pytest.fixture
def pg_schema(pg_test_url: str):
    """Yield an isolated schema on the test database; drop only that schema afterwards."""
    from uuid import uuid4

    import sqlalchemy as sa

    schema = "adr_test_" + uuid4().hex
    bootstrap = sa.create_engine(pg_test_url)
    try:
        with bootstrap.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    finally:
        bootstrap.dispose()

    engine = sa.create_engine(pg_test_url, pool_pre_ping=True, future=True)

    @sa.event.listens_for(engine, "connect")
    def _set_search_path(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f'SET search_path TO "{schema}"')
        finally:
            cursor.close()
        # psycopg opens an implicit transaction for the SET; without a commit the
        # pool's reset-on-return rolls it back and later checkouts silently use the
        # default search_path (the shared ``public`` schema), breaking isolation.
        dbapi_connection.commit()

    try:
        yield engine, schema
    finally:
        engine.dispose()
        cleanup = sa.create_engine(pg_test_url)
        try:
            with cleanup.begin() as conn:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            cleanup.dispose()


def _legacy_store_schema_count() -> int | None:
    """Read-only count of legacy store schemas; None if not on the test database."""
    if not _PG_TEST_URL:
        return None
    import sqlalchemy as sa

    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    engine = sa.create_engine(normalize_database_url(_PG_TEST_URL))
    try:
        with engine.connect() as conn:
            if conn.execute(sa.text("SELECT current_database()")).scalar() != "adr_test":
                return None
            count = conn.execute(
                sa.text("SELECT count(*) FROM pg_namespace WHERE nspname ~ :pat"),
                {"pat": _LEGACY_STORE_SCHEMA_SQL},
            ).scalar()
            assert count is not None
            return int(count)
    finally:
        engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _no_legacy_store_schema_growth() -> Iterator[None]:
    """Fail if the session leaves more legacy store schemas than it started with."""
    before = _legacy_store_schema_count()
    yield
    after = _legacy_store_schema_count()
    if before is not None and after is not None:
        assert after <= before, (
            f"legacy store schemas grew during the test session: {before} -> {after}"
        )


@pytest.fixture
def tracked_schemas(pg_test_url: str) -> Iterator[Callable[[str], str]]:
    """Drop only the exact schema names a test registered, and only in ``adr_test``.

    Names must match the legacy auxiliary-store shape; no pattern-based drop is
    issued. Teardown fails closed before dropping if the database is not adr_test.
    """
    import sqlalchemy as sa

    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    created: list[str] = []

    def register(name: str) -> str:
        if _LEGACY_STORE_SCHEMA_RE.fullmatch(name) is None:
            raise ValueError(f"refusing to track unexpected schema name: {name!r}")
        if name not in created:
            created.append(name)
        return name

    yield register

    if not created:
        return
    engine = sa.create_engine(normalize_database_url(pg_test_url))
    try:
        with engine.connect() as conn:
            database = conn.execute(sa.text("SELECT current_database()")).scalar()
        if database != "adr_test":
            raise RuntimeError(
                f"refusing to drop tracked test schemas in database {database!r}"
            )
        with engine.begin() as conn:
            for name in created:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{name}" CASCADE'))
    finally:
        engine.dispose()


def _alembic_upgrade_head(schema_url: str) -> None:
    """Apply Alembic to head on a schema (D6: no runtime DDL; test setup only)."""
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    prev = os.environ.get("ADR_DATABASE_URL")
    os.environ["ADR_DATABASE_URL"] = schema_url
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ADR_DATABASE_URL", None)
        else:
            os.environ["ADR_DATABASE_URL"] = prev


@pytest.fixture(scope="session", autouse=True)
def _migrated_database_for_aux_stores() -> None:
    """Apply Alembic on the test database when this process can run DDL.

    Assistant, learning and span stores no longer create tables. The owner role
    migrates here; a restricted runtime role finds the schema already at head.
    """
    if not _PG_TEST_URL:
        return
    import sqlalchemy as sa

    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    engine = sa.create_engine(normalize_database_url(_PG_TEST_URL))
    try:
        with engine.connect() as conn:
            is_super = conn.execute(
                sa.text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
            ).scalar()
        if not is_super:
            return
        _alembic_upgrade_head(_PG_TEST_URL)
    finally:
        engine.dispose()


@pytest.fixture
def postgres_repo(pg_schema, pg_test_url: str):
    """A PostgreSQL repository backed by a fresh, isolated schema (no file/in-memory fallback).

    Schema is created by Alembic ``upgrade head`` (D6); ``repo.initialize()``
    only verifies the head, it performs no DDL.
    """
    from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository

    engine, schema = pg_schema
    separator = "&" if "?" in pg_test_url else "?"
    schema_url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    _alembic_upgrade_head(schema_url)
    repo = SQLAlchemyResearchRepository(pg_test_url, engine=engine)
    repo.initialize()
    return repo
