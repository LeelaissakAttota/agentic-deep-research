"""F7 adversarial isolation tests executed as a real restricted PostgreSQL role.

The isolation assertions never use the migration owner or a superuser. A
temporary LOGIN role with NOSUPERUSER / NOBYPASSRLS is granted only DML on the
tenant tables, and every cross-tenant check runs as that role.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url

from deep_research.tenancy.db import tenant_transaction

RLS_TABLES = (
    "research_sessions",
    "adr_rag_doc_chunks",
    "adr_memberships",
    "adr_audit_logs",
)


def _strict_policies(conn: sa.Connection) -> None:
    for table in RLS_TABLES:
        conn.execute(sa.text(f"ALTER TABLE IF EXISTS {table} ENABLE ROW LEVEL SECURITY"))
        conn.execute(sa.text(f"ALTER TABLE IF EXISTS {table} FORCE ROW LEVEL SECURITY"))
        conn.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation ON {table}"))
        conn.execute(
            sa.text(
                f"CREATE POLICY tenant_isolation ON {table} "
                "USING (tenant_id = current_setting('app.current_tenant', true)) "
                "WITH CHECK (tenant_id = current_setting('app.current_tenant', true))"
            )
        )


@pytest.fixture
def restricted_pg(pg_test_url: str):
    """Yield ``(restricted_engine, owner_engine, t1, t2)`` with seeded data."""
    owner = sa.create_engine(pg_test_url)
    role = "adr_rls_" + uuid4().hex[:10]
    password = uuid4().hex
    t1 = "t-" + uuid4().hex[:8]
    t2 = "t-" + uuid4().hex[:8]

    with owner.begin() as conn:
        conn.execute(
            sa.text(
                f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '{password}'"
            )
        )
        conn.execute(sa.text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        conn.execute(
            sa.text(
                "CREATE TABLE IF NOT EXISTS adr_rag_doc_chunks ("
                "chunk_id VARCHAR(64) PRIMARY KEY, tenant_id VARCHAR(36), session_id VARCHAR(64), "
                "model VARCHAR(200), chunk_text TEXT, embedding vector(64))"
            )
        )
        _strict_policies(conn)
        for table in (*RLS_TABLES, "adr_tenants", "adr_users"):
            conn.execute(sa.text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {role}"))

        for tid in (t1, t2):
            conn.execute(
                sa.text(
                    "INSERT INTO adr_tenants (tenant_id, name, slug, status, created_at, updated_at) "
                    "VALUES (:id, :name, :slug, 'active', now(), now())"
                ),
                {"id": tid, "name": tid, "slug": tid},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO research_sessions "
                    "(session_id, request_id, status, schema_version, saved_at, payload, tenant_id) "
                    "VALUES (:sid, :rid, 'completed', 1, now(), '{}', :tid)"
                ),
                {"sid": str(uuid4()), "rid": str(uuid4()), "tid": tid},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO adr_rag_doc_chunks "
                    "(chunk_id, tenant_id, session_id, run_id, model, source_url, kind, ord, title, section, "
                    "chunk_text, citations, embedding) "
                    "VALUES (:cid, :tid, :sid, :rid, 'm', '', 'report', 0, '', '', 'text', '[]', CAST(:vec AS vector(64)))"
                ),
                {
                    "cid": str(uuid4()),
                    "tid": tid,
                    "sid": str(uuid4()),
                    "rid": str(uuid4()),
                    "vec": "[" + ",".join(["0.1"] * 64) + "]",
                },
            )
            conn.execute(
                sa.text(
                    "INSERT INTO adr_audit_logs "
                    "(audit_id, tenant_id, actor_user_id, action, outcome, created_at) "
                    "VALUES (:aid, :tid, 'user-1', 'test.seed', 'success', now())"
                ),
                {"aid": str(uuid4()), "tid": tid},
            )

    url = make_url(pg_test_url).set(username=role, password=password)
    engine = sa.create_engine(url, pool_pre_ping=True, future=True)
    try:
        yield engine, owner, t1, t2
    finally:
        engine.dispose()
        with owner.begin() as conn:
            # Remove the seeded rows (placeholder '{}' payloads) so later tests that list the
            # shared schema never read this fixture's data.
            for table in ("adr_audit_logs", "adr_rag_doc_chunks", "research_sessions"):
                conn.execute(sa.text(f"DELETE FROM {table} WHERE tenant_id IN (:a, :b)"), {"a": t1, "b": t2})
            conn.execute(sa.text("DELETE FROM adr_tenants WHERE tenant_id IN (:a, :b)"), {"a": t1, "b": t2})
            conn.execute(sa.text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}"))
            conn.execute(sa.text(f"REVOKE ALL ON SCHEMA public FROM {role}"))
            conn.execute(sa.text(f"DROP ROLE IF EXISTS {role}"))
        owner.dispose()


def test_restricted_role_properties(restricted_pg):
    engine, _, _, _ = restricted_pg
    with engine.connect() as conn:
        identity = conn.execute(sa.text("SELECT current_user, current_setting('is_superuser')")).one()
        assert identity[0].startswith("adr_rls_")
        assert identity[1] == "off"
        flags = conn.execute(
            sa.text(
                "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        assert tuple(flags) == (False, False, False, False)
        privileges = conn.execute(
            sa.text(
                "SELECT has_table_privilege(current_user, 'research_sessions', 'SELECT'), "
                "has_table_privilege(current_user, 'research_sessions', 'INSERT'), "
                "has_table_privilege(current_user, 'research_sessions', 'UPDATE'), "
                "has_table_privilege(current_user, 'research_sessions', 'DELETE')"
            )
        ).one()
        assert tuple(privileges) == (True, True, True, True)
        owns_table = conn.execute(
            sa.text(
                "SELECT tableowner = current_user FROM pg_tables WHERE schemaname='public' "
                "AND tablename='research_sessions'"
            )
        ).scalar()
        assert owns_table is False


def test_missing_tenant_context_denies_all_rows(restricted_pg):
    engine, _, _, _ = restricted_pg
    with engine.connect() as conn:
        for table in ("research_sessions", "adr_audit_logs", "adr_rag_doc_chunks", "adr_memberships"):
            assert conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar() == 0
        assert conn.execute(sa.text("SELECT current_setting('app.current_tenant', true)")).scalar() in (None, "")


def test_cross_tenant_select_update_delete_and_insert(restricted_pg):
    engine, owner, t1, t2 = restricted_pg
    with owner.connect() as conn:
        sid2 = conn.execute(
            sa.text("SELECT session_id FROM research_sessions WHERE tenant_id = :t"), {"t": t2}
        ).scalar()
    with tenant_transaction(engine, t1) as conn:
        assert (
            conn.execute(sa.text("SELECT session_id FROM research_sessions WHERE tenant_id = :t"), {"t": t2}).all()
            == []
        )
        assert (
            conn.execute(sa.text("UPDATE research_sessions SET status='blocked' WHERE session_id = :s"), {"s": sid2}).rowcount
            == 0
        )
        assert conn.execute(sa.text("DELETE FROM research_sessions WHERE session_id = :s"), {"s": sid2}).rowcount == 0
        with pytest.raises(sa.exc.SQLAlchemyError):
            conn.execute(
                sa.text(
                    "INSERT INTO research_sessions "
                    "(session_id, request_id, status, schema_version, saved_at, payload, tenant_id) "
                    "VALUES (:sid, :rid, 'completed', 1, now(), '{}', :tid)"
                ),
                {"sid": str(uuid4()), "rid": str(uuid4()), "tid": t2},
            )
    with owner.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT status FROM research_sessions WHERE session_id = :s"), {"s": sid2}).scalar()
            == "completed"
        )


def test_pool_context_cleanup_and_no_leakage(restricted_pg):
    engine, _, t1, _ = restricted_pg
    with tenant_transaction(engine, t1) as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar() == 1
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar() == 0
        assert conn.execute(sa.text("SELECT current_setting('app.current_tenant', true)")).scalar() in (None, "")


def test_cross_tenant_vector_and_audit_log_access(restricted_pg):
    engine, owner, t1, t2 = restricted_pg
    with owner.connect() as conn:
        audit2 = conn.execute(sa.text("SELECT audit_id FROM adr_audit_logs WHERE tenant_id = :t"), {"t": t2}).scalar()
    assert audit2 is not None
    with tenant_transaction(engine, t1) as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM adr_rag_doc_chunks WHERE tenant_id = :t"), {"t": t2}).scalar()
            == 0
        )
        assert conn.execute(sa.text("SELECT audit_id FROM adr_audit_logs WHERE tenant_id = :t"), {"t": t2}).all() == []
        assert conn.execute(sa.text("SELECT audit_id FROM adr_audit_logs WHERE audit_id = :a"), {"a": audit2}).all() == []
        assert (
            conn.execute(sa.text("UPDATE adr_audit_logs SET action = 'tampered' WHERE audit_id = :a"), {"a": audit2}).rowcount
            == 0
        )
        assert conn.execute(sa.text("DELETE FROM adr_audit_logs WHERE audit_id = :a"), {"a": audit2}).rowcount == 0
        with pytest.raises(sa.exc.SQLAlchemyError):
            conn.execute(
                sa.text(
                    "INSERT INTO adr_audit_logs (audit_id, tenant_id, action, outcome, created_at) "
                    "VALUES (:aid, :tid, 'forged', 'success', now())"
                ),
                {"aid": str(uuid4()), "tid": t2},
            )
    with owner.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT action FROM adr_audit_logs WHERE audit_id = :a"), {"a": audit2}).scalar()
            == "test.seed"
        )
