"""Shared PostgreSQL engine and DB-API-style connection shim for auxiliary stores.

The assistant, lessons and span stores use a small DB-API-style connection and ``?`` placeholders.
This module keeps their public interfaces unchanged while routing every
operation to PostgreSQL through SQLAlchemy. Legacy path arguments are stable logical
identifiers (``store_key``). They are not schemas and no local database file is created,
read, modified or deleted.

Schema is owned by Alembic (revision ``0008_aux_tenant_scope``). This module never
issues DDL. Each connection sets ``app.current_tenant``, ``app.store_key`` and
``app.current_user`` for the transaction so the compatibility views and row level
security policies see only the caller's rows. With no tenant context (and the
execution not marked tenant-bound) the sentinel tenant ``legacy`` is used, which
is also the backfill value for rows copied from the old per-identifier schemas.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from contextlib import contextmanager
from typing import Any, Iterator

import sqlalchemy as sa

from deep_research.persistence.contracts import PersistenceError
from deep_research.persistence.sqlalchemy_repository import normalize_database_url


def _normalize(exc: Exception) -> PersistenceError:
    """Fail closed with a credential-free error; never leak a raw driver exception."""
    return PersistenceError(
        "PostgreSQL auxiliary store is unreachable or rejected the connection; "
        "check ADR_DATABASE_URL",
        error_code="store_unavailable",
        details={"exception_type": type(exc).__name__},
    )

_engines: dict[str, sa.Engine] = {}
_engines_lock = threading.Lock()
_PLACEHOLDER = re.compile(r"\?")


def store_database_url() -> str:
    """The mandatory PostgreSQL URL (same configuration as research persistence)."""
    from deep_research.scale.config import ScaleSettings

    return ScaleSettings().require_database_url()


def shared_engine() -> sa.Engine:
    """One pooled engine per configured URL, shared by all auxiliary stores."""
    url = normalize_database_url(store_database_url())
    with _engines_lock:
        engine = _engines.get(url)
        if engine is None:
            engine = sa.create_engine(
                url,
                pool_pre_ping=True,
                future=True,
                pool_size=5,
                max_overflow=10,
                pool_timeout=30,
                connect_args={"connect_timeout": 10},
            )
            _engines[url] = engine
        return engine


# Backfill tenant for rows copied from pre-0008 per-identifier schemas, and the
# tenant used when no tenant context is installed (legacy single-tenant mode).
# Keep in sync with alembic/versions/0008_aux_tenant_scope.py.
LEGACY_TENANT_ID = "legacy"

# Base tables addressed by upserts. Reads go through the Alembic views, which
# hide these scope columns so ``SELECT *`` stays shaped like the original tables.
ASSISTANT_KV = "adr_assistant_kv"
TOOL_STATS = "adr_tool_stats"
LEARNING_RUNS = "adr_learning_runs"
IDENTITY_VERSIONS = "adr_identity_versions"
SPANS = "adr_spans"


def scope_schema(kind: str, identifier: str | os.PathLike[str]) -> str:
    """Deterministic store key for a legacy identifier (stable across restarts).

    The value matches the schema name used before revision 0008 so backfilled
    rows stay addressable. It is a column value, not a schema this process creates.
    """
    digest = hashlib.sha256(str(identifier).encode("utf-8")).hexdigest()[:12]
    return f"adr_{kind}_{digest}"


def current_store_scope() -> tuple[str, str]:
    """``(tenant_id, user_id)`` for this execution.

    A missing context in legacy (unbound) mode returns :data:`LEGACY_TENANT_ID`
    and an empty user. A tenant-bound execution with no context raises
    ``PermissionError`` (fail closed). An empty ``tenant_id`` is returned as-is
    so the NOT NULL / CHECK constraints reject the write.
    """
    from deep_research.tenancy.context import get_tenant_context, tenant_binding_required

    ctx = get_tenant_context()
    if ctx is None:
        if tenant_binding_required():
            raise PermissionError("tenant context required")
        return LEGACY_TENANT_ID, ""
    return ctx.tenant_id, ctx.user_id or ""


def translate_sql(sql: str) -> tuple[str, list[str]]:
    """Replace ``?`` placeholders outside string literals with named SQLAlchemy parameters."""
    out: list[str] = []
    names: list[str] = []
    in_quote = False
    i = 0
    while i < len(sql):
        char = sql[i]
        if in_quote:
            out.append(char)
            if char == "'":
                if i + 1 < len(sql) and sql[i + 1] == "'":
                    out.append(sql[i + 1])
                    i += 2
                    continue
                in_quote = False
            i += 1
            continue
        if char == "'":
            in_quote = True
            out.append(char)
        elif char == "?":
            name = f"p{len(names)}"
            names.append(name)
            out.append(":" + name)
        else:
            out.append(char)
        i += 1
    return "".join(out), names


class _Row:
    """Dict-like row supporting column-name and positional access."""

    __slots__ = ("_row",)

    def __init__(self, row: Any) -> None:
        self._row = row

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            return self._row._mapping[key]
        return self._row[key]

    def keys(self) -> list[str]:
        return list(self._row._mapping.keys())

    def get(self, key: str, default: Any = None) -> Any:
        return self._row._mapping.get(key, default)

    def __iter__(self) -> Any:
        return iter(self._row)

    def __len__(self) -> int:
        return len(self._row)

    def __repr__(self) -> str:
        return f"Row({dict(self._row._mapping)!r})"


class _Cursor:
    __slots__ = ("_result",)

    def __init__(self, result: Any) -> None:
        self._result = result

    def fetchone(self) -> _Row | None:
        row = self._result.fetchone()
        return _Row(row) if row is not None else None

    def fetchall(self) -> list[_Row]:
        return [_Row(row) for row in self._result.fetchall()]

    @property
    def rowcount(self) -> int:
        return int(self._result.rowcount)

    def close(self) -> None:
        self._result.close()


class StoreConnection:
    """PostgreSQL connection exposing the small DB-API surface the stores rely on."""

    def __init__(self, connection: sa.Connection) -> None:
        self._connection = connection

    def execute(self, sql: str, params: Any = ()) -> _Cursor:
        statement, names = translate_sql(sql)
        bound = dict(zip(names, params))
        return _Cursor(self._connection.execute(sa.text(statement), bound))

    def executemany(self, sql: str, seq: Any) -> None:
        for params in seq:
            self.execute(sql, params)

    def executescript(self, script: str) -> None:
        for statement in script.split(";"):
            text = statement.strip()
            if text:
                self._connection.execute(sa.text(text))

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        """No-op: the underlying pooled connection is released by the context manager."""


@contextmanager
def store_connection(kind: str, identifier: str | os.PathLike[str]) -> Iterator[StoreConnection]:
    """Yield a connection scoped to this store's tenant and key.

    Commit on success, roll back on error. Does not create schemas or tables.
    """
    tenant_id, user_id = current_store_scope()
    store_key = scope_schema(kind, identifier)
    try:
        connection = shared_engine().connect()
    except sa.exc.SQLAlchemyError as exc:
        raise _normalize(exc) from exc
    with connection:
        try:
            connection.execute(
                sa.text("SELECT set_config('app.current_tenant', :tid, true)"),
                {"tid": tenant_id},
            )
            connection.execute(
                sa.text("SELECT set_config('app.store_key', :key, true)"),
                {"key": store_key},
            )
            connection.execute(
                sa.text("SELECT set_config('app.current_user', :uid, true)"),
                {"uid": user_id},
            )
        except sa.exc.SQLAlchemyError as exc:
            raise _normalize(exc) from exc
        wrapper = StoreConnection(connection)
        try:
            yield wrapper
        except Exception:
            connection.rollback()
            raise
        else:
            connection.commit()


def assert_store_ready(kind: str, identifier: str | os.PathLike[str], relation: str) -> None:
    """Fail if the Alembic-owned relation is missing. Never creates it."""
    if not relation.isidentifier():
        raise ValueError("relation name is not a SQL identifier")
    with store_connection(kind, identifier) as db:
        db.execute(f"SELECT 1 FROM {relation} WHERE false")


def store_has_key(kind: str, identifier: str | os.PathLike[str], key: str) -> bool:
    """Whether an existing store already holds ``key`` (no store creation, no local file check)."""
    try:
        with store_connection(kind, identifier) as db:
            return db.execute("SELECT 1 FROM kv WHERE key = ?", (key,)).fetchone() is not None
    except sa.exc.SQLAlchemyError as exc:
        raise _normalize(exc) from exc


def dispose_engines() -> None:
    """Release pooled connections (used by tests and shutdown hooks)."""
    global _engines
    with _engines_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines = {}
