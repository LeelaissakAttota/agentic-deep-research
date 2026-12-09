"""Version-controlled, forward-only schema migrations for PostgreSQL research persistence.

D6 MIGRATION AUTHORITY = ALEMBIC ONLY. The application runtime NEVER runs DDL.
Schema changes are applied exclusively by ``alembic upgrade head`` connected as
the separate ``adr_migrator`` owner role; the runtime app connects as
``adr_app`` (no DDL privileges). The legacy :func:`migrate` shim is DEPRECATED:
it performs no DDL and only verifies the schema is at the Alembic head.

The schema version is stored in ``schema_metadata``; a database at an unknown
or newer version is rejected. A database stopped at Alembic revision ``0004``
(or any revision other than the required head) is rejected by
:func:`ensure_schema_at_head`. This module never drops data, never resets, and
never backfills NULL tenant_id rows.
"""

from __future__ import annotations

import sqlalchemy as sa

from deep_research.persistence.contracts import CURRENT_SCHEMA_VERSION, PersistenceSchemaError

COMPONENT = "research_sessions"

SCHEMA_METADATA_DDL = """
CREATE TABLE IF NOT EXISTS schema_metadata (
    component VARCHAR(64) PRIMARY KEY,
    version INTEGER NOT NULL
)
"""

# DDL for each schema version, in order. Statements are idempotent and non-destructive.
MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: (
        """
        CREATE TABLE IF NOT EXISTS research_sessions (
            session_id VARCHAR(36) PRIMARY KEY,
            request_id VARCHAR(36) NOT NULL,
            status VARCHAR(32) NOT NULL,
            schema_version INTEGER NOT NULL,
            saved_at VARCHAR(40) NOT NULL,
            payload TEXT NOT NULL,
            tenant_id VARCHAR(36)
        )
        """,
        "CREATE INDEX IF NOT EXISTS ix_research_sessions_saved_at "
        "ON research_sessions (saved_at DESC, session_id ASC)",
    ),
}

# F-04/F-07: tenant ownership lives on the session row. The column is nullable so
# legacy single-tenant rows keep working. This idempotent forward statement also
# upgrades databases that reached version 1 before the column existed, without a
# version bump (which would invalidate already-persisted snapshot payloads).
TENANT_COLUMN_DDL = "ALTER TABLE research_sessions ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(36)"


def _read_version(conn: sa.Connection) -> int:
    row = conn.execute(
        sa.text("SELECT version FROM schema_metadata WHERE component = :component"),
        {"component": COMPONENT},
    ).first()
    return 0 if row is None else int(row[0])


# Required Alembic head revision. A database stopped at 0004 (or any other
# revision) is rejected; only this single head is accepted (D6). Keep in sync
# with ``alembic/versions``; ``alembic heads`` must report exactly this one.
REQUIRED_ALEMBIC_HEAD = "0007_hnsw_rag_embedding"
ALEMBIC_VERSION_TABLE = "alembic_version"
# The revision a database stopped at must be rejected.
REJECTED_STOP_REVISION = "0004_tenant_jobs"


def _table_exists(conn: sa.Connection, name: str) -> bool:
    return bool(conn.execute(sa.text("SELECT to_regclass(:n)"), {"n": name}).scalar())


def schema_version(engine: sa.Engine) -> int:
    """Return the currently applied schema version (0 when uninitialized).

    Read-only: never creates tables or runs DDL (D6).
    """
    with engine.connect() as conn:
        if not _table_exists(conn, "schema_metadata"):
            return 0
        return _read_version(conn)


def ensure_schema_at_head(engine: sa.Engine) -> str:
    """Verify, read-only, that the database is at the required Alembic head.

    NO DDL is run. Raises :class:`PersistenceSchemaError` if Alembic was never
    applied, if the applied revision set is not exactly ``{REQUIRED_ALEMBIC_HEAD}``
    (including a database stopped at ``0004_tenant_jobs``), or if
    ``schema_metadata`` reports a newer/unknown version. Nothing is dropped,
    rewritten, reset or backfilled.
    """
    with engine.connect() as conn:
        if not _table_exists(conn, ALEMBIC_VERSION_TABLE):
            raise PersistenceSchemaError(
                "database is not migrated to Alembic head; run 'alembic upgrade head' "
                f"as {ADR_MIGRATOR_ROLE} (D6); no runtime DDL is performed"
            )
        rows = conn.execute(sa.text(f"SELECT version_num FROM {ALEMBIC_VERSION_TABLE}")).fetchall()
        applied = {str(r[0]) for r in rows}
        if applied != {REQUIRED_ALEMBIC_HEAD}:
            stopped = REJECTED_STOP_REVISION in applied
            raise PersistenceSchemaError(
                "Unsupported research schema version; database is not at the required Alembic head "
                f"{REQUIRED_ALEMBIC_HEAD!r}; applied={sorted(applied)!r}"
                + ("; a database stopped at 0004_tenant_jobs is rejected (D6)" if stopped else "")
                + "; run 'alembic upgrade head' as the migrator role; no runtime DDL is performed"
            )
        if _table_exists(conn, "schema_metadata"):
            version = _read_version(conn)
            if version > CURRENT_SCHEMA_VERSION or (version > 0 and version not in MIGRATIONS):
                raise PersistenceSchemaError(
                    f"Unsupported research schema version: {version} "
                    f"(application supports {CURRENT_SCHEMA_VERSION})"
                )
    return REQUIRED_ALEMBIC_HEAD


