"""PostgreSQL-only SQLAlchemy adapter for :class:`ResearchSessionRepository`.

PostgreSQL is the sole supported persistent backend. There is no other database or in-memory fallback:
an invalid URL, a missing server, or an exhausted pool raises a normalized :class:`PersistenceError`.
Credentials are never included in error messages.

Uses the synchronous SQLAlchemy/psycopg stack consistent with the rest of the application. The
repository protocol is synchronous, so asyncpg is normalized to psycopg rather than rewriting the
whole call chain; PostgreSQL remains the only database in every case.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import sqlalchemy as sa

from deep_research.persistence.contracts import (
    PersistenceError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
    ResearchSessionSnapshot,
)
from deep_research.persistence.migrations import inspect_database_role, ensure_schema_at_head
from deep_research.persistence.rules import (
    deserialize_snapshot,
    ensure_history_is_immutable,
    serialize_snapshot,
)
from deep_research.persistence.schema import research_sessions
from deep_research.tenancy.context import require_tenant_id
from deep_research.tenancy.db import tenant_transaction

DEFAULT_POOL_SIZE = 5
DEFAULT_MAX_OVERFLOW = 10
DEFAULT_POOL_TIMEOUT_SECONDS = 30.0
DEFAULT_POOL_RECYCLE_SECONDS = 1800
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10
logger = logging.getLogger(__name__)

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


# A raw one of these in userinfo is ambiguous and must be rejected, not guessed at.
_UNENCODED_USERINFO = frozenset("@/?#")


def _earliest(text: str, chars: str, start: int = 0) -> int:
    """Index of the first of ``chars`` at/after ``start``, or ``len(text)``."""
    found = [text.find(char, start) for char in chars]
    return min((position for position in found if position >= 0), default=len(text))


def _looks_like_userinfo(prefix: str) -> bool:
    """Whether a delimiter-prefixed segment is ``user:password`` rather than ``host:port``."""
    if prefix.startswith("["):  # bracketed IPv6 authority, not a password with colons
        return False
    user, separator, tail = prefix.partition(":")
    return bool(separator) and bool(user) and bool(tail) and not tail.isdigit() and "/" not in prefix


def _split_userinfo(url: str) -> tuple[str, str, str] | None:
    """Return ``(scheme, userinfo, remainder)`` using the authority only.

    The query/fragment marker ends the search for the separator ``@``, so an
    ``@`` in ``?application_name=foo@bar`` is data. Within the remaining prefix
    the authority ends at the first ``/`` *after* that separator: a raw ``/``
    before it is part of the password and is kept in userinfo so it is still
    rejected. The separator is the last ``@`` of the authority, preserving a
    password that itself contains ``@``.
    """
    if "://" not in url:
        return None
    scheme, _, rest = url.partition("://")
    if not scheme:
        return None

    query_at = _earliest(rest, "?#")
    prefix = rest[:query_at]
    at = prefix.rfind("@")

    if at < 0:
        # A raw '?' or '#' in a password is followed by the real '@host'; the
        # prefix looks like user:password rather than host:port in that case.
        if query_at < len(rest) and _looks_like_userinfo(prefix):
            after_mark = rest[query_at + 1:]
            at_after = after_mark.find("@")
            if at_after >= 0 and "/" not in after_mark[:at_after]:
                # Keep the delimiter in userinfo so the encoding check rejects it,
                # and return no host to display (never echo the password tail).
                return scheme, rest[:query_at + 1 + at_after], ""
        return scheme, "", rest

    cut = min(query_at, _earliest(rest, "/", at + 1))
    authority = rest[:cut]
    return scheme, authority[:at], authority[at + 1:] + rest[cut:]


def userinfo_needs_encoding(url: str) -> bool:
    """True when userinfo contains a raw ``@``, ``/``, ``?`` or ``#``."""
    parts = _split_userinfo(url)
    if parts is None:
        return False
    return any(char in parts[1] for char in _UNENCODED_USERINFO)


def _host_label(scheme: str, remainder: str) -> str:
    """Scheme and host from the part after userinfo: no user, password, port or query."""
    remainder = remainder.split("?", 1)[0].split("#", 1)[0]
    if not remainder:
        return scheme
    if remainder.startswith("["):
        end = remainder.find("]")
        if end < 0:
            return scheme
        host, tail = remainder[1:end], remainder[end + 1:]
        database = tail.split("/", 1)[1] if "/" in tail else ""
        if not host:
            return scheme
        return f"{scheme}://[{host}]{'/' + database if database else ''}"
    hostport, _, database = remainder.partition("/")
    host = hostport.rsplit(":", 1)[0] if ":" in hostport else hostport
    if not host:
        return scheme
    return f"{scheme}://{host}{'/' + database if database else ''}"


