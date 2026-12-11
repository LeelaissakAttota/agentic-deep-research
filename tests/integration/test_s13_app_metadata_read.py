"""S-13: the restricted runtime role can verify the Alembic head and nothing more.

Real PostgreSQL only. Runs Alembic into an isolated schema, then checks the
grants and runs the runtime head check while ``SET ROLE adr_app`` is active.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

sa = pytest.importorskip("sqlalchemy")

from deep_research.persistence.migrations import (  # noqa: E402
    REQUIRED_ALEMBIC_HEAD,
    ensure_restricted_role,
    ensure_schema_at_head,
)

ROOT = Path(__file__).resolve().parents[2]


def _alembic(url: str, action: str, target: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    prev = os.environ.get("ADR_DATABASE_URL")
    os.environ["ADR_DATABASE_URL"] = url
    try:
        getattr(command, action)(cfg, target)
    finally:
        if prev is None:
            os.environ.pop("ADR_DATABASE_URL", None)
        else:
            os.environ["ADR_DATABASE_URL"] = prev


def _schema_url(pg_test_url: str, schema: str) -> str:
    separator = "&" if "?" in pg_test_url else "?"
    return f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"


def _as_app_role(pg_test_url: str, schema: str) -> sa.Engine:
    engine = sa.create_engine(pg_test_url)

    @sa.event.listens_for(engine, "connect")
    def _scope(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f'SET search_path TO "{schema}"')
            cursor.execute("SET ROLE adr_app")
        finally:
            cursor.close()
        dbapi_connection.commit()

    return engine


def _privileges(engine: sa.Engine, table: str) -> tuple[bool, bool]:
    with engine.connect() as conn:
        row = conn.execute(
            sa.text(
                "SELECT has_table_privilege('adr_app', :t, 'SELECT'), has_table_privilege('adr_app', :t, 'INSERT,UPDATE,DELETE,TRUNCATE')"
            ),
            {"t": table},
        ).one()
    return bool(row[0]), bool(row[1])


def test_head_is_the_s13_revision() -> None:
    # Additive revisions after S-13 keep the metadata-read grants intact.
    assert REQUIRED_ALEMBIC_HEAD in {
        "0006a_s13_app_metadata_read",
        "0006b_hitl_state",
        "0006c_run_token_usage",
        "0007_hnsw_rag_embedding",
        "0008_aux_tenant_scope",
        "0009_research_schedules",
    }


def test_app_role_reads_version_tables_only_and_passes_runtime_checks(pg_schema, pg_test_url: str) -> None:
    engine, schema = pg_schema
    _alembic(_schema_url(pg_test_url, schema), "upgrade", "head")
    for table in ("alembic_version", "schema_metadata"):
        assert _privileges(engine, table) == (True, False), table
    app = _as_app_role(pg_test_url, schema)
    try:
        assert ensure_schema_at_head(app) == REQUIRED_ALEMBIC_HEAD
        assert ensure_restricted_role(app) == "adr_app"
        with app.connect() as conn, pytest.raises(sa.exc.ProgrammingError):
            conn.execute(sa.text("DELETE FROM alembic_version"))
    finally:
        app.dispose()


def test_downgrade_revokes_only_the_s13_grants(pg_schema, pg_test_url: str) -> None:
    engine, schema = pg_schema
    url = _schema_url(pg_test_url, schema)
    _alembic(url, "upgrade", "head")
    _alembic(url, "downgrade", "0006_p0_2_tenant_context_rls")
    for table in ("alembic_version", "schema_metadata"):
        assert _privileges(engine, table) == (False, False), table
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT has_table_privilege('adr_app', 'research_sessions', 'SELECT')")).scalar() is True
    _alembic(url, "upgrade", "head")  # re-apply is clean
    assert _privileges(engine, "alembic_version") == (True, False)
