"""Version-controlled, forward-only schema migrations for PostgreSQL research persistence.

The schema version is stored in ``schema_metadata`` alongside the research session table. A
database at an unknown or newer version is rejected; this module never drops data and never
performs a destructive reset. Each target version's DDL is checked into source control here.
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
            payload TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS ix_research_sessions_saved_at "
        "ON research_sessions (saved_at DESC, session_id ASC)",
    ),
}


def _read_version(conn: sa.Connection) -> int:
    row = conn.execute(
        sa.text("SELECT version FROM schema_metadata WHERE component = :component"),
        {"component": COMPONENT},
    ).first()
    return 0 if row is None else int(row[0])


def schema_version(engine: sa.Engine) -> int:
    """Return the currently applied schema version (0 when uninitialized)."""
    with engine.connect() as conn:
        conn.execute(sa.text(SCHEMA_METADATA_DDL))
        conn.commit()
        return _read_version(conn)


def migrate(engine: sa.Engine) -> int:
    """Apply all pending forward migrations and return the resulting schema version.

    Never downgrades, resets, or deletes data. A database whose version is newer than this
    build is rejected so an older application cannot silently corrupt a newer schema.
    """
    with engine.begin() as conn:
        conn.execute(sa.text(SCHEMA_METADATA_DDL))
        version = _read_version(conn)
        if version == CURRENT_SCHEMA_VERSION:
            return version
        if version > CURRENT_SCHEMA_VERSION or (version > 0 and version not in MIGRATIONS):
            raise PersistenceSchemaError(
                f"Unsupported research schema version: {version} "
                f"(application supports {CURRENT_SCHEMA_VERSION})"
            )
        for target in range(version + 1, CURRENT_SCHEMA_VERSION + 1):
            for statement in MIGRATIONS[target]:
                conn.execute(sa.text(statement))
            conn.execute(
                sa.text(
                    "INSERT INTO schema_metadata(component, version) VALUES (:component, :version) "
                    "ON CONFLICT(component) DO UPDATE SET version = excluded.version"
                ),
                {"component": COMPONENT, "version": target},
            )
            version = target
        return version
