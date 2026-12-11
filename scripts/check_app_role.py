"""F-01 / D1: assert the runtime database role cannot bypass row-level security.

Read-only. Run after ``alembic upgrade head`` with ``ADR_DATABASE_URL`` pointing at
the target database (any role that can read ``pg_catalog``). Checks that:

* ``adr_app`` exists and is NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE, NOCREATEDB;
* ``adr_app`` owns no table (owners can bypass non-FORCEd RLS and run DDL);
* ``adr_app`` has no privilege on the admin-only ``adr_tenants`` / ``adr_users``;
* every tenant table with a ``tenant_id`` column has RLS enabled and forced.

Exits non-zero with a short reason. Never prints the URL, a password or row data.
"""

from __future__ import annotations

import os
import sys
from typing import Any

APP_ROLE = "adr_app"
ADMIN_ONLY = ("adr_tenants", "adr_users")


def _role_problems(conn: Any) -> list[str]:
    import sqlalchemy as sa

    row = conn.execute(
        sa.text("SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}
    ).first()
    if row is None:
        return [f"{APP_ROLE} role does not exist (run alembic upgrade head)"]
    problems = [
        f"{APP_ROLE} has {label}" for flag, label in zip(row, ("SUPERUSER", "BYPASSRLS", "CREATEROLE", "CREATEDB"), strict=True) if flag
    ]
    owned = conn.execute(
        sa.text("SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() AND tableowner = :r"), {"r": APP_ROLE}
    ).scalar()
    if owned:
        problems.append(f"{APP_ROLE} owns {owned} table(s)")
    for table in ADMIN_ONLY:
        if not conn.execute(sa.text("SELECT to_regclass(:t)"), {"t": table}).scalar():
            continue
        granted = conn.execute(
            sa.text("SELECT has_table_privilege(:r, :t, 'SELECT,INSERT,UPDATE,DELETE')"), {"r": APP_ROLE, "t": table}
        ).scalar()
        if granted:
            problems.append(f"{APP_ROLE} has a privilege on admin-only {table}")
    return problems


def _rls_problems(conn: Any) -> list[str]:
    import sqlalchemy as sa

    unforced = (
        conn.execute(
            sa.text(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN information_schema.columns col ON col.table_schema = n.nspname "
                "AND col.table_name = c.relname AND col.column_name = 'tenant_id' "
                "WHERE n.nspname = current_schema() AND c.relkind = 'r' "
                "AND NOT (c.relrowsecurity AND c.relforcerowsecurity) ORDER BY 1"
            )
        )
        .scalars()
        .all()
    )
    return [f"tenant table {name} lacks ENABLE+FORCE ROW LEVEL SECURITY" for name in unforced]


def main() -> int:
    raw = os.environ.get("ADR_DATABASE_URL", "").strip()
    if not raw:
        print("FAIL: ADR_DATABASE_URL is not set", file=sys.stderr)
        return 2
    import sqlalchemy as sa

    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    try:
        engine = sa.create_engine(normalize_database_url(raw))
    except Exception:  # noqa: BLE001 - never echo the URL
        print("FAIL: ADR_DATABASE_URL is not a valid PostgreSQL URL", file=sys.stderr)
        return 2
    try:
        with engine.connect() as conn:
            problems = _role_problems(conn) + _rls_problems(conn)
    except Exception as exc:  # noqa: BLE001 - never echo driver text (may contain the URL)
        print(f"FAIL: could not inspect roles ({type(exc).__name__})", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}", file=sys.stderr)
        return 1
    print(f"OK: {APP_ROLE} is NOSUPERUSER NOBYPASSRLS, owns no table, no admin-only grants; tenant tables FORCE RLS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
