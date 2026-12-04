"""Alembic baseline migration against a real PostgreSQL database.

These tests only run against disposable schemas on ``ADR_TEST_DATABASE_URL``.
With ``ADR_REQUIRE_PG=1`` a skipped PostgreSQL test is a failed gate.
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pg_gate import pg_importorskip

sa = pg_importorskip("sqlalchemy")
pg_importorskip("alembic")

from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402

from deep_research.persistence.contracts import CURRENT_SCHEMA_VERSION, PersistenceSchemaError  # noqa: E402
from deep_research.persistence.migrations import REQUIRED_ALEMBIC_HEAD, ensure_schema_at_head  # noqa: E402
from deep_research.persistence.schema import include_core_schema  # noqa: E402
from deep_research.persistence.schema import metadata as canonical_metadata  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository  # noqa: E402
from tests.unit.test_research_intelligence import make_snapshot  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# The single Alembic head the runtime accepts (D6). Kept in one place: persistence/migrations.py.
BASELINE_REVISION = REQUIRED_ALEMBIC_HEAD


def _schema_url(base_url: str, schema: str) -> str:
    separator = "&" if "?" in base_url else "?"
    return f"{base_url}{separator}options=-csearch_path%3D{schema}"


@pytest.fixture
def alembic_scope(pg_test_url: str, monkeypatch: pytest.MonkeyPatch):
    """Create a unique schema, point ADR_DATABASE_URL at it, and yield an Alembic Config."""
    schema = "adr_alembic_" + uuid4().hex
    bootstrap = sa.create_engine(pg_test_url)
    try:
        with bootstrap.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    finally:
        bootstrap.dispose()

    url = _schema_url(pg_test_url, schema)
    monkeypatch.setenv("ADR_DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))

    try:
        yield url, config, schema
    finally:
        cleanup = sa.create_engine(pg_test_url)
        try:
            with cleanup.begin() as conn:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            cleanup.dispose()


def test_upgrade_head_creates_schema_matching_models(alembic_scope) -> None:
    """A fresh ``upgrade head`` produces exactly the canonical SQLAlchemy schema."""
    url, config, _ = alembic_scope
    command.upgrade(config, "head")

    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tables = set(sa.inspect(conn).get_table_names())
            assert {"research_sessions", "schema_metadata", "alembic_version"} <= tables
            context = MigrationContext.configure(conn, opts={"include_object": include_core_schema})
            diffs = compare_metadata(context, canonical_metadata)
            assert diffs == [], diffs
            version = conn.execute(
                sa.text("SELECT version FROM schema_metadata WHERE component = 'research_sessions'")
            ).scalar()
            assert version == CURRENT_SCHEMA_VERSION
            revision = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            assert revision == BASELINE_REVISION
    finally:
        engine.dispose()


def test_stamp_existing_database_is_non_destructive(alembic_scope) -> None:
    """An existing database can be stamped without recreating or dropping anything.

    D6: the runtime no longer creates schema, so the "existing database" is built by
    Alembic and then has its version table removed (a database that already has the
    current schema but no Alembic bookkeeping). The runtime must refuse it until it is
    stamped, and stamping must keep every table and row.
    """
    url, config, _ = alembic_scope
    engine = sa.create_engine(url)
    try:
        command.upgrade(config, "head")
        repo = SQLAlchemyResearchRepository(url)
        snapshot = make_snapshot(session_id=UUID(int=70_001), request_id=UUID(int=70_002))
        repo.save_session(snapshot)
        repo.dispose()
        with engine.begin() as conn:
            conn.execute(sa.text("DROP TABLE alembic_version"))
        with pytest.raises(PersistenceSchemaError):
            ensure_schema_at_head(engine)  # unstamped: refused, read-only
        with engine.connect() as conn:
            before = set(sa.inspect(conn).get_table_names())
        repo = SQLAlchemyResearchRepository(url)
        command.stamp(config, "head")
        with engine.connect() as conn:
            after = set(sa.inspect(conn).get_table_names())
            revision = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            count = conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar()
        assert revision == BASELINE_REVISION
        assert count == 1
        assert before <= after  # only the version table may be added; nothing is removed
        assert repo.load_session(snapshot.state.id) == snapshot
        repo.dispose()
    finally:
        engine.dispose()


def test_downgrade_baseline_is_a_no_op(alembic_scope) -> None:
    """Downgrading the baseline never drops tables or user data."""
    url, config, _ = alembic_scope
    command.upgrade(config, "head")
    repo = SQLAlchemyResearchRepository(url)
    snapshot = make_snapshot(session_id=UUID(int=71_001), request_id=UUID(int=71_002))
    repo.save_session(snapshot)

    command.downgrade(config, "base")

    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tables = set(sa.inspect(conn).get_table_names())
            count = conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar()
        assert {"research_sessions", "schema_metadata"} <= tables
        assert count == 1
    finally:
        engine.dispose()
        repo.dispose()


def test_offline_sql_script_records_schema_version(alembic_scope, capsys: pytest.CaptureFixture[str]) -> None:
    """``upgrade --sql`` must emit a valid version-row INSERT, not NULL placeholders."""
    _, config, _ = alembic_scope
    command.upgrade(config, "head", sql=True)
    script = capsys.readouterr().out
    assert "INSERT INTO schema_metadata" in script
    assert "VALUES ('research_sessions', 1)" in script
    assert "(NULL, NULL)" not in script


def test_alembic_config_never_hardcodes_database_url() -> None:
    """The Alembic configuration contains no database URL; env.py reads ADR_DATABASE_URL."""
    ini = (ROOT / "alembic.ini").read_text(encoding="utf-8")
    env_py = (ROOT / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "sqlalchemy.url" in ini
    assert "ADR_DATABASE_URL" in env_py
    for line in ini.splitlines():
        stripped = line.strip()
        if stripped.startswith("sqlalchemy.url"):
            assert stripped.split("=", 1)[1].strip() == ""
