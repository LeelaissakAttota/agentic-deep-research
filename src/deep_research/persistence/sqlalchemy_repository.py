"""Optional SQLAlchemy adapter (PostgreSQL via psycopg) for :class:`ResearchSessionRepository`.

Same aggregate model, validation, secret rejection and immutable-history rule as the SQLite
adapter; selected only when ``ADR_DATABASE_URL`` is set. Needs the ``postgres`` extra.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from deep_research.persistence.contracts import (
    CURRENT_SCHEMA_VERSION,
    PersistenceError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
    ResearchSessionSnapshot,
)
from deep_research.persistence.engine import create_session_engine
from deep_research.persistence.session_rules import (
    deserialize as _deserialize,
    ensure_history_is_immutable as _ensure_history_is_immutable,
    serialize as _serialize,
)


CONNECT_TIMEOUT_SECONDS = 10


def normalize_database_url(url: str) -> str:
    """``postgres://`` / ``postgresql://`` -> ``postgresql+psycopg://`` (psycopg 3, Windows wheels available)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def safe_url(url: str) -> str:
    """Scheme and host for messages. Never the user or the password.

    ``urlsplit`` keeps the last ``@`` as the end of userinfo, so a password that itself
    contains ``@`` cannot show up in the host. SQLAlchemy's ``make_url`` splits on the
    first ``@`` and would leak the rest. A URL that cannot be parsed is scheme-only.
    """
    from urllib.parse import urlsplit

    if "://" not in url:
        return "<invalid database url>"
    scheme = url.split("://", 1)[0]
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return scheme or "<invalid database url>"
    if not parts.scheme:
        return scheme or "<invalid database url>"
    path = parts.path or ""
    if host:
        database = path.lstrip("/")
        return f"{parts.scheme}://{host}{'/' + database if database else ''}"
    # No host (a sqlite file URL). Refuse anything that still carries userinfo.
    if parts.username is not None or parts.password is not None:
        return parts.scheme
    if path:
        return f"{parts.scheme}://{path}"
    return parts.scheme


def _rejected_url(url: str, exc: Exception) -> PersistenceError:
    """Constructor failure whose message is safe_url only. Never the raw URL or ``str(exc)``."""
    return PersistenceError(
        f"Unable to initialize research persistence (database {safe_url(url)} rejected the URL; check ADR_DATABASE_URL)",
        error_code="persistence_initialization_failed",
        details={"exception_type": type(exc).__name__},
    )


def _sqlstate(exc: Exception) -> str | None:
    """SQLSTATE from a DBAPI error. Never the driver message, which can contain the URL."""
    current: object = getattr(exc, "orig", exc)
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = getattr(current, "sqlstate", None)
        if code:
            return str(code)
        diag = getattr(current, "diag", None)
        diag_code = getattr(diag, "sqlstate", None)
        if diag_code:
            return str(diag_code)
        current = getattr(current, "orig", None) or getattr(current, "__cause__", None)
    return None


def _payload_text(value: object) -> str:
    """JSONB comes back as a dict; the snapshot rules still take a JSON string."""
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8")
    import json

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _column_types(sa: Any, *, postgresql: bool) -> tuple[Any, Any]:
    if postgresql:
        try:
            from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
        except ImportError:
            pass
        else:
            return TIMESTAMP(timezone=True), JSONB()
    return sa.String(40), sa.Text()


