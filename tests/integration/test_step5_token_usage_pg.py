"""Step 5 (0006c, NEEDS APPROVAL): the token ledger table is tenant-isolated and append-only."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

sa = pytest.importorskip("sqlalchemy")

from deep_research.persistence import token_usage_store as store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ROWS = [
    {
        "agent": "planner",
        "model_id": "m:free",
        "calls": 2,
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "cost_usd": 0.0,
        "price_source": "free",
    }
]


def _migrate(pg_test_url: str, schema: str) -> str:
    from alembic import command
    from alembic.config import Config

    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    prev = os.environ.get("ADR_DATABASE_URL")
    os.environ["ADR_DATABASE_URL"] = url
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ADR_DATABASE_URL", None)
        else:
            os.environ["ADR_DATABASE_URL"] = prev
    return url


def _app_engine(url: str) -> Any:
    """Engine whose sessions run as the restricted adr_app role (RLS applies)."""
    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    engine = sa.create_engine(normalize_database_url(url), future=True)

    @sa.event.listens_for(engine, "connect")
    def _as_app(dbapi_conn: Any, _record: Any) -> None:
        with dbapi_conn.cursor() as cur:
            cur.execute("SET ROLE adr_app")
        dbapi_conn.commit()

    return engine


def test_ledger_rows_are_tenant_isolated(pg_schema, pg_test_url: str) -> None:
    _engine, schema = pg_schema
    url = _migrate(pg_test_url, schema)
    engine = _app_engine(url)
    try:
        assert store.table_exists(engine)
        assert store.persist(lambda: engine, "tenant-a", "run-1", ROWS) is None
        assert store.persist(lambda: engine, "tenant-b", "run-1", [dict(ROWS[0], agent="evaluator")]) is None
        rows_a = store.load_run_usage(engine, "tenant-a", "run-1")
        rows_b = store.load_run_usage(engine, "tenant-b", "run-1")
        assert [r["agent"] for r in rows_a] == ["planner"] and [r["agent"] for r in rows_b] == ["evaluator"]
        assert rows_a[0]["total_tokens"] == 15 and float(rows_a[0]["cost_usd"]) == 0.0
        # Writing a row for another tenant than the transaction's context is rejected by RLS.
        from deep_research.tenancy.db import tenant_transaction

        with pytest.raises(sa.exc.DBAPIError):
            with tenant_transaction(engine, "tenant-a") as conn:
                conn.execute(
                    sa.text(
                        "INSERT INTO adr_run_token_usage (tenant_id, run_id, agent, model_id, calls, prompt_tokens, "
                        "completion_tokens, total_tokens, cost_usd, price_source) VALUES "
                        "('tenant-b', 'r', 'x', 'm', 1, 0, 0, 1, NULL, 'unknown')"
                    )
                )
        # No tenant context: nothing is visible.
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM adr_run_token_usage")).scalar() == 0
    finally:
        engine.dispose()


def test_ledger_is_append_only_for_the_app_role(pg_schema, pg_test_url: str) -> None:
    engine, schema = pg_schema
    _migrate(pg_test_url, schema)
    with engine.connect() as conn:

        def priv(p: str) -> bool:
            return bool(conn.execute(sa.text("SELECT has_table_privilege('adr_app', 'adr_run_token_usage', :p)"), {"p": p}).scalar())

        assert priv("INSERT") and priv("SELECT") and not priv("UPDATE") and not priv("DELETE")
        forced = conn.execute(
            sa.text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'adr_run_token_usage'::regclass")
        ).scalar()
        assert forced is True
