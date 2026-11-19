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
    """One JSON aggregate per session in ``research_sessions`` (portable SQL, no server-side JSON needed)."""

    def __init__(self, url: str, *, engine: Any | None = None) -> None:
        self.url = normalize_database_url(url)
        # Fail fast (seconds, not minutes) when the database server is down or on the wrong port.
        self.connect_args = connect_args = {"connect_timeout": CONNECT_TIMEOUT_SECONDS} if self.url.startswith("postgresql") else {}
        if userinfo_needs_encoding(self.url):
            # Stop before the driver. A later psycopg error would include the tail after the first special character.
            raise _unencoded_userinfo_error(self.url) from None
        if engine is not None:
            self.engine = engine
        else:
            try:
                self.engine = _create_engine(self.url, pool_pre_ping=True, future=True, connect_args=connect_args)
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
            sa.Column("saved_at", sa.String(40), nullable=False, index=True),
            sa.Column("payload", sa.Text, nullable=False),
        )
        self._initialized = False

    def _fail(self, message: str, code: str, exc: Exception) -> PersistenceError:
        return PersistenceError(message, error_code=code, details={"exception_type": type(exc).__name__})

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
                    raise PersistenceSchemaError(f"Unsupported research schema version: {row[0]}")
        except PersistenceError:
            raise
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(f"Unable to initialize research persistence (database {safe_url(self.url)} unreachable "
                             "or rejected the connection; check ADR_DATABASE_URL)",
                             "persistence_initialization_failed", exc) from exc
        self._initialized = True

    def save_session(self, snapshot: ResearchSessionSnapshot) -> None:
        import sqlalchemy as sa

        self.initialize()
        payload = _serialize(snapshot)
        values = {"request_id": str(snapshot.request.id), "status": str(snapshot.state.status),
                  "schema_version": snapshot.schema_version, "saved_at": snapshot.saved_at.isoformat(), "payload": payload}
        key = str(snapshot.state.id)
        try:
            with self.engine.begin() as conn:
                query = sa.select(self.sessions.c.payload).where(self.sessions.c.session_id == key)
                if conn.dialect.name != "sqlite":
                    query = query.with_for_update()
                row = conn.execute(query).first()
                if row is None:
                    conn.execute(self.sessions.insert().values(session_id=key, **values))
                else:
                    _ensure_history_is_immutable(_deserialize(str(row[0])), snapshot)
                    conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))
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
        return _deserialize(str(row[0]))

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
        return [_deserialize(str(r[0])) for r in rows]

    def delete_session(self, session_id: UUID) -> bool:
        import sqlalchemy as sa

        self.initialize()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(self.sessions.delete().where(self.sessions.c.session_id == str(session_id)))
                return bool(result.rowcount)
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail("Unable to delete research session", "persistence_delete_failed", exc) from exc