class SQLAlchemyResearchRepository:
    """One JSON aggregate per session in ``research_sessions`` (portable SQL, no server-side JSON needed)."""

    def __init__(
        self,
        url: str,
        *,
        engine: Any | None = None,
        pool_size: int = 5,
        max_overflow: int = 10,
        pool_timeout: float = 30.0,
        schema: str | None = None,
        application_name: str | None = None,
    ) -> None:
        import sqlalchemy as sa

        self.url = normalize_database_url(url)
        self.pool_size = pool_size
        self.max_overflow = max_overflow
        self.pool_timeout = pool_timeout
        self.schema = schema
        self.application_name = application_name
        # Fail fast (seconds, not minutes) when the database server is down or on the wrong port.
        self.connect_args = {"connect_timeout": CONNECT_TIMEOUT_SECONDS} if self.url.startswith("postgresql") else {}
        if engine is not None:
            self.engine = engine
        else:
            try:
                self.engine = create_session_engine(
                    self.url,
                    self.connect_args,
                    pool_size=pool_size,
                    max_overflow=max_overflow,
                    pool_timeout=pool_timeout,
                    schema=schema,
                    application_name=application_name,
                )
            except Exception as exc:
                # create_engine parses the URL itself. A password containing "@" can make that
                # parser raise ValueError whose text includes the leftover "secret@host". Drop it.
                raise _rejected_url(self.url, exc) from None
        saved_at_type, payload_type = _column_types(sa, postgresql=self.url.startswith("postgresql"))
        self.metadata = sa.MetaData()
        self.schema_table = sa.Table(
            "schema_metadata", self.metadata,
            sa.Column("component", sa.String(64), primary_key=True),
            sa.Column("version", sa.Integer, nullable=False),
        )
        self.sessions = sa.Table(
            "research_sessions", self.metadata,
            sa.Column("session_id", sa.String(36), primary_key=True),
            sa.Column("request_id", sa.String(36), nullable=False),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("schema_version", sa.Integer, nullable=False),
            sa.Column("saved_at", saved_at_type, nullable=False, index=True),
            sa.Column("payload", payload_type, nullable=False),
        )
        self._initialized = False

    def close(self) -> None:
        """Return every pooled connection. Safe to call more than once."""
        self.engine.dispose()

    def _fail(self, message: str, code: str, exc: Exception) -> PersistenceError:
        details: dict[str, Any] = {"exception_type": type(exc).__name__}
        state = _sqlstate(exc)
        if state:
            details["sqlstate"] = state
        return PersistenceError(message, error_code=code, details=details)

    def initialize(self) -> None:
        if self._initialized:
            return
        import sqlalchemy as sa

        try:
            self.metadata.create_all(self.engine)
            with self.engine.begin() as conn:
                row = conn.execute(sa.select(self.schema_table.c.version)
                                   .where(self.schema_table.c.component == "research_sessions")).first()
                if row is None:
                    conn.execute(self.schema_table.insert().values(component="research_sessions", version=CURRENT_SCHEMA_VERSION))
                elif int(row[0]) != CURRENT_SCHEMA_VERSION:
                    raise PersistenceSchemaError(
                        f"Unsupported research schema version: {row[0]}",
                        error_code="persistence_schema_mismatch",
                    )
        except PersistenceError:
            raise
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(f"Unable to initialize research persistence (database {safe_url(self.url)} unreachable "
                             "or rejected the connection; check ADR_DATABASE_URL)",
                             "persistence_initialization_failed", exc) from exc
        self._initialized = True

    def _values(self, snapshot: ResearchSessionSnapshot, payload: str) -> dict[str, Any]:
        return {
            "request_id": str(snapshot.request.id),
            "status": str(snapshot.state.status),
            "schema_version": snapshot.schema_version,
            "saved_at": snapshot.saved_at.isoformat(),
            "payload": payload,
        }

    def _save_locked(self, conn: Any, snapshot: ResearchSessionSnapshot) -> None:
        """Insert, or update after the immutable-history check. A 23505 retries once."""
        import sqlalchemy as sa

        key = str(snapshot.state.id)
        locked = sa.select(self.sessions.c.payload).where(self.sessions.c.session_id == key).with_for_update()

        def locked_row() -> Any:
            return conn.execute(locked).first()

        row = locked_row()
        payload = _serialize(snapshot)
        values = self._values(snapshot, payload)
        if row is not None:
            _ensure_history_is_immutable(_deserialize(_payload_text(row[0])), snapshot)
            conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))
            return
        try:
            with conn.begin_nested():
                conn.execute(self.sessions.insert().values(session_id=key, **values))
        except sa.exc.IntegrityError as exc:
            if _sqlstate(exc) != "23505":
                raise
            row = locked_row()
            if row is None:
                raise
            _ensure_history_is_immutable(_deserialize(_payload_text(row[0])), snapshot)
            conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))

    def save_session(self, snapshot: ResearchSessionSnapshot) -> None:
        import sqlalchemy as sa

        self.initialize()
        try:
            with self.engine.begin() as conn:
                if conn.dialect.name == "sqlite":
                    payload = _serialize(snapshot)
                    values = self._values(snapshot, payload)
                    key = str(snapshot.state.id)
                    row = conn.execute(sa.select(self.sessions.c.payload).where(self.sessions.c.session_id == key)).first()
                    if row is not None:
                        _ensure_history_is_immutable(_deserialize(_payload_text(row[0])), snapshot)
                        conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))
                    else:
                        conn.execute(self.sessions.insert().values(session_id=key, **values))
                else:
                    self._save_locked(conn, snapshot)
        except PersistenceError:
            raise
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail("Unable to save research session", "persistence_write_failed", exc) from exc

    def load_session(self, session_id: UUID) -> ResearchSessionSnapshot:
        import sqlalchemy as sa

        self.initialize()
        try:
            with self.engine.connect() as conn:
                row = conn.execute(sa.select(self.sessions.c.payload).where(self.sessions.c.session_id == str(session_id))).first()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail("Unable to load research session", "persistence_read_failed", exc) from exc
        if row is None:
            raise PersistenceNotFoundError(f"Research session not found: {session_id}", error_code="session_not_found")
        return _deserialize(_payload_text(row[0]))

    def list_sessions(self, limit: int = 100) -> list[ResearchSessionSnapshot]:
        import sqlalchemy as sa

        if limit < 1:
            raise ValueError("limit must be at least 1")
        self.initialize()
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(sa.select(self.sessions.c.payload)
                                    .order_by(self.sessions.c.saved_at.desc(), self.sessions.c.session_id.asc())
                                    .limit(limit)).all()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail("Unable to list research sessions", "persistence_read_failed", exc) from exc
        return [_deserialize(_payload_text(r[0])) for r in rows]

    def delete_session(self, session_id: UUID) -> bool:
        import sqlalchemy as sa

        self.initialize()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(self.sessions.delete().where(self.sessions.c.session_id == str(session_id)))
                return bool(result.rowcount)
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail("Unable to delete research session", "persistence_delete_failed", exc) from exc
