"""Tenant context propagation for PostgreSQL RLS (F7-01)."""

from __future__ import annotations

import importlib.util
from contextlib import contextmanager
from typing import Any, Iterator

import sqlalchemy as sa

_ENGINE: Any | None = None


def tenancy_engine() -> Any | None:
    """Return a lazily built engine for authenticated tenant lookups.

    PostgreSQL is the only supported backend. A missing/invalid URL returns
    ``None`` so callers can fail closed without leaking driver text.
    """
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    if importlib.util.find_spec("psycopg") is None:
        return None
    from deep_research.scale.config import ScaleSettings

    url = ScaleSettings().secret("database_url")
    if not url:
        return None
    try:
        from deep_research.persistence.sqlalchemy_repository import normalize_database_url

        _ENGINE = sa.create_engine(normalize_database_url(url), pool_pre_ping=True, future=True)
    except Exception:  # noqa: BLE001 - never echo a URL that may contain a password
        return None
    return _ENGINE


@contextmanager
def tenant_transaction(engine: Any, tenant_id: str) -> Iterator[Any]:
    """Yield a connection with ``app.current_tenant`` set transaction-locally.

    ``set_config(..., true)`` is scoped to the transaction: when the context
    exits, the setting is reverted even if the connection is returned to a pool.
    No tenant context is ever left on a pooled connection (pool size 1 A-then-B
    is safe). Rollback happens on ANY abnormal exit, including cancellation
    (``BaseException``); a failed rollback never masks the original error; the
    connection is always closed. The ``tenant_id`` is bound as a parameter, so
    injection is inert.
    """
    conn = engine.connect()
    trans = conn.begin()
    try:
        # ``set_config(..., true)`` is the parameter-safe equivalent of SET LOCAL.
        # A bound SET can never be prepared by PostgreSQL (syntax error at $1).
        conn.execute(sa.text("SELECT set_config('app.current_tenant', :tid, true)"), {"tid": tenant_id})
        yield conn
    except BaseException:
        # Cancellation, exceptions, rollback: never commit a partial tenant write.
        try:
            trans.rollback()
        except Exception:  # noqa: BLE001 - never mask the original error
            pass
        # Defensive: clear any residual setting before returning to the pool.
        try:
            conn.execute(sa.text("RESET app.current_tenant"))
        except Exception:  # noqa: BLE001 - connection may already be broken
            pass
        raise
    else:
        trans.commit()
    finally:
        conn.close()


def clear_tenant_setting(conn: Any) -> None:
    """Explicitly clear any tenant setting on a connection (defensive)."""
    conn.execute(sa.text("RESET app.current_tenant"))
