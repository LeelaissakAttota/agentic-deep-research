"""PostgreSQL-only SQLAlchemy adapter for :class:`ResearchSessionRepository`.

PostgreSQL is the sole supported persistent backend. There is no other database or in-memory fallback:
an invalid URL, a missing server, or an exhausted pool raises a normalized :class:`PersistenceError`.
Credentials are never included in error messages.

Uses the synchronous SQLAlchemy/psycopg stack consistent with the rest of the application. The
repository protocol is synchronous, so asyncpg is normalized to psycopg rather than rewriting the
whole call chain; PostgreSQL remains the only database in every case.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import sqlalchemy as sa

from deep_research.persistence.contracts import (
    PersistenceError,
    PersistenceNotFoundError,
    ResearchSessionSnapshot,
)
from deep_research.persistence.migrations import migrate
from deep_research.persistence.rules import (
    deserialize_snapshot,
    ensure_history_is_immutable,
    serialize_snapshot,
)

DEFAULT_POOL_SIZE = 5
DEFAULT_MAX_OVERFLOW = 10
DEFAULT_POOL_TIMEOUT_SECONDS = 30.0
DEFAULT_POOL_RECYCLE_SECONDS = 1800
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10

_ACCEPTED_PREFIXES = (
    "postgresql+psycopg://",
    "postgresql+asyncpg://",
    "postgresql://",
    "postgres://",
)


class DatabaseConfigurationError(PersistenceError):
    """Raised when the mandatory PostgreSQL configuration is missing or invalid."""


def normalize_database_url(url: str) -> str:
    """Validate and normalize a PostgreSQL URL to ``postgresql+psycopg://``.

    Any other scheme (MySQL, file URLs, bare paths, and similar) is rejected so the application
    can never silently switch backends.
    """
    candidate = str(url).strip()
    for prefix in _ACCEPTED_PREFIXES:
        if candidate.startswith(prefix):
            return "postgresql+psycopg://" + candidate[len(prefix):]
    raise DatabaseConfigurationError(
        "ADR_DATABASE_URL must be a PostgreSQL URL "
        "(postgresql:// or postgresql+psycopg://); other database backends are not supported",
        error_code="invalid_database_url",
        details={"url": safe_url(candidate)},
    )


def safe_url(url: str) -> str:
    """Return a URL with credentials removed, safe for logs and exceptions."""
    try:
        parsed = sa.engine.make_url(url)
    except Exception:
        return "<invalid database url>"
    return f"{parsed.drivername}://{parsed.host or ''}{'/' + parsed.database if parsed.database else ''}"


class SQLAlchemyResearchRepository:
    """One JSON aggregate per session in PostgreSQL table ``research_sessions``.

    Connection pooling, timeouts and connection-failure handling are configured at construction;
    ``initialize`` applies checked-in forward migrations inside a single transaction.
    """

    def __init__(
        self,
        url: str,
        *,
        engine: Any | None = None,
        pool_size: int = DEFAULT_POOL_SIZE,
        max_overflow: int = DEFAULT_MAX_OVERFLOW,
        pool_timeout: float = DEFAULT_POOL_TIMEOUT_SECONDS,
        pool_recycle: int = DEFAULT_POOL_RECYCLE_SECONDS,
        connect_timeout: int = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    ) -> None:
        self.url = normalize_database_url(url)
        self.display_url = safe_url(self.url)
        if pool_size < 1:
            raise DatabaseConfigurationError("db_pool_size must be at least 1", error_code="invalid_pool_config")
        if max_overflow < 0:
            raise DatabaseConfigurationError("db_max_overflow cannot be negative", error_code="invalid_pool_config")
        if pool_timeout <= 0:
            raise DatabaseConfigurationError("db_pool_timeout_seconds must be positive", error_code="invalid_pool_config")
        if pool_recycle < 0:
            raise DatabaseConfigurationError("db_pool_recycle_seconds cannot be negative", error_code="invalid_pool_config")
        if connect_timeout < 1:
            raise DatabaseConfigurationError("db_connect_timeout_seconds must be at least 1", error_code="invalid_pool_config")

        self.pool_size = pool_size
        self.max_overflow = max_overflow
        self.pool_timeout = pool_timeout
        self.pool_recycle = pool_recycle
        self.connect_timeout = connect_timeout
        self.connect_args = {"connect_timeout": connect_timeout}
        self.engine = engine if engine is not None else sa.create_engine(
            self.url,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_recycle=pool_recycle,
            pool_pre_ping=True,
            future=True,
            connect_args={"connect_timeout": connect_timeout},
        )
        self.metadata = sa.MetaData()
        self.sessions = sa.Table(
            "research_sessions",
            self.metadata,
            sa.Column("session_id", sa.String(36), primary_key=True),
            sa.Column("request_id", sa.String(36), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("schema_version", sa.Integer, nullable=False),
            sa.Column("saved_at", sa.String(40), nullable=False, index=True),
            sa.Column("payload", sa.Text, nullable=False),
        )
        self._initialized = False

    def _fail(self, message: str, code: str, exc: Exception) -> PersistenceError:
        return PersistenceError(message, error_code=code, details={"exception_type": type(exc).__name__})

    def initialize(self) -> None:
        if self._initialized:
            return
        try:
            migrate(self.engine)
        except PersistenceError:
            raise
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to initialize PostgreSQL research persistence (database {self.display_url} "
                "unreachable or rejected the connection; check ADR_DATABASE_URL)",
                "persistence_initialization_failed",
                exc,
            ) from exc
        self._initialized = True

    def ping(self) -> None:
        """Health check: raise a normalized error unless PostgreSQL answers ``SELECT 1``."""
        try:
            with self.engine.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"PostgreSQL database {self.display_url} is unreachable",
                "database_unreachable",
                exc,
            ) from exc

    def save_session(self, snapshot: ResearchSessionSnapshot) -> None:
        self.initialize()
        payload = serialize_snapshot(snapshot)
        values = {
            "request_id": str(snapshot.request.id),
            "status": str(snapshot.state.status),
            "schema_version": snapshot.schema_version,
            "saved_at": snapshot.saved_at.isoformat(),
            "payload": payload,
        }
        key = str(snapshot.state.id)
        try:
            with self.engine.begin() as conn:
                query = sa.select(self.sessions.c.payload).where(self.sessions.c.session_id == key).with_for_update()
                row = conn.execute(query).first()
                if row is None:
                    try:
                        # A savepoint keeps the outer transaction usable if a concurrent writer
                        # wins the primary-key race and the INSERT raises IntegrityError.
                        with conn.begin_nested():
                            conn.execute(self.sessions.insert().values(session_id=key, **values))
                    except sa.exc.IntegrityError:
                        # Re-read under the row lock; this blocks until the concurrent insert
                        # commits, then applies the same immutable-history check.
                        existing = conn.execute(query).first()
                        if existing is None:
                            raise
                        ensure_history_is_immutable(deserialize_snapshot(str(existing[0])), snapshot)
                        conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))
                else:
                    ensure_history_is_immutable(deserialize_snapshot(str(row[0])), snapshot)
                    conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))
        except PersistenceError:
            raise
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to save research session in {self.display_url}",
                "persistence_write_failed",
                exc,
            ) from exc

    def load_session(self, session_id: UUID) -> ResearchSessionSnapshot:
        self.initialize()
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    sa.select(self.sessions.c.payload).where(self.sessions.c.session_id == str(session_id))
                ).first()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to load research session from {self.display_url}",
                "persistence_read_failed",
                exc,
            ) from exc
        if row is None:
            raise PersistenceNotFoundError(f"Research session not found: {session_id}", error_code="session_not_found")
        return deserialize_snapshot(str(row[0]))

    def session_saved_at(self, session_id: UUID) -> str | None:
        """Cheap change token for read-cache validation (P3-05); no payload deserialization."""
        self.initialize()
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    sa.select(self.sessions.c.saved_at).where(self.sessions.c.session_id == str(session_id))
                ).first()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to read research session token from {self.display_url}",
                "persistence_read_failed",
                exc,
            ) from exc
        return str(row[0]) if row is not None else None

    def list_sessions(self, limit: int = 100) -> list[ResearchSessionSnapshot]:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self.initialize()
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(
                    sa.select(self.sessions.c.payload)
                    .order_by(self.sessions.c.saved_at.desc(), self.sessions.c.session_id.asc())
                    .limit(limit)
                ).all()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to list research sessions from {self.display_url}",
                "persistence_read_failed",
                exc,
            ) from exc
        return [deserialize_snapshot(str(row[0])) for row in rows]

    def delete_session(self, session_id: UUID) -> bool:
        self.initialize()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(self.sessions.delete().where(self.sessions.c.session_id == str(session_id)))
                return bool(result.rowcount)
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to delete research session from {self.display_url}",
                "persistence_delete_failed",
                exc,
            ) from exc

    def dispose(self) -> None:
        """Release pooled connections (used by shutdown / tests)."""
        self.engine.dispose()