def safe_url(url: str) -> str:
    """Return a credential-free URL for logs and exceptions.

    The host comes from :func:`_split_userinfo`, which splits on the last ``@`` of
    the authority. SQLAlchemy's ``make_url`` splits on the first ``@`` and would
    leak the tail of a password containing one.
    """
    parts = _split_userinfo(str(url))
    if parts is None or not parts[0]:
        return "<invalid database url>"
    return _host_label(parts[0], parts[2])


def _sqlstate(exc: Exception) -> str | None:
    """SQLSTATE from a DBAPI error chain. Never the driver message (it can carry a URL)."""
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


def _unencoded_userinfo_error(url: str) -> PersistenceError:
    """Refuse an unencoded userinfo character; the message never repeats the secret."""
    return PersistenceError(
        "Unable to initialize research persistence. The database URL userinfo contains an unencoded "
        "'@', '/', '?' or '#'. Percent-encode the password (%40 for @, %2F for /, %3F for ?, %23 for #) "
        f"and check ADR_DATABASE_URL. Database label: {safe_url(url)}.",
        error_code="persistence_initialization_failed",
        details={"exception_type": "ValueError"},
    )


def _missing_driver(url: str) -> PersistenceError:
    """SQLAlchemy/psycopg is absent; report by type only, never the importer text."""
    return PersistenceError(
        "Unable to initialize research persistence (the postgres extra is not installed; psycopg is missing). "
        f"Database label: {safe_url(url)}.",
        error_code="persistence_initialization_failed",
        details={"exception_type": "ImportError"},
    )


def _rejected_url(url: str, exc: Exception) -> PersistenceError:
    """Engine creation failed; use safe_url only, never the raw URL or driver text."""
    return PersistenceError(
        f"Unable to initialize research persistence (database {safe_url(url)} rejected the URL; "
        "check ADR_DATABASE_URL)",
        error_code="persistence_initialization_failed",
        details={"exception_type": type(exc).__name__},
    )


def _create_engine(url: str, **kwargs: Any) -> Any:
    """Indirection so tests can force engine failures without a live driver."""
    return sa.create_engine(url, **kwargs)


def _restricted_role_required() -> bool:
    """``ADR_DB_REQUIRE_RESTRICTED_ROLE`` (F-01); read lazily so tests/env changes apply."""
    from deep_research.scale.config import ScaleSettings

    return bool(ScaleSettings().db_require_restricted_role)


def _privileged_role_override() -> bool:
    from deep_research.scale.config import ScaleSettings

    return bool(ScaleSettings().allow_privileged_db_role)


