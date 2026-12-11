"""Scheduled research (0009, NEEDS APPROVAL): migration round trip, strict RLS, no double claim.

Runs only against disposable schemas on ``ADR_TEST_DATABASE_URL`` (CI); never a real database.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from deep_research.control.schedules_store import ScheduleSpec, ScheduleStore
from deep_research.tenancy.db import tenant_transaction

sa = pytest.importorskip("sqlalchemy")

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 12, 11, 7, 0, tzinfo=IST)
DUE = datetime(2026, 12, 11, 8, 0, tzinfo=IST)
SPEC = ScheduleSpec("gold", "gold market news", "daily", 0, 8)


def _alembic(pg_test_url: str, schema: str, action: str, target: str) -> str:
    from alembic import command
    from alembic.config import Config

    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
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


def test_migration_up_down_and_policy(pg_schema: Any, pg_test_url: str) -> None:
    engine, schema = pg_schema
    _alembic(pg_test_url, schema, "upgrade", "head")
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT to_regclass('research_schedules')")).scalar()
        forced = conn.execute(
            sa.text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'research_schedules'::regclass")
        ).scalar()
        assert forced is True
        for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert conn.execute(sa.text("SELECT has_table_privilege('adr_app', 'research_schedules', :p)"), {"p": priv}).scalar()
    _alembic(pg_test_url, schema, "downgrade", "0008_aux_tenant_scope")
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT to_regclass('research_schedules')")).scalar() is None
        assert conn.execute(sa.text("SELECT to_regclass('adr_jobs')")).scalar()  # older tables untouched
    _alembic(pg_test_url, schema, "upgrade", "head")
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT to_regclass('research_schedules')")).scalar()


def test_rls_isolates_tenants(pg_schema: Any, pg_test_url: str) -> None:
    _engine, schema = pg_schema
    url = _alembic(pg_test_url, schema, "upgrade", "head")
    engine = _app_engine(url)
    try:
        store = ScheduleStore(engine)
        a = store.create("tenant-a", SPEC, now=T0)
        b = store.create("tenant-b", SPEC, now=T0)  # same name, other tenant: allowed
        assert [s.id for s in store.list("tenant-a")] == [a.id]
        assert store.get("tenant-b", a.id) is None
        assert store.update("tenant-b", a.id, enabled=False) is None
        assert store.delete("tenant-b", a.id) is False
        assert store.get("tenant-a", a.id) is not None and store.get("tenant-b", b.id) is not None
        with pytest.raises(ValueError, match="already exists"):
            store.create("tenant-a", SPEC, now=T0)
        with pytest.raises(sa.exc.DBAPIError):
            with tenant_transaction(engine, "tenant-a") as conn:
                conn.execute(
                    sa.text(
                        "INSERT INTO research_schedules (tenant_id, name, query, frequency, minute, hour) "
                        "VALUES ('tenant-b', 'x', 'q', 'daily', 0, 8)"
                    )
                )
        with engine.connect() as conn:  # no tenant context: nothing is visible
            assert conn.execute(sa.text("SELECT count(*) FROM research_schedules")).scalar() == 0
    finally:
        engine.dispose()


def test_claim_due_never_double_claims(pg_schema: Any, pg_test_url: str) -> None:
    _engine, schema = pg_schema
    url = _alembic(pg_test_url, schema, "upgrade", "head")
    engine = _app_engine(url)
    try:
        store = ScheduleStore(engine)
        item = store.create("tenant-a", SPEC, now=T0)
        store.create("tenant-b", SPEC, now=T0)
        claimed = store.claim_due(DUE, 10, ("tenant-a",))
        assert [c.id for c in claimed] == [item.id]
        assert claimed[0].next_run_at == datetime(2026, 12, 12, 8, 0, tzinfo=IST)
        assert store.claim_due(DUE, 10, ("tenant-a",)) == []
        store.record_result("tenant-a", item.id, "run-1", "started", DUE)
        row = store.get("tenant-a", item.id)
        assert row is not None and row.last_run_id == "run-1" and row.last_status == "started"

        # Concurrent workers: a row locked by one claim is skipped (SKIP LOCKED), never claimed twice.
        later = DUE + timedelta(days=1)
        locked = threading.Event()
        release = threading.Event()

        def hold_lock() -> None:
            with tenant_transaction(engine, "tenant-a") as conn:
                conn.execute(sa.text("SELECT id FROM research_schedules FOR UPDATE"))
                locked.set()
                release.wait(10)

        holder = threading.Thread(target=hold_lock, daemon=True)
        holder.start()
        assert locked.wait(10)
        try:
            assert store.claim_due(later, 10, ("tenant-a",)) == []
        finally:
            release.set()
            holder.join(10)
        results: list[int] = []
        workers = [threading.Thread(target=lambda: results.append(len(store.claim_due(later, 10, ("tenant-a",))))) for _ in range(4)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(10)
        assert sum(results) == 1
    finally:
        engine.dispose()
