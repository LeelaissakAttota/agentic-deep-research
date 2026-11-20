"""Shared PostgreSQL engine and DB-API-style connection shim for auxiliary stores.

The assistant, lessons and span stores historically used short-lived ``sqlite3`` connections and
``?`` placeholders. This module keeps their public interfaces unchanged while routing every
operation to PostgreSQL through SQLAlchemy. Legacy path arguments are used only as stable logical
identifiers (mapped to deterministic PostgreSQL schemas); no local database file is created,
read, modified or deleted.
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


def scope_schema(kind: str, identifier: str | os.PathLike[str]) -> str:
    """Deterministic schema name for a store identifier (stable across restarts)."""
    digest = hashlib.sha256(str(identifier).encode("utf-8")).hexdigest()[:12]
    return f"adr_{kind}_{digest}"


def ensure_schema(kind: str, identifier: str | os.PathLike[str]) -> str:
    """Create the store's schema if needed (idempotent, never drops data)."""
    schema = scope_schema(kind, identifier)
    try:
        with shared_engine().begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    except PersistenceError:
        raise
    except sa.exc.SQLAlchemyError as exc:
        raise _normalize(exc) from exc
    return schema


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
    """Dict-like row compatible with ``sqlite3.Row`` usage in the legacy stores."""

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
    __slots__ = ("_result", "lastrowid")

    def __init__(self, result: Any) -> None:
        self._result = result
        self.lastrowid = 0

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
    """Yield a connection pinned to the store's schema; commit on success, roll back on error."""
    schema = ensure_schema(kind, identifier)
    try:
        connection = shared_engine().connect()
    except sa.exc.SQLAlchemyError as exc:
        raise _normalize(exc) from exc
    with connection:
        try:
            connection.execute(sa.text(f'SET search_path TO "{schema}"'))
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


def store_has_key(kind: str, identifier: str | os.PathLike[str], key: str) -> bool:
    """Whether an existing store already holds ``key`` (no store creation, no local file check)."""
    schema = scope_schema(kind, identifier)
    try:
        with shared_engine().connect() as conn:
            table = conn.execute(
                sa.text(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema = :schema AND table_name = 'kv'"
                ),
                {"schema": schema},
            ).first()
            if table is None:
                return False
            return conn.execute(
                sa.text(f'SELECT 1 FROM "{schema}".kv WHERE key = :key'), {"key": key}
            ).first() is not None
    except sa.exc.SQLAlchemyError as exc:
        raise _normalize(exc) from exc


def dispose_engines() -> None:
    """Release pooled connections (used by tests and shutdown hooks)."""
    global _engines
    with _engines_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines = {}
