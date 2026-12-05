"""P0-5 PostgreSQL: the security-audit row is written inside tenant context and RLS-isolated."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa

from deep_research.tenancy.audit import record_audit
from deep_research.tenancy.db import tenant_transaction
from tests.conftest import _alembic_upgrade_head

TENANT_A = "t-p05-a-" + uuid4().hex[:8]
TENANT_B = "t-p05-b-" + uuid4().hex[:8]
USER = "u-p05-" + uuid4().hex[:8]


def _app_engine(pg_test_url: str, schema: str) -> sa.Engine:
    """Engine whose sessions run as restricted ``adr_app`` (FORCE RLS applies)."""
    engine = sa.create_engine(pg_test_url, pool_pre_ping=True, future=True)

    @sa.event.listens_for(engine, "connect")
    def _as_app(dbapi_conn: Any, _record: Any) -> None:
        with dbapi_conn.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema}"')
            cursor.execute("SET ROLE adr_app")
        dbapi_conn.commit()

    return engine


def test_record_audit_row_is_tenant_scoped_and_rls_isolated(pg_schema, pg_test_url: str) -> None:
    _engine, schema = pg_schema
    separator = "&" if "?" in pg_test_url else "?"
    schema_url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    _alembic_upgrade_head(schema_url)

    app = _app_engine(pg_test_url, schema)
    try:
        audit_id = record_audit(
            app,
            tenant_id=TENANT_A,
            actor_user_id=USER,
            action="permission_denied",
            resource_type="http_request",
            outcome="denied",
        )

        # The writing tenant can read its own row under RLS.
        with tenant_transaction(app, TENANT_A) as conn:
            row = conn.execute(
                sa.text("SELECT tenant_id, actor_user_id, action, outcome, resource_type FROM adr_audit_logs WHERE audit_id = :a"),
                {"a": audit_id},
            ).one()
        assert row.tenant_id == TENANT_A
        assert row.actor_user_id == USER
        assert row.action == "permission_denied"
        assert row.outcome == "denied"
        assert row.resource_type == "http_request"

        # A second tenant cannot read the row under RLS.
        with tenant_transaction(app, TENANT_B) as conn:
            foreign = conn.execute(sa.text("SELECT audit_id FROM adr_audit_logs WHERE audit_id = :a"), {"a": audit_id}).all()
        assert foreign == []

        # Without any tenant context, the row is invisible too.
        with app.connect() as conn:
            assert conn.execute(sa.text("SELECT count(*) FROM adr_audit_logs WHERE audit_id = :a"), {"a": audit_id}).scalar() == 0

        # Evidence of the original defect: a plain connect() insert as adr_app
        # (no app.current_tenant) is rejected by FORCE RLS.
        with pytest.raises(sa.exc.DBAPIError):
            with app.begin() as conn:
                conn.execute(
                    sa.text("INSERT INTO adr_audit_logs (audit_id, tenant_id, action, outcome) VALUES (:a, :t, 'forged', 'denied')"),
                    {"a": str(uuid4()), "t": TENANT_A},
                )
    finally:
        app.dispose()