def inspect_database_role(engine: sa.Engine) -> tuple[str, bool, bool, bool]:
    """Return the connected role name and its RLS-bypass/ownership attributes."""
    with engine.connect() as conn:
        row = conn.execute(
            sa.text(
                "SELECT current_user, r.rolsuper, r.rolbypassrls, "
                "(d.datdba = r.oid OR EXISTS (SELECT 1 FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
                "AND c.relowner = r.oid)) "
                "FROM pg_roles r JOIN pg_database d ON d.datname = current_database() "
                "WHERE r.rolname = current_user"
            )
        ).first()
    if row is None:
        raise PersistenceSchemaError("cannot verify the database role (F-01); refusing to start")
    return str(row[0]), bool(row[1]), bool(row[2]), bool(row[3])


def ensure_restricted_role(engine: sa.Engine) -> str:
    """F-01 / D1: fail closed when the runtime connection can bypass row-level security.

    Read-only: inspects ``pg_roles`` and ownership for ``current_user``. A
    superuser or role with ``BYPASSRLS`` ignores tenant policies, while database
    or application-table owners are not valid restricted runtime roles. The app
    refuses these roles when the guard is enabled
    (``ADR_DB_REQUIRE_RESTRICTED_ROLE=true``). Returns the role name on success.
    The error text names the role attribute only, never the URL or password.
    """
    name, is_super, bypass, _owns_database_objects = inspect_database_role(engine)
    if is_super or bypass or _owns_database_objects:
        attribute = "SUPERUSER" if is_super else "BYPASSRLS" if bypass else "DATABASE_OR_TABLE_OWNER"
        detail = (
            "which bypasses row-level security (F-01)"
            if is_super or bypass
            else "which owns the database or application tables (F-01)"
        )
        raise PersistenceSchemaError(
            f"database role has {attribute}, {detail}; connect as the "
            "restricted application role (e.g. adr_app: NOSUPERUSER NOBYPASSRLS) or unset "
            "ADR_DB_REQUIRE_RESTRICTED_ROLE for local development"
        )
    return name


# Backwards-compatible name for the migrator role referenced in error text.
ADR_MIGRATOR_ROLE = "adr_migrator"


def migrate(engine: sa.Engine) -> int:
    """DEPRECATED no-op shim (D6). Performs NO DDL.

    Migration authority is Alembic-only. This used to run forward DDL at
    runtime; it now only verifies the database is at the Alembic head via
    :func:`ensure_schema_at_head` and returns the legacy schema version. Run
    ``alembic upgrade head`` as the ``adr_migrator`` role instead.
    """
    import warnings

    warnings.warn(
        "deep_research.persistence.migrations.migrate is deprecated and performs no DDL; "
        "run 'alembic upgrade head' as adr_migrator (D6)",
        DeprecationWarning,
        stacklevel=2,
    )
    ensure_schema_at_head(engine)
    return schema_version(engine)

# Tenant-owned tables that may contain NULL-tenant (unassigned) rows. Such rows
# are QUARANTINED (D3): invisible to tenants under strict RLS, never auto-
# backfilled, never assigned to any tenant. Only counts are reported, never data.
NULL_TENANT_QUARANTINE_TABLES = (
    "research_sessions",
    "adr_rag_doc_chunks",
    "adr_audit_logs",
    "adr_organizations",
    "adr_invitations",
    "adr_jobs",
    "adr_memberships",
)


def null_tenant_quarantine_report(engine: sa.Engine) -> dict[str, int]:
    """Return per-table counts of NULL-tenant quarantined rows (D3).

    Read-only; performs NO DDL and NO backfill; never prints or returns row
    data, only counts. Call as an admin/operator (not the restricted app role).
    """
    counts: dict[str, int] = {}
    with engine.connect() as conn:
        for table in NULL_TENANT_QUARANTINE_TABLES:
            if not _table_exists(conn, table):
                counts[table] = 0
                continue
            n = conn.execute(sa.text(f"SELECT count(*) FROM {table} WHERE tenant_id IS NULL")).scalar()
            counts[table] = int(n or 0)
    return counts
