"""Scheduled research: per-tenant recurring research definitions.

NEEDS OWNER APPROVAL before it is applied to any real database.

``research_schedules`` holds one row per saved schedule (name, query, cadence in
the schedule's own time zone, enabled flag and the last/next run bookkeeping).
Queries are user text only: never keys, tokens or URLs with credentials.

Tenant-owned: ``tenant_id`` is NOT NULL and the table gets the same strict RLS
as the other tenant tables (ENABLE + FORCE, a row is visible/writable only when
``tenant_id = current_setting('app.current_tenant', true)``). ``adr_app`` gets
SELECT/INSERT/UPDATE/DELETE (schedules are edited and deleted from the control
API); ``adr_migrator`` owns the table.

The scheduler worker claims due rows per tenant inside a tenant transaction
(``SELECT ... FOR UPDATE SKIP LOCKED``), so it never needs BYPASSRLS.

Additive. ``downgrade`` drops only this table and its policy (schedule
definitions only, no research data); take a pg_dump first if they matter.

Revision ID: 0009_research_schedules
Revises: 0008_aux_tenant_scope
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_research_schedules"
down_revision: str | None = "0008_aux_tenant_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "research_schedules"
APP_ROLE = "adr_app"
MIGRATOR_ROLE = "adr_migrator"
_TENANT_MATCH = "tenant_id = current_setting('app.current_tenant', true)"


def _if_role(role: str, statement: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                EXECUTE '{statement}';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=False), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("frequency", sa.Text(), nullable=False),
        sa.Column("minute", sa.SmallInteger(), nullable=False),
        sa.Column("hour", sa.SmallInteger(), nullable=True),
        sa.Column("weekday", sa.SmallInteger(), nullable=True),
        sa.Column("timezone", sa.Text(), nullable=False, server_default=sa.text("'Asia/Kolkata'")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_id", sa.Text(), nullable=True),
        sa.Column("last_status", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("tenant_id <> ''", name="ck_research_schedules_tenant"),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 120", name="ck_research_schedules_name"),
        sa.CheckConstraint("char_length(query) BETWEEN 1 AND 4000", name="ck_research_schedules_query"),
        sa.CheckConstraint("frequency IN ('hourly', 'daily', 'weekly')", name="ck_research_schedules_frequency"),
        sa.CheckConstraint("minute BETWEEN 0 AND 59", name="ck_research_schedules_minute"),
        sa.CheckConstraint("hour IS NULL OR hour BETWEEN 0 AND 23", name="ck_research_schedules_hour"),
        sa.CheckConstraint("weekday IS NULL OR weekday BETWEEN 0 AND 6", name="ck_research_schedules_weekday"),
        sa.CheckConstraint("frequency = 'hourly' OR hour IS NOT NULL", name="ck_research_schedules_hour_required"),
        sa.CheckConstraint("frequency <> 'weekly' OR weekday IS NOT NULL", name="ck_research_schedules_weekday_required"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_research_schedules_tenant_name"),
    )
    op.create_index("ix_research_schedules_due", TABLE, ["enabled", "next_run_at"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON {TABLE} USING ({_TENANT_MATCH}) WITH CHECK ({_TENANT_MATCH})")
    _if_role(APP_ROLE, f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO adr_app")
    _if_role(MIGRATOR_ROLE, f"ALTER TABLE {TABLE} OWNER TO adr_migrator")


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {TABLE}")
    op.drop_index("ix_research_schedules_due", table_name=TABLE)
    op.drop_table(TABLE)
