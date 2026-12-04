"""Step 3: PostgreSQL-backed HITL state (approval decisions, audit trail, control toggles).

Opt-in with ``DEEP_RESEARCH_HITL_STORE=postgres``. The default ``file`` keeps the
existing JSON/JSONL files. The tables come ONLY from Alembic revision
``0006b_hitl_state`` (D6: the runtime never runs DDL); when they are missing the
postgres store fails closed with an actionable message instead of silently
writing to files.

* ``adr_hitl_audit``: append-only events (step decisions, run creation,
  settings/key changes - key names only, never values).
* ``adr_control_settings``: one boolean per toggle.

Both classes are drop-in replacements for :class:`AuditLog` and
:class:`ControlSettings` (same public methods and return shapes).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa

from deep_research.control.runtime import _strict_bool, env_approval_default

AUDIT_TABLE = "adr_hitl_audit"
SETTINGS_TABLE = "adr_control_settings"
REQUIRED_TABLES = (AUDIT_TABLE, SETTINGS_TABLE)
_TOGGLES = ("approval_mode", "auto_approve_low_risk")


class HitlStoreUnavailable(RuntimeError):
    """The postgres HITL store was requested but its tables/URL are not available."""


def missing_tables(engine: Any) -> list[str]:
    with engine.connect() as conn:
        return [t for t in REQUIRED_TABLES if not conn.execute(sa.text("SELECT to_regclass(:t)"), {"t": t}).scalar()]


def build_hitl_engine(database_url: str | None) -> Any:
    """Engine for the HITL store, or raise :class:`HitlStoreUnavailable` (never echoes the URL)."""
    if not database_url:
        raise HitlStoreUnavailable("DEEP_RESEARCH_HITL_STORE=postgres requires ADR_DATABASE_URL")
    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    try:
        engine = sa.create_engine(normalize_database_url(database_url), pool_pre_ping=True, future=True)
        missing = missing_tables(engine)
    except HitlStoreUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - never chain driver text (may contain the URL)
        raise HitlStoreUnavailable(f"HITL store unreachable ({type(exc).__name__})") from None
    if missing:
        engine.dispose()
        raise HitlStoreUnavailable(
            f"HITL tables missing ({', '.join(missing)}); apply Alembic revision 0006b_hitl_state "
            "(needs owner approval) or set DEEP_RESEARCH_HITL_STORE=file"
        )
    return engine


class PgAuditLog:
    """Append-only audit trail in ``adr_hitl_audit`` (same API as ``AuditLog``)."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def record(self, event: dict[str, Any]) -> dict[str, Any]:
        at = datetime.now(timezone.utc)
        entry = {"at": at.isoformat().replace("+00:00", "Z"), **event}
        payload = json.dumps(entry, default=str)
        with self._engine.begin() as conn:
            conn.execute(
                sa.text(f"INSERT INTO {AUDIT_TABLE} (at, run_id, event, payload) "
                        "VALUES (:at, :run_id, :event, CAST(:payload AS JSONB))"),
                {"at": at, "run_id": _short(event.get("run_id")), "event": _short(event.get("event")) or "event",
                 "payload": payload},
            )
        return entry

    def tail(self, limit: int = 200, run_id: str | None = None) -> list[dict[str, Any]]:
        sql = f"SELECT payload FROM {AUDIT_TABLE}"
        params: dict[str, Any] = {"limit": max(1, int(limit))}
        if run_id:
            sql += " WHERE run_id = :run_id"
            params["run_id"] = run_id
        sql += " ORDER BY id DESC LIMIT :limit"
        with self._engine.connect() as conn:
            rows = conn.execute(sa.text(sql), params).scalars().all()
        return [dict(r) if isinstance(r, dict) else json.loads(r) for r in rows]


class PgControlSettings:
    """Control toggles in ``adr_control_settings`` (same API and precedence as ``ControlSettings``)."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine
        self._lock = threading.Lock()

    def load(self) -> dict[str, bool]:
        with self._engine.connect() as conn:
            rows = dict(conn.execute(sa.text(f"SELECT name, value FROM {SETTINGS_TABLE}")).all())
        approval = _strict_bool(rows.get("approval_mode"))
        auto = _strict_bool(rows.get("auto_approve_low_risk"))
        return {
            "approval_mode": env_approval_default() if approval is None else approval,
            "auto_approve_low_risk": False if auto is None else auto,
        }

    def update(self, **changes: bool | None) -> dict[str, bool]:
        with self._lock, self._engine.begin() as conn:
            for name, value in changes.items():
                if value is None or name not in _TOGGLES:
                    continue
                conn.execute(
                    sa.text(f"INSERT INTO {SETTINGS_TABLE} (name, value, updated_at) VALUES (:n, :v, now()) "
                            "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
                    {"n": name, "v": bool(value)},
                )
        return self.load()


def _short(value: Any, limit: int = 64) -> str | None:
    return str(value)[:limit] if value not in (None, "") else None


__all__ = ["PgAuditLog", "PgControlSettings", "HitlStoreUnavailable", "build_hitl_engine", "missing_tables",
           "REQUIRED_TABLES"]
