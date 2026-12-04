"""Adversarial F7 security tests (real PostgreSQL)."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from deep_research.tenancy.api import build_tenant_context, resolve_membership
from deep_research.tenancy.models import Role, memberships, tenancy_metadata, tenants, users


@pytest.fixture
def pg_engine(pg_schema):
    engine, _schema = pg_schema
    tenancy_metadata.create_all(engine)
    yield engine


def _mk_tenant(engine, slug):
    conn = engine.connect()
    tid = str(uuid.uuid4())
    conn.execute(tenants.insert().values(tenant_id=tid, name=slug, slug=f"{slug}-{tid[:8]}", status="active"))
    conn.commit()
    conn.close()
    return tid


def _mk_member(engine, tenant_id, role, status="active"):
    uid = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(users.insert().values(user_id=uid, email=f"{uid}@example.test"))
        conn.execute(
            memberships.insert().values(
                membership_id=str(uuid.uuid4()), tenant_id=tenant_id, user_id=uid, role=role, status=status
            )
        )
    return uid


def _drop_tenants(engine, *tenant_ids):
    for tid in tenant_ids:
        with engine.connect() as c:
            c.execute(tenants.delete().where(tenants.c.tenant_id == tid))
            c.commit()


def test_cross_tenant_membership_denied_and_set_local_does_not_leak(pg_engine):
    # Replaces the jobs-based cross-tenant check (tenancy/jobs.py was removed, U-5).
    t1, t2 = _mk_tenant(pg_engine, "rls-a"), _mk_tenant(pg_engine, "rls-b")
    u1 = _mk_member(pg_engine, t1, "researcher")
    u2 = _mk_member(pg_engine, t2, "viewer")
    assert resolve_membership(pg_engine, tenant_id=t1, user_id=u1) == Role.RESEARCHER
    assert resolve_membership(pg_engine, tenant_id=t1, user_id=u2) is None  # cross-tenant denial
    assert resolve_membership(pg_engine, tenant_id=t2, user_id=u1) is None
    with pytest.raises(PermissionError):
        build_tenant_context(pg_engine, tenant_id=t1, user_id=u2)
    with pytest.raises(PermissionError):
        build_tenant_context(pg_engine, tenant_id=t1, user_id=u1, requested_tenant=t2)  # no tenant switching
    # Confirm SET LOCAL does not leak: a new connection has no tenant setting.
    with pg_engine.connect() as c:
        setting = c.execute(sa.text("SELECT current_setting('app.current_tenant', true)")).scalar()
        assert setting in (None, "")
    _drop_tenants(pg_engine, t1, t2)


def test_missing_or_inactive_membership_denied(pg_engine):
    # Replaces test_missing_tenant_context_job_denied (jobs removed, U-5): wrong tenant id fails closed.
    t1 = _mk_tenant(pg_engine, "mem-b")
    uid = _mk_member(pg_engine, t1, "researcher")
    assert resolve_membership(pg_engine, tenant_id="other-tenant", user_id=uid) is None
    with pytest.raises(PermissionError):
        build_tenant_context(pg_engine, tenant_id="other-tenant", user_id=uid)
    suspended = _mk_member(pg_engine, t1, "researcher", status="suspended")
    assert resolve_membership(pg_engine, tenant_id=t1, user_id=suspended) is None
    unknown_role = _mk_member(pg_engine, t1, "superuser")  # unrecognised role value -> deny by default
    assert resolve_membership(pg_engine, tenant_id=t1, user_id=unknown_role) is None
    _drop_tenants(pg_engine, t1)
