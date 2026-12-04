"""Tenant and organization tables, tenant_id columns, and RLS policies (F7)."""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_tenants_and_rls"
down_revision: str | None = "0002_grounded_rag_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_TABLES = ("adr_tenants", "adr_organizations", "adr_users", "adr_memberships", "adr_invitations", "adr_audit_logs")


def upgrade() -> None:
    # Tenant tables.
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_tenants (
        tenant_id VARCHAR(36) PRIMARY KEY,
        name VARCHAR(200) NOT NULL,
        slug VARCHAR(100) NOT NULL UNIQUE,
        status VARCHAR(32) NOT NULL DEFAULT 'active',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """)
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_organizations (
        org_id VARCHAR(36) PRIMARY KEY,
        tenant_id VARCHAR(36) NOT NULL REFERENCES adr_tenants(tenant_id) ON DELETE CASCADE,
        name VARCHAR(200) NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """)
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_users (
        user_id VARCHAR(36) PRIMARY KEY,
        email VARCHAR(320) NOT NULL UNIQUE,
        display_name VARCHAR(200),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """)
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_memberships (
        membership_id VARCHAR(36) PRIMARY KEY,
        tenant_id VARCHAR(36) NOT NULL REFERENCES adr_tenants(tenant_id) ON DELETE CASCADE,
        user_id VARCHAR(36) NOT NULL REFERENCES adr_users(user_id) ON DELETE CASCADE,
        org_id VARCHAR(36) REFERENCES adr_organizations(org_id) ON DELETE CASCADE,
        role VARCHAR(32) NOT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'active',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, user_id)
    );
    """)
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_invitations (
        invitation_id VARCHAR(36) PRIMARY KEY,
        tenant_id VARCHAR(36) NOT NULL REFERENCES adr_tenants(tenant_id) ON DELETE CASCADE,
        email VARCHAR(320) NOT NULL,
        role VARCHAR(32) NOT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'pending',
        expires_at TIMESTAMPTZ NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """)
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_audit_logs (
        audit_id VARCHAR(36) PRIMARY KEY,
        tenant_id VARCHAR(36),
        actor_user_id VARCHAR(36),
        action VARCHAR(128) NOT NULL,
        resource_type VARCHAR(64),
        resource_id VARCHAR(128),
        outcome VARCHAR(32) NOT NULL,
        metadata TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    """)
    # Add tenant_id to research_sessions (nullable for backward compat).
    op.execute("ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(36);")
    # Add tenant_id to rag chunks (only if the table exists).
    op.execute("""
    DO $rag$ BEGIN
        IF to_regclass('adr_rag_doc_chunks') IS NOT NULL THEN
            ALTER TABLE adr_rag_doc_chunks ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(36);
        END IF;
    END $rag$;
    """)

    # RLS policies: enable on tenant-scoped tables.
    for tbl in ("research_sessions", "adr_memberships", "adr_invitations", "adr_audit_logs"):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(f"""
        DO $rls$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='{tbl}' AND policyname='tenant_isolation') THEN
                CREATE POLICY tenant_isolation ON {tbl}
                USING (tenant_id IS NULL OR tenant_id = current_setting('app.current_tenant', true))
                WITH CHECK (tenant_id IS NULL OR tenant_id = current_setting('app.current_tenant', true));
            END IF;
        END $rls$;
        """)
    # RAG table is optional (pgvector); only apply if present.
    op.execute("""
    DO $ragrls$ BEGIN
        IF to_regclass('adr_rag_doc_chunks') IS NOT NULL THEN
            ALTER TABLE adr_rag_doc_chunks ENABLE ROW LEVEL SECURITY;
            ALTER TABLE adr_rag_doc_chunks FORCE ROW LEVEL SECURITY;
            IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='adr_rag_doc_chunks' AND policyname='tenant_isolation') THEN
                CREATE POLICY tenant_isolation ON adr_rag_doc_chunks
                USING (tenant_id IS NULL OR tenant_id = current_setting('app.current_tenant', true))
                WITH CHECK (tenant_id IS NULL OR tenant_id = current_setting('app.current_tenant', true));
            END IF;
        END IF;
    END $ragrls$;
    """)


def downgrade() -> None:
    # Additive only; do not drop data.
    pass
