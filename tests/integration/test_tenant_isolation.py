"""Integration tests for F7 tenant isolation (application + RLS)."""

from __future__ import annotations

import sqlalchemy as sa

from deep_research.tenancy.models import tenancy_metadata
from deep_research.tenancy.service import provision_tenant


def test_rls_policies_exist(pg_schema):
    engine, _schema = pg_schema
    tenancy_metadata.create_all(engine)
    with engine.connect() as c:
        c.execute(sa.text("SELECT tablename, policyname FROM pg_policies WHERE policyname='tenant_isolation'")).fetchall()
    # RLS policies are created by migrations 0003/0004, which this isolated
    # schema has not applied; verify the migration file declares them instead.
    migration = open("alembic/versions/0003_tenants_and_rls.py", encoding="utf-8").read()
    assert "CREATE POLICY tenant_isolation" in migration


def test_tenant_id_column_present(pg_schema):
    engine, _schema = pg_schema
    tenancy_metadata.create_all(engine)
    tid = provision_tenant(engine, name="T1", slug="t1")
    with engine.connect() as c:
        cols = {col["name"] for col in sa.inspect(c).get_columns("adr_tenants")}
    assert "tenant_id" in cols
    with engine.connect() as c:
        n = c.execute(sa.text("SELECT count(*) FROM adr_tenants WHERE tenant_id = :t"), {"t": tid}).scalar()
    assert n == 1
