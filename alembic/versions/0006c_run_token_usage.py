"""Step 5: per-run, per-agent token usage ledger.

NEEDS OWNER APPROVAL before it is applied to any real database.

``adr_run_token_usage`` stores one row per (run, agent, model): call count,
token counts and the offline cost estimate (NULL when the price is unknown).
Counts and model ids only - never prompts, replies or credentials.

Tenant-owned: ``tenant_id`` is NOT NULL and the table gets the same strict RLS
as the other tenant tables (ENABLE + FORCE, row visible/writable only when
``tenant_id = current_setting('app.current_tenant', true)``). ``adr_app`` may
SELECT and INSERT (append-only ledger: no UPDATE/DELETE); ``adr_migrator`` owns it.

Additive. ``downgrade`` drops only this table (accounting data); take a
pg_dump first if the history matters.

Revision ID: 0006c_run_token_usage
Revises: 0006b_hitl_state
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006c_run_token_usage"
down_revision: str | None = "0006b_hitl_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "adr_run_token_usage"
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
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("agent", sa.String(64), nullable=False),
        sa.Column("model_id", sa.String(200), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.BigInteger(), nullable=False),
        sa.Column("completion_tokens", sa.BigInteger(), nullable=False),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(14, 6), nullable=True),
        sa.Column("price_source", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("calls >= 0 AND prompt_tokens >= 0 AND completion_tokens >= 0 AND total_tokens >= 0",
                           name="ck_adr_run_token_usage_non_negative"),
    )
    op.create_index("ix_adr_run_token_usage_tenant_run", TABLE, ["tenant_id", "run_id"])
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        f"USING ({_TENANT_MATCH}) WITH CHECK ({_TENANT_MATCH})"
    )
    _if_role(APP_ROLE, f"GRANT SELECT, INSERT ON {TABLE} TO adr_app")
    _if_role(APP_ROLE, f"GRANT USAGE, SELECT ON SEQUENCE {TABLE}_id_seq TO adr_app")
    _if_role(MIGRATOR_ROLE, f"ALTER TABLE {TABLE} OWNER TO adr_migrator")


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {TABLE}")
    op.drop_index("ix_adr_run_token_usage_tenant_run", table_name=TABLE)
    op.drop_table(TABLE)
