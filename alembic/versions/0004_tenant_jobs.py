"""Persistent tenant-aware jobs (F7-C5)."""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004_tenant_jobs"
down_revision: str | None = "0003_tenants_and_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE IF NOT EXISTS adr_jobs (
        job_id VARCHAR(36) PRIMARY KEY,
        tenant_id VARCHAR(36) NOT NULL,
        owner_user_id VARCHAR(36),
        operation VARCHAR(64) NOT NULL,
        input_artifact_refs TEXT NOT NULL DEFAULT '[]',
        state VARCHAR(32) NOT NULL DEFAULT 'QUEUED',
        progress INTEGER NOT NULL DEFAULT 0,
        result_artifact_refs TEXT NOT NULL DEFAULT '[]',
        error_class VARCHAR(128),
        attempts INTEGER NOT NULL DEFAULT 0,
        idempotency_key VARCHAR(128),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        started_at TIMESTAMPTZ,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        completed_at TIMESTAMPTZ,
        UNIQUE (tenant_id, idempotency_key)
    );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_adr_jobs_tenant_state ON adr_jobs (tenant_id, state);")
    op.execute("ALTER TABLE adr_jobs ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE adr_jobs FORCE ROW LEVEL SECURITY;")
    op.execute("""
    DO $rls$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='adr_jobs' AND policyname='tenant_isolation') THEN
            CREATE POLICY tenant_isolation ON adr_jobs
            USING (tenant_id = current_setting('app.current_tenant', true))
            WITH CHECK (tenant_id = current_setting('app.current_tenant', true));
        END IF;
    END $rls$;
    """)


def downgrade() -> None:
    pass