def _tenant_scoped_tokens_configured() -> bool:
    from deep_research.security.api_tokens import TokenRegistry

    return bool(TokenRegistry.from_env().tenants)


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
        if userinfo_needs_encoding(self.url):
            # Stop before the driver: a psycopg error could echo the tail after the first special char.
            raise _unencoded_userinfo_error(self.url) from None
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
        # One canonical SQLAlchemy definition is shared with Alembic's baseline revision.
        self.sessions = research_sessions
        self.metadata = self.sessions.metadata
        self._initialized = False
        self.engine = engine if engine is not None else self._build_engine()

    def _build_engine(self) -> Any:
        """Create the pool with redacted failure messages for every driver/parse error."""
        try:
            return _create_engine(
                self.url,
                pool_size=self.pool_size,
                max_overflow=self.max_overflow,
                pool_timeout=self.pool_timeout,
                pool_recycle=self.pool_recycle,
                pool_pre_ping=True,
                future=True,
                connect_args=self.connect_args,
            )
        except ImportError:
            raise _missing_driver(self.url) from None
        except Exception as exc:
            if type(exc).__name__ == "NoSuchModuleError":
                raise _missing_driver(self.url) from None
            raise _rejected_url(self.url, exc) from None

    def _fail(self, message: str, code: str, exc: Exception) -> PersistenceError:
        details: dict[str, Any] = {"exception_type": type(exc).__name__}
        state = _sqlstate(exc)
        if state:
            details["sqlstate"] = state
        return PersistenceError(message, error_code=code, details=details)

    def initialize(self) -> None:
        if self._initialized:
            return
        try:
            _role_name, is_super, bypass_rls, owns_objects = inspect_database_role(self.engine)
            privileged = is_super or bypass_rls or owns_objects
            if privileged:
                logger.warning(
                    "Connected to PostgreSQL using a privileged role; RLS isolation may be bypassed. "
                    "Use a restricted application role."
                )
            restricted_role_required = _restricted_role_required()
            if (is_super or bypass_rls or owns_objects) and restricted_role_required:
                attribute = "SUPERUSER" if is_super else "BYPASSRLS" if bypass_rls else "DATABASE_OR_TABLE_OWNER"
                detail = (
                    "which bypasses row-level security (F-01)"
                    if is_super or bypass_rls
                    else "which owns the database or application tables and is not permitted for the restricted application role (F-01)"
                )
                raise PersistenceSchemaError(
                    f"database role has {attribute}, {detail}; "
                    "connect as the restricted application role (e.g. adr_app: NOSUPERUSER NOBYPASSRLS)",
                    error_code="restricted_database_role_required",
                )
            if _tenant_scoped_tokens_configured() and not restricted_role_required and not _privileged_role_override():
                raise PersistenceError(
                    "tenant-scoped tokens require ADR_DB_REQUIRE_RESTRICTED_ROLE=1; "
                    "set ADR_ALLOW_PRIVILEGED_DB_ROLE=1 only for local development",
                    error_code="restricted_database_role_required",
                )
            ensure_schema_at_head(self.engine)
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

    @staticmethod
    def _assert_tenant_owner(owner_value: Any, tenant_id: str | None) -> None:
        """Deny a tenant-bound write onto a foreign or legacy/NULL-owned row.

        The owner is read from the same ``SELECT ... FOR UPDATE`` row as the
        payload, so the check cannot race a concurrent ownership change.
        """
        if tenant_id is None:
            return
        owner = str(owner_value) if owner_value is not None else None
        if owner != tenant_id:
            raise PermissionError("cross-tenant session access denied")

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


        tenant_id = require_tenant_id()
        if tenant_id is not None:
            values["tenant_id"] = tenant_id
        key = str(snapshot.state.id)
        try:
            with tenant_transaction(self.engine, tenant_id or "") as conn:
                query = (
                    sa.select(self.sessions.c.payload, self.sessions.c.tenant_id)
                    .where(self.sessions.c.session_id == key)
                    .with_for_update()
                )
                row = conn.execute(query).first()
                if row is None:
                    try:
                        # A savepoint keeps the outer transaction usable if a concurrent writer
                        # wins the primary-key race and the INSERT raises IntegrityError.
                        with conn.begin_nested():
                            conn.execute(self.sessions.insert().values(session_id=key, **values))
                    except sa.exc.IntegrityError:
                        # Re-read under the row lock; this blocks until the concurrent insert
                        # commits, then applies the same immutable-history and tenant checks.
                        existing = conn.execute(query).first()
                        if existing is None:
                            raise
                        self._assert_tenant_owner(existing[1], tenant_id)
                        ensure_history_is_immutable(deserialize_snapshot(str(existing[0])), snapshot)
                        conn.execute(self.sessions.update().where(self.sessions.c.session_id == key).values(**values))
                else:
                    # A tenant-bound caller may never overwrite another tenant's
                    # (or a legacy NULL-owner) row, even if a resume check raced.
                    self._assert_tenant_owner(row[1], tenant_id)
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
        tenant_id = require_tenant_id() or ""
        try:
            with tenant_transaction(self.engine, tenant_id) as conn:
                row = conn.execute(
                    sa.select(self.sessions.c.payload, self.sessions.c.tenant_id).where(
                        self.sessions.c.session_id == str(session_id)
                    )
                ).first()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to load research session from {self.display_url}",
                "persistence_read_failed",
                exc,
            ) from exc
        if row is None:
            raise PersistenceNotFoundError(f"Research session not found: {session_id}", error_code="session_not_found")
        # Ownership and payload are read in one statement: a tenant-bound resume
        # can never pass a separate check and then load a row that changed owner
        # (F-04/R1). Missing/legacy NULL owners fail closed under a tenant context.


        self._assert_tenant_owner(row[1], tenant_id or None)
        return deserialize_snapshot(str(row[0]))

    def session_tenant_id(self, session_id: UUID) -> str | None:
        """Return the owning tenant for a session, or None for legacy rows (F7).

        Reads through a tenant-scoped transaction. Under strict RLS a caller
        without a matching trusted tenant sees no row (fails closed upstream).
        """
        self.initialize()
        tenant_id = require_tenant_id() or ""
        try:
            with tenant_transaction(self.engine, tenant_id) as conn:
                row = conn.execute(
                    sa.select(self.sessions.c.tenant_id).where(self.sessions.c.session_id == str(session_id))
                ).first()
        except sa.exc.SQLAlchemyError as exc:
            raise self._fail(
                f"Unable to read tenant ownership from {self.display_url}",
                "persistence_read_failed",
                exc,
            ) from exc
        return str(row[0]) if row is not None and row[0] is not None else None

    def session_saved_at(self, session_id: UUID) -> str | None:
        """Cheap change token for read-cache validation (P3-05); no payload deserialization."""
        self.initialize()
        tenant_id = require_tenant_id() or ""
        try:
            with tenant_transaction(self.engine, tenant_id) as conn:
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
        tenant_id = require_tenant_id() or ""
        try:
            with tenant_transaction(self.engine, tenant_id) as conn:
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
        tenant_id = require_tenant_id() or ""
        try:
            with tenant_transaction(self.engine, tenant_id) as conn:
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
