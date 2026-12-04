"""Step 3: PostgreSQL tables for HITL approval state.

NEEDS OWNER APPROVAL before it is applied to any real database.

* ``adr_hitl_audit``: append-only control-plane audit (step decisions, run
  creation, settings and key-name changes; never key values).
* ``adr_control_settings``: one boolean per control toggle.

Both are single-operator control-plane tables (the control API is not
tenant-scoped), so they carry no ``tenant_id`` and no RLS. ``adr_app`` gets
SELECT+INSERT on the audit table (no UPDATE/DELETE: append-only) and
SELECT/INSERT/UPDATE on settings. ``adr_migrator`` owns both.

Additive. ``downgrade`` drops only these two new tables (they hold no
research data); take a pg_dump first if the audit trail matters.

Revision ID: 0006b_hitl_state
Revises: 0006a_s13_app_metadata_read
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006b_hitl_state"
down_revision: str | None = "0006a_s13_app_metadata_read"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "adr_app"
MIGRATOR_ROLE = "adr_migrator"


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
        "adr_hitl_audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("event", sa.String(64), nullable=False),
        sa.Column("payload", sa.dialects.postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_adr_hitl_audit_run_id", "adr_hitl_audit", ["run_id", "id"])
    op.create_table(
        "adr_control_settings",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("value", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    _if_role(APP_ROLE, "GRANT SELECT, INSERT ON adr_hitl_audit TO adr_app")
    _if_role(APP_ROLE, "GRANT USAGE, SELECT ON SEQUENCE adr_hitl_audit_id_seq TO adr_app")
    _if_role(APP_ROLE, "GRANT SELECT, INSERT, UPDATE ON adr_control_settings TO adr_app")
    _if_role(MIGRATOR_ROLE, "ALTER TABLE adr_hitl_audit OWNER TO adr_migrator")
    _if_role(MIGRATOR_ROLE, "ALTER TABLE adr_control_settings OWNER TO adr_migrator")


def downgrade() -> None:
    op.drop_index("ix_adr_hitl_audit_run_id", table_name="adr_hitl_audit")
    op.drop_table("adr_control_settings")
    op.drop_table("adr_hitl_audit")
