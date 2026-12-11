"""0008 upgrade, downgrade, upgrade on a fresh schema, including legacy backfill.

The legacy per-store schemas are registered with ``tracked_schemas`` so teardown
drops only the exact names this test created, and only in the adr_test database.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from deep_research.assistant.share import ShareService
from deep_research.assistant.store import AssistantStore
from deep_research.learning.lessons import LessonStore
from deep_research.persistence.pg_store import LEGACY_TENANT_ID, dispose_engines, scope_schema
from deep_research.scale.spanstore import SpanStore

ROOT = Path(__file__).resolve().parents[2]
PARENT = "0007_hnsw_rag_embedding"


def _schema_url(base_url: str, schema: str) -> str:
    separator = "&" if "?" in base_url else "?"
    return f"{base_url}{separator}options=-csearch_path%3D{schema}"


@pytest.fixture
def alembic_scope(pg_test_url: str, monkeypatch: pytest.MonkeyPatch):
    """Isolated schema so upgrade/downgrade cannot touch the shared public tables."""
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
        dispose_engines()
        cleanup = sa.create_engine(pg_test_url)
        try:
            with cleanup.begin() as conn:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            cleanup.dispose()


def _exec(engine: sa.Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.execute(sa.text(sql))


def test_upgrade_downgrade_upgrade_keeps_legacy_rows(
    alembic_scope: tuple[str, Config, str], tracked_schemas: Callable[[str], str]
) -> None:
    url, config, _schema = alembic_scope
    command.upgrade(config, PARENT)

    # Unique identifiers keep the legacy schemas from colliding with any schema
    # left by an earlier (or interrupted) run.
    assistant_path = Path(f"legacy/assistant/roundtrip/{uuid4().hex}")
    learning_path = Path(f"legacy/learning/roundtrip/{uuid4().hex}")
    tracing_path = Path(f"legacy/traces/roundtrip/{uuid4().hex}")
    assistant_schema = scope_schema("assistant", assistant_path)
    learning_schema = scope_schema("learning", learning_path)
    tracing_schema = scope_schema("tracing", tracing_path)
    engine = sa.create_engine(url)
    try:
        _exec(engine, f'CREATE SCHEMA "{assistant_schema}"')
        tracked_schemas(assistant_schema)
        _exec(
            engine,
            f'CREATE TABLE "{assistant_schema}".chat ('
            "id BIGINT PRIMARY KEY, run_id TEXT, role TEXT, text TEXT, meta TEXT, created_at TEXT)",
        )
        _exec(
            engine,
            f"INSERT INTO \"{assistant_schema}\".chat VALUES "
            "(7, 'run-legacy', 'user', 'kept', '{}', '2020-01-01T00:00:00+00:00')",
        )
        _exec(
            engine,
            f'CREATE TABLE "{assistant_schema}".shares ('
            "id TEXT PRIMARY KEY, run_id TEXT, title TEXT, token_hash TEXT, html TEXT, "
            "created_at TEXT, revoked_at TEXT)",
        )
        _exec(
            engine,
            f"INSERT INTO \"{assistant_schema}\".shares VALUES "
            "('s1', 'run-legacy', 't', 'h', '<p>', '2020-01-01T00:00:00+00:00', NULL)",
        )
        _exec(engine, f'CREATE SCHEMA "{learning_schema}"')
        tracked_schemas(learning_schema)
        _exec(
            engine,
            f'CREATE TABLE "{learning_schema}".lessons ('
            "id TEXT PRIMARY KEY, text TEXT, topic TEXT, evidence TEXT, run_id TEXT, "
            "created_at DOUBLE PRECISION, confidence DOUBLE PRECISION, usage_count INTEGER, "
            "enabled INTEGER, source TEXT, last_used_at DOUBLE PRECISION)",
        )
        _exec(
            engine,
            f"INSERT INTO \"{learning_schema}\".lessons VALUES "
            "('les1', 'Prefer archived lesson text here', 'general', 'e', 'r', 1, 0.5, 0, 1, "
            "'deterministic', NULL)",
        )
        _exec(engine, f'CREATE SCHEMA "{tracing_schema}"')
        tracked_schemas(tracing_schema)
        _exec(
            engine,
            f'CREATE TABLE "{tracing_schema}".spans ('
            "run_id TEXT, trace_id TEXT, span_id TEXT, parent_id TEXT, name TEXT, "
            "start_ns BIGINT, end_ns BIGINT, status TEXT, error TEXT, attrs TEXT, "
            "PRIMARY KEY (run_id, span_id))",
        )
        _exec(
            engine,
            f"INSERT INTO \"{tracing_schema}\".spans VALUES "
            "('run-legacy', 't', 'sp', '', 'n', 1, 2, 'UNSET', '', '{}')",
        )

        command.upgrade(config, "head")
        dispose_engines()
        history = AssistantStore(assistant_path).chat_history("run-legacy")
        assert history[0]["text"] == "kept" and history[0]["id"] == 7
        info = ShareService(AssistantStore(assistant_path)).info("s1")
        assert info is not None and info["expires_at"] is None
        assert LessonStore(learning_path).all_lessons()[0].id == "les1"
        loaded = SpanStore(tracing_path, "postgres").load("run-legacy")
        assert loaded[0]["span_id"] == "sp" and loaded[0]["attrs"] == {}

        with engine.connect() as conn:
            tenant = conn.execute(
                sa.text("SELECT tenant_id, user_id FROM adr_assistant_chat WHERE text = 'kept'")
            ).one()
            assert tenant.tenant_id == LEGACY_TENANT_ID
            assert tenant.user_id is None

        command.downgrade(config, PARENT)
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT to_regclass('adr_assistant_chat')")).scalar() is None
            assert conn.execute(sa.text("SELECT to_regclass('chat')")).scalar() is None
            kept = conn.execute(sa.text(f'SELECT text FROM "{assistant_schema}".chat')).scalar()
            assert kept == "kept"

        command.upgrade(config, "head")
        dispose_engines()
        assert AssistantStore(assistant_path).chat_history("run-legacy")[0]["text"] == "kept"
        assert LessonStore(learning_path).all_lessons()[0].id == "les1"
        assert SpanStore(tracing_path, "postgres").load("run-legacy")[0]["span_id"] == "sp"
    finally:
        dispose_engines()
        # The tracked_schemas fixture drops exactly the three names registered
        # above; no cleanup here can touch a schema created outside this run.
        engine.dispose()
