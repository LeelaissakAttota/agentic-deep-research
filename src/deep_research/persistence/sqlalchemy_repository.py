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
from deep_research.persistence.engine import session_engine_kwargs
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


# Characters that must be percent-encoded inside userinfo. A raw one of these is not a host separator.
_UNENCODED_USERINFO = frozenset("@/?#")


def _split_userinfo(url: str) -> tuple[str, str, str] | None:
    """``(scheme, userinfo, remainder)``. Userinfo is everything before the last ``@``.

    ``urlsplit`` stops the authority at the first ``/``, ``?`` or ``#``, so a password
    containing one of those would be read as the host. The last ``@`` is the real separator.
    """
    if "://" not in url:
        return None
    scheme, _, rest = url.partition("://")
    if not scheme:
        return None
    userinfo, separator, remainder = rest.rpartition("@")
    if not separator:
        return scheme, "", rest
    return scheme, userinfo, remainder


def userinfo_needs_encoding(url: str) -> bool:
    """True when userinfo contains a raw ``@``, ``/``, ``?`` or ``#`` (not percent-encoded)."""
    parts = _split_userinfo(url)
    if parts is None:
        return False
    return any(char in parts[1] for char in _UNENCODED_USERINFO)


def _host_label(scheme: str, remainder: str) -> str:
    """Scheme and host from the part after userinfo. No user, no password, no port."""
    remainder = remainder.split("?", 1)[0].split("#", 1)[0]
    if not remainder:
        return scheme
    if remainder.startswith("["):
        end = remainder.find("]")
        if end == -1:
            return scheme
        host = remainder[1:end]
        tail = remainder[end + 1:]
        database = tail.split("/", 1)[1] if "/" in tail else ""
        if not host:
            return scheme
        return f"{scheme}://{host}{'/' + database if database else ''}"
    if remainder.startswith("/"):
        return f"{scheme}://{remainder}"
    hostport, slash, database = remainder.partition("/")
    host = hostport.split(":", 1)[0]
    if not host:
        return scheme
    return f"{scheme}://{host}{'/' + database if database else ''}"


def safe_url(url: str) -> str:
    """Scheme and host for messages. Never the user or the password.

    The host is taken with ``rpartition('@')``, not ``urlsplit`` or SQLAlchemy ``make_url``.
    A URL that cannot be parsed is scheme-only.
    """
    parts = _split_userinfo(url)
    if parts is None:
        return "<invalid database url>"
    scheme, _userinfo, remainder = parts
    if not scheme:
        return "<invalid database url>"
    return _host_label(scheme, remainder)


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
    # The settings tests install a SQLAlchemy stand-in whose Text/String values are not constructors.
    saved_at = sa.String(40) if callable(sa.String) else sa.String
    payload = sa.Text() if callable(sa.Text) else sa.Text
    return saved_at, payload


def _unencoded_userinfo_error(url: str) -> PersistenceError:
    """Refuse a password that is not percent-encoded. The message names the rule, not the secret."""
    return PersistenceError(
        "Unable to initialize research persistence. The database URL userinfo contains an unencoded "
        "'@', '/', '?' or '#'. Percent-encode the password (%40 for @, %2F for /, %3F for ?, %23 for #) "
        f"and check ADR_DATABASE_URL. Database label: {safe_url(url)}.",
        error_code="persistence_initialization_failed",
        details={"exception_type": "ValueError"},
    )


def _missing_driver(url: str) -> PersistenceError:
    """psycopg or SQLAlchemy is not installed. The message does not repeat the importer's text."""
    return PersistenceError(
        "Unable to initialize research persistence (the postgres extra is not installed; psycopg is missing). "
        f"Database label: {safe_url(url)}.",
        error_code="persistence_initialization_failed",
        details={"exception_type": "ImportError"},
    )


def _create_engine(url: str, **kwargs: Any) -> Any:
    """Indirection so tests can fail engine creation without installing SQLAlchemy."""
    import sqlalchemy as sa

    return sa.create_engine(url, **kwargs)


def open_database_engine(url: str, **kwargs: Any) -> Any:
    """Open an engine. Errors are a credential-free ``PersistenceError`` and have no ``__cause__``."""
    normalized = normalize_database_url(url)
    if userinfo_needs_encoding(normalized):
        raise _unencoded_userinfo_error(normalized) from None
    try:
        return _create_engine(normalized, **kwargs)
    except ImportError:
        raise _missing_driver(normalized) from None
    except ValueError as exc:
        raise _rejected_url(normalized, exc) from None
    except Exception as exc:
        if type(exc).__name__ == "NoSuchModuleError":
            raise _missing_driver(normalized) from None
        raise _rejected_url(normalized, exc) from None


class SQLAlchemyResearchRepository:
    """One JSON aggregate per session in ``research_sessions``. Postgres stores ``payload`` as a JSON object."""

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
        self.url = normalize_database_url(url)
        self.pool_size = pool_size
        self.max_overflow = max_overflow
        self.pool_timeout = pool_timeout
        self.schema = schema
        self.application_name = application_name
        # Fail fast (seconds, not minutes) when the database server is down or on the wrong port.
        self.connect_args = {"connect_timeout": CONNECT_TIMEOUT_SECONDS} if self.url.startswith("postgresql") else {}
        if userinfo_needs_encoding(self.url):
            # Stop before the driver. A later psycopg error would include the tail after the first special character.
            raise _unencoded_userinfo_error(self.url) from None
        if engine is not None:
            self.engine = engine
        else:
            try:
                self.engine = _create_engine(
                    self.url,
                    **session_engine_kwargs(
                        self.url,
                        self.connect_args,
                        pool_size=pool_size,
                        max_overflow=max_overflow,
                        pool_timeout=pool_timeout,
                        schema=schema,
                        application_name=application_name,
                    ),
                )
            except ImportError:
                raise _missing_driver(self.url) from None
            except ValueError as exc:
                raise _rejected_url(self.url, exc) from None
            except Exception as exc:
                # ArgumentError is a SQLAlchemy URL-parse error. NoSuchModuleError means the driver is absent.
                # Anything else is still redacted: the parser text can contain "<tail>@host".
                if type(exc).__name__ == "NoSuchModuleError":
                    raise _missing_driver(self.url) from None
                raise _rejected_url(self.url, exc) from None
        import sqlalchemy as sa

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
        # A JSON string bound to JSONB is stored as a JSON string scalar. Bind the object.
        stored: Any = payload
        if self.url.startswith("postgresql"):
            import json

            stored = json.loads(payload)
        return {
            "request_id": str(snapshot.request.id),
            "status": str(snapshot.state.status),
            "schema_version": snapshot.schema_version,
            "saved_at": snapshot.saved_at.isoformat(),
            "payload": stored,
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
