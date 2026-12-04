"""Restricted application role, strict tenant RLS, and least-privilege grants (F7-01).

The application must connect with a non-superuser, non-owner, NOBYPASSRLS role.
This migration creates that role (without login credentials) and grants only the
DML privileges required by tenant-scoped tables. Operators must provision a
login/password for the role out of band and use it in ``ADR_DATABASE_URL``.

RLS policies are strict: a row is visible only when ``app.current_tenant`` is
set and equals its ``tenant_id``. NULL tenant rows are not visible to the
application role, so a missing context fails closed.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_app_role_and_rls"
down_revision: str | None = "0004_tenant_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "adr_app"
GRANT_TABLES = (
    "research_sessions",
    "adr_rag_doc_chunks",
    "adr_jobs",
    "adr_memberships",
    "adr_invitations",
    "adr_audit_logs",
    "adr_tenants",
    "adr_organizations",
    "adr_users",
)
# Global identity tables have no tenant_id column; they need grants but no RLS.
RLS_TABLES = (
    "research_sessions",
    "adr_rag_doc_chunks",
    "adr_jobs",
    "adr_memberships",
    "adr_invitations",
    "adr_audit_logs",
    "adr_organizations",
)


def upgrade() -> None:
    # Create a non-superuser, non-owner, NOBYPASSRLS application role. It has no
    # login credentials: the operator sets LOGIN/PASSWORD and owns that secret.
    op.execute(
        """
        DO $role$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'adr_app') THEN
                CREATE ROLE adr_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
            ELSE
                ALTER ROLE adr_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            END IF;
        END $role$;
        """
    )

    # The role can use the active schema but owns none of the tenant tables.
    op.execute(
        """
        DO $schema$ BEGIN
            EXECUTE format('GRANT USAGE ON SCHEMA %I TO adr_app', current_schema());
        END $schema$;
        """
    )

    for table in GRANT_TABLES:
        op.execute(
            f"""
            DO $grant$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO adr_app';
                END IF;
            END $grant$;
            """
        )

    # Strict policies: no tenant context means no row is visible or writable.
    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE IF EXISTS {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE IF EXISTS {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            DO $rls$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    DROP POLICY IF EXISTS tenant_isolation ON {table};
                    CREATE POLICY tenant_isolation ON {table}
                        USING (tenant_id = current_setting('app.current_tenant', true))
                        WITH CHECK (tenant_id = current_setting('app.current_tenant', true));
                END IF;
            END $rls$;
            """
        )


def downgrade() -> None:
    """Additive-only policy: never drop roles, policies, tables or data."""
    pass
