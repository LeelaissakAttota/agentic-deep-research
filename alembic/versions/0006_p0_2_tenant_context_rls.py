"""P0-2 / F-01: production tenant-context wiring, restricted roles, strict RLS.

Owner decisions D1/D9 (binding):

* ``adr_app`` runtime role: LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEDB,
  NOCREATEROLE, NOINHERIT; it owns no table and runs no DDL. Login password is
  provisioned out of band (never stored in this migration); a local .env key
  (printed by key name only) holds it for the app runtime.
* ``adr_migrator``: separate owner connection used ONLY for migrations/DDL
  (Alembic). The application runtime never connects with it.
* ``adr_tenants`` / ``adr_users``: ADMIN-ONLY. RLS enabled + forced; no adr_app
  grants. adr_app keeps only the minimum read on ``adr_memberships`` needed for
  its own membership resolution (under RLS); no INSERT/UPDATE/DELETE on the
  identity tables.
* ENABLE + FORCE ROW LEVEL SECURITY on every tenant-owned table. Strict
  policies: a missing/empty ``app.current_tenant`` matches no row; NULL-tenant
  rows are QUARANTINED (invisible, never auto-backfilled, never assigned).
* Additive tenant indexes only. No data is dropped, rewritten or backfilled.

Forward-only. ``downgrade`` is a no-op (additive-only policy).

Revision ID: 0006_p0_2_tenant_context_rls
Revises: 0005_app_role_and_rls
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_p0_2_tenant_context_rls"
down_revision: str | None = "0005_app_role_and_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "adr_app"
MIGRATOR_ROLE = "adr_migrator"

# Tenant-owned tables carrying a tenant_id; strict isolation per row.
RLS_TENANT_TABLES = (
    "research_sessions",
    "adr_rag_doc_chunks",
    "adr_jobs",
    "adr_memberships",
    "adr_invitations",
    "adr_audit_logs",
    "adr_organizations",
)
# Global identity tables: admin-only, no tenant column, no adr_app grant.
RLS_ADMIN_TABLES = ("adr_tenants", "adr_users")

# All tables adr_app may touch; never owns.
ALL_TENANT_TABLES = RLS_TENANT_TABLES + RLS_ADMIN_TABLES

_TENANT_MATCH = "tenant_id = current_setting('app.current_tenant', true)"

# Additive tenant indexes (no backfill; safe on existing data).
_TENANT_INDEXES = (
    ("research_sessions", "ix_research_sessions_tenant_id", "tenant_id"),
    ("adr_rag_doc_chunks", "ix_adr_rag_doc_chunks_tenant_id", "tenant_id"),
    ("adr_audit_logs", "ix_adr_audit_logs_tenant_id", "tenant_id"),
    ("adr_organizations", "ix_adr_organizations_tenant_id", "tenant_id"),
    ("adr_invitations", "ix_adr_invitations_tenant_id", "tenant_id"),
)


def _ensure_role(name: str, attrs: str) -> None:
    op.execute(
        f"""
        DO $role$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{name}') THEN
                CREATE ROLE {name} {attrs};
            ELSE
                ALTER ROLE {name} {attrs};
            END IF;
        END $role$;
        """
    )


def upgrade() -> None:
    # --- Roles (D1) ---------------------------------------------------------
    _ensure_role(APP_ROLE, "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS")
    _ensure_role(MIGRATOR_ROLE, "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS")

    op.execute(
        """
        DO $schema$ BEGIN
            EXECUTE format('GRANT USAGE ON SCHEMA %I TO adr_app', current_schema());
            EXECUTE format('GRANT USAGE, CREATE ON SCHEMA %I TO adr_migrator', current_schema());
        END $schema$;
        """
    )

    # adr_app owns no table; it only ever had DML. Revoke anything broader.
    op.execute(f"REVOKE CREATE ON SCHEMA public FROM {APP_ROLE};")
    for table in ALL_TENANT_TABLES:
        op.execute(
            f"""
            DO $rev$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE 'REVOKE ALL ON {table} FROM {APP_ROLE}';
                END IF;
            END $rev$;
            """
        )

    # --- Least-privilege grants for adr_app (D1/D9) -------------------------
    # research_sessions + RAG + jobs + invitations + audit + orgs: DML.
    for table in (
        "research_sessions",
        "adr_rag_doc_chunks",
        "adr_jobs",
        "adr_invitations",
        "adr_audit_logs",
        "adr_organizations",
    ):
        op.execute(
            f"""
            DO $grant$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}';
                END IF;
            END $grant$;
            """
        )
    # adr_memberships: minimum read for own membership resolution under RLS.
    op.execute(
        f"""
        DO $grant$ BEGIN
            IF to_regclass('adr_memberships') IS NOT NULL THEN
                EXECUTE 'GRANT SELECT ON adr_memberships TO {APP_ROLE}';
            END IF;
        END $grant$;
        """
    )
    # adr_tenants / adr_users: ADMIN-ONLY. No grants to adr_app. Explicitly
    # deny any INSERT/UPDATE/DELETE (and SELECT) regardless of prior state.
    for table in RLS_ADMIN_TABLES:
        op.execute(
            f"""
            DO $rev$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE 'REVOKE INSERT, UPDATE, DELETE, SELECT ON {table} FROM {APP_ROLE}';
                END IF;
            END $rev$;
            """
        )

    # --- Strict RLS: ENABLE + FORCE on all tenant-owned + identity tables ---
    for table in ALL_TENANT_TABLES:
        op.execute(f"ALTER TABLE IF EXISTS {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE IF EXISTS {table} FORCE ROW LEVEL SECURITY;")

    # Tenant-owned tables: a row is visible/writable iff app.current_tenant
    # matches its tenant_id. Missing/empty context matches nothing; NULL-tenant
    # rows are quarantined (never visible, never written).
    for table in RLS_TENANT_TABLES:
        op.execute(
            f"""
            DO $rls$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    DROP POLICY IF EXISTS tenant_isolation ON {table};
                    CREATE POLICY tenant_isolation ON {table}
                        USING ({_TENANT_MATCH})
                        WITH CHECK ({_TENANT_MATCH});
                END IF;
            END $rls$;
            """
        )

    # adr_tenants / adr_users: admin-only; nothing for adr_app.
    for table in RLS_ADMIN_TABLES:
        op.execute(
            f"""
            DO $rls$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    DROP POLICY IF EXISTS admin_only ON {table};
                    CREATE POLICY admin_only ON {table} USING (false) WITH CHECK (false);
                END IF;
            END $rls$;
            """
        )

    # --- Additive tenant indexes (D6; no backfill) --------------------------
    for table, index, column in _TENANT_INDEXES:
        op.execute(
            f"""
            DO $idx$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE 'CREATE INDEX IF NOT EXISTS {index} ON {table} ({column})';
                END IF;
            END $idx$;
            """
        )

    # adr_migrator owns the tenant tables; adr_app explicitly does not.
    for table in ALL_TENANT_TABLES + ("research_sessions", "schema_metadata"):
        op.execute(
            f"""
            DO $own$ BEGIN
                IF to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE format('ALTER TABLE %s OWNER TO {MIGRATOR_ROLE}', '{table}');
                END IF;
            END $own$;
            """
        )


def downgrade() -> None:
    """Additive-only policy: never drop roles, policies, indexes, tables or data."""
    pass
