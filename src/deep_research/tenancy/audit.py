"""Audit logging (F7, P0-5 security events)."""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from deep_research.observability.logging import get_logger
from deep_research.tenancy.db import tenant_transaction
from deep_research.tenancy.models import audit_logs, new_id, now_utc

logger = get_logger("deep_research.tenancy.audit")

_DEFAULT_AUDIT_RATE_LIMIT_PER_MIN = 60
_AUDIT_RATE_LIMIT_ENV = "ADR_AUDIT_RATE_LIMIT_PER_MIN"
_AUDIT_RATE_LIMIT_WINDOW_SECONDS = 60.0


class AuditRateLimiter:
    """Thread-safe, in-process, per-key sliding-window limiter.

    A key is a ``(tenant_id, event_type)`` pair. The limiter is per process:
    every worker enforces its own budget, which is the intended best-effort
    cap on audit rows. It never raises and never blocks the caller: a denied
    key simply returns False so the caller can skip the optional row.
    """

    def __init__(
        self,
        limit_per_minute: int = _DEFAULT_AUDIT_RATE_LIMIT_PER_MIN,
        *,
        window_seconds: float = _AUDIT_RATE_LIMIT_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit_per_minute < 0:
            raise ValueError("limit_per_minute must be non-negative")
        self._limit = limit_per_minute
        self._window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], deque[float]] = {}
        self._dropped = 0

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def dropped(self) -> int:
        with self._lock:
            return self._dropped

    def check(self, key: tuple[str, str]) -> bool:
        """Return True when one more write for ``key`` is allowed."""
        if self._limit == 0:
            return True
        now = self._clock()
        with self._lock:
            window = self._events.get(key)
            if window is None:
                self._events[key] = deque([now])
                return True
            while window and now - window[0] >= self._window_seconds:
                window.popleft()
            if not window:
                # The key aged out; start a fresh window for it.
                self._events.pop(key, None)
                self._events[key] = deque([now])
                return True
            if len(window) >= self._limit:
                self._dropped += 1
                return False
            window.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._dropped = 0


_LIMITER = AuditRateLimiter()
_LIMITER_LOCK = threading.Lock()


def _configured_limit_per_min() -> int:
    """Read ``ADR_AUDIT_RATE_LIMIT_PER_MIN`` (default 60, 0 = unlimited)."""
    raw = os.environ.get(_AUDIT_RATE_LIMIT_ENV, "").strip()
    if not raw:
        return _DEFAULT_AUDIT_RATE_LIMIT_PER_MIN
    try:
        value = int(raw)
    except ValueError:
        # An unreadable value falls back to the default instead of denying
        # audit writes. The raw value is not logged (config values are not
        # guaranteed to be non-sensitive).
        logger.warning("audit_rate_limit_invalid")
        return _DEFAULT_AUDIT_RATE_LIMIT_PER_MIN
    if value < 0:
        logger.warning("audit_rate_limit_invalid")
        return _DEFAULT_AUDIT_RATE_LIMIT_PER_MIN
    return value


def _rate_limiter() -> AuditRateLimiter:
    """Return the process limiter, rebuilding it when the limit changed."""
    global _LIMITER
    limit = _configured_limit_per_min()
    if limit != _LIMITER.limit:
        with _LIMITER_LOCK:
            if limit != _LIMITER.limit:
                _LIMITER = AuditRateLimiter(limit)
    return _LIMITER


def reset_audit_rate_limiter() -> None:
    """Clear windows/drop counts (used by tests and after config changes)."""
    _LIMITER.reset()


def audit_rate_limiter() -> AuditRateLimiter:
    """Return the process limiter (also used by tests and ops introspection)."""
    return _rate_limiter()


def record_audit(
    engine: Any,
    *,
    tenant_id: str | None,
    actor_user_id: str | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    outcome: str = "success",
    metadata: dict[str, Any] | None = None,
) -> str:
    """Insert one audit row, scoped by the tenant transaction when applicable.

    ``adr_audit_logs`` is under FORCE RLS. A tenant-scoped row can only be
    written when ``app.current_tenant`` matches its ``tenant_id``, which
    :func:`tenant_transaction` sets transaction-locally and safely. A
    ``tenant_id=None`` row is not tenant-bound; under the strict adr_app
    policy it is quarantined (invisible and rejected by the WITH CHECK), so
    the tenant-scoped path above is the supported one for runtime writes.
    """
    audit_id = new_id()
    values: dict[str, Any] = dict(
        audit_id=audit_id,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        metadata=json.dumps(metadata or {}),
        created_at=now_utc(),
    )
    if tenant_id is not None:
        with tenant_transaction(engine, tenant_id) as conn:
            conn.execute(audit_logs.insert().values(**values))
    else:
        with engine.begin() as conn:
            conn.execute(audit_logs.insert().values(**values))
    return audit_id


def record_security_event(
    engine: Any,
    *,
    tenant_id: str | None,
    actor_user_id: str | None,
    action: str,
    resource_type: str = "http_request",
    outcome: str = "denied",
    metadata: dict[str, Any] | None = None,
) -> str | None:
    """Write one best-effort security-audit event; never raise, never leak ids.

    Only the fixed event type and the error class are logged on failure. Tenant
    ids, resource ids, tokens and request bodies are never logged or echoed.

    Security-audit writes are rate limited per (tenant, event type). When the
    per-minute budget is exhausted the row is skipped, a dropped counter and one
    structured log line are emitted, and the caller still returns None: the
    denial (403) is decided before this call and is unaffected.
    """
    limiter = _rate_limiter()
    if not limiter.check((tenant_id or "", action)):
        # No ids, no metadata, no resource data in the log line.
        logger.warning(
            "security_audit_rate_limited",
            event_type=action,
            limit=limiter.limit,
            dropped=limiter.dropped,
        )
        return None
    try:
        return record_audit(
            engine,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=None,
            outcome=outcome,
            metadata=metadata,
        )
    except Exception as exc:  # noqa: BLE001 - best effort: 403 semantics must not change
        logger.warning(
            "security_audit_write_failed",
            error_type=type(exc).__name__,
            action=action,
        )
        return None
