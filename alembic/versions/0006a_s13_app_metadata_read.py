"""S-13 / F-01: let the restricted runtime role read the schema-version tables.

NEEDS OWNER APPROVAL before it is applied to any real database.

``ensure_schema_at_head`` (D6: the runtime never runs DDL, it only verifies the
Alembic head) reads ``alembic_version`` and ``schema_metadata``. Revision 0006
gave ``adr_app`` DML on tenant tables only, so an application connected as the
restricted role (F-01) fails at start-up with "permission denied for table
alembic_version". This revision grants ``SELECT`` only - no INSERT/UPDATE/DELETE,
no ownership, no DDL - on exactly those two tables.

Additive and reversible: ``downgrade`` revokes the same two ``SELECT`` grants.
No table, row or other privilege is created, changed or dropped.

Ordering note: this revision sits directly after 0006 so it does not depend on
the pending U-5 ``0007_u5_drop_enterprise_tables`` proposal. If that proposal is
approved later, set its ``down_revision`` to ``"0006a_s13_app_metadata_read"``
(and its companion's ``REQUIRED_ALEMBIC_HEAD`` stays ``0007_u5_drop_enterprise_tables``).

Revision ID: 0006a_s13_app_metadata_read
Revises: 0006_p0_2_tenant_context_rls
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006a_s13_app_metadata_read"
down_revision: str | None = "0006_p0_2_tenant_context_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "adr_app"
METADATA_TABLES = ("alembic_version", "schema_metadata")


def _for_each_existing(statement: str) -> None:
    for table in METADATA_TABLES:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}')
                   AND to_regclass('{table}') IS NOT NULL THEN
                    EXECUTE '{statement.format(table=table, role=APP_ROLE)}';
                END IF;
            END
            $$;
            """
        )


def upgrade() -> None:
    _for_each_existing("GRANT SELECT ON {table} TO {role}")


def downgrade() -> None:
    _for_each_existing("REVOKE SELECT ON {table} FROM {role}")
