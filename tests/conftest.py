"""Keep the test suite hermetic: never read the developer's .env or DEEP_RESEARCH_* shell variables.

A local .env with DEEP_RESEARCH_RESEARCH_MODE=live and real keys would otherwise make
offline tests perform live network calls (and hang or cost quota).
"""

from __future__ import annotations

import os

import pytest

# ADR_* scale backends (Redis, Postgres, S3, OTel, Neo4j) are off in tests; integration tests opt in with
# ADR_TEST_* variables and pass them explicitly.
for _name in [n for n in os.environ if n.upper().startswith(("DEEP_RESEARCH_", "ADR_"))
              and not n.upper().startswith("ADR_TEST_") and n.upper() not in {"ADR_LIVE_TESTS", "ADR_REQUIRE_PG"}]:
    del os.environ[_name]
os.environ["DEEP_RESEARCH_ENV_FILE"] = os.path.join(os.path.dirname(__file__), "__no_env_file__")
# Long-term memory writes SQLite/vector files; tests opt in explicitly with a tmp dir.
os.environ["DEEP_RESEARCH_LONG_TERM_MEMORY"] = "off"
# Self-improvement writes data/learning.db; tests opt in explicitly with a tmp dir.
os.environ["DEEP_RESEARCH_SELF_IMPROVEMENT"] = "false"
# Assistant store (profile/notes/shares): never read or write the developer's data/assistant.db.
os.environ["DEEP_RESEARCH_ASSISTANT_DB"] = os.path.join(
    __import__("tempfile").mkdtemp(prefix="adr-test-assistant-"), "assistant.db")


@pytest.fixture
def make_snapshot():  # type: ignore[no-untyped-def]
    """Factory for one valid session snapshot. Use ``make_snapshot()`` or pass ids."""
    from tests.snapshots import make_snapshot as build_snapshot

    return build_snapshot


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--require-pg",
        action="store_true",
        default=False,
        help="Fail instead of skip when ADR_TEST_DATABASE_URL is unset",
    )


def _require_pg(config: pytest.Config) -> bool:
    return os.environ.get("ADR_REQUIRE_PG") == "1" or bool(config.getoption("--require-pg"))


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    if not _require_pg(item.config) or os.environ.get("ADR_TEST_DATABASE_URL"):
        return
    for mark in item.iter_markers("skipif"):
        if "ADR_TEST_DATABASE_URL" in str(mark.kwargs.get("reason", "")):
            pytest.fail("ADR_TEST_DATABASE_URL is required when ADR_REQUIRE_PG=1")


def _pg_url(config: pytest.Config) -> str:
    url = os.environ.get("ADR_TEST_DATABASE_URL", "").strip()
    if url:
        return url
    if _require_pg(config):
        pytest.fail("ADR_TEST_DATABASE_URL is required when ADR_REQUIRE_PG=1")
    pytest.skip("set ADR_TEST_DATABASE_URL to test real Postgres")


@pytest.fixture
def pg_schema(request: pytest.FixtureRequest) -> object:
    """One schema, created and dropped around Alembic ``upgrade head``. Disposes its engine."""
    import uuid
    from pathlib import Path

    url = _pg_url(request.config)
    if _require_pg(request.config):
        for module_name in ("sqlalchemy", "alembic"):
            try:
                __import__(module_name)
            except ImportError:
                pytest.fail(f"{module_name} is required when ADR_REQUIRE_PG=1")
    else:
        pytest.importorskip("sqlalchemy")
        pytest.importorskip("alembic")

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    from deep_research.persistence.sqlalchemy_repository import open_database_engine

    schema = f"adr_test_{uuid.uuid4().hex}"
    engine = None
    admin = None
    previous = os.environ.get("ADR_ALEMBIC_SCHEMA")
    try:
        engine = open_database_engine(url, pool_pre_ping=True, future=True)
        with engine.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        os.environ["ADR_ALEMBIC_SCHEMA"] = schema
        root = Path(__file__).resolve().parents[1]
        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "alembic"))
        command.upgrade(cfg, "head")
        yield {"schema": schema, "engine": engine, "config": cfg}
    finally:
        if previous is None:
            os.environ.pop("ADR_ALEMBIC_SCHEMA", None)
        else:
            os.environ["ADR_ALEMBIC_SCHEMA"] = previous
        if engine is not None:
            engine.dispose()
        try:
            admin = open_database_engine(url, pool_pre_ping=True, future=True)
            with admin.begin() as conn:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            if admin is not None:
                admin.dispose()
