"""Step 5: optional PostgreSQL store for per-run, per-agent token usage.

Opt-in with ``DEEP_RESEARCH_TOKEN_USAGE_STORE=postgres``. The table comes ONLY
from Alembic revision ``0006c_run_token_usage`` (D6: no runtime DDL). It is a
tenant-owned table with strict RLS, so every read/write runs inside
:func:`deep_research.tenancy.db.tenant_transaction`.

Persistence is accounting, not control: a missing table, a missing tenant or a
database error never fails the research run; the report records a short
``persist_error`` code instead (never driver text or URLs).
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from deep_research.tenancy.db import tenant_transaction

TABLE = "adr_run_token_usage"
_COLUMNS = ("agent", "model_id", "calls", "prompt_tokens", "completion_tokens", "total_tokens", "cost_usd", "price_source")


def table_exists(engine: Any) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(sa.text("SELECT to_regclass(:t)"), {"t": TABLE}).scalar())


def save_run_usage(engine: Any, tenant_id: str, run_id: str, rows: list[dict[str, Any]]) -> int:
    """Insert one row per (agent, model) for ``run_id``; returns the number written."""
    if not rows:
        return 0
    payload = [{"tenant_id": tenant_id, "run_id": run_id[:64], **{c: row.get(c) for c in _COLUMNS}} for row in rows]
    with tenant_transaction(engine, tenant_id) as conn:
        conn.execute(
            sa.text(
                f"INSERT INTO {TABLE} (tenant_id, run_id, agent, model_id, calls, prompt_tokens, "
                "completion_tokens, total_tokens, cost_usd, price_source) VALUES (:tenant_id, :run_id, "
                ":agent, :model_id, :calls, :prompt_tokens, :completion_tokens, :total_tokens, :cost_usd, "
                ":price_source)"
            ),
            payload,
        )
    return len(payload)


def load_run_usage(engine: Any, tenant_id: str, run_id: str) -> list[dict[str, Any]]:
    """Rows for one run, visible only to its tenant (RLS)."""
    with tenant_transaction(engine, tenant_id) as conn:
        result = conn.execute(
            sa.text(f"SELECT {', '.join(_COLUMNS)} FROM {TABLE} WHERE run_id = :run_id ORDER BY agent, model_id"), {"run_id": run_id}
        )
        return [dict(row._mapping) for row in result]


def persist(engine_factory: Any, tenant_id: str | None, run_id: str, rows: list[dict[str, Any]]) -> str | None:
    """Best-effort write; returns None on success or a short error code."""
    if not tenant_id:
        return "no_tenant"
    try:
        engine = engine_factory()
        if engine is None:
            return "no_database"
        if not table_exists(engine):
            return "table_missing"  # apply Alembic 0006c_run_token_usage (needs owner approval)
        save_run_usage(engine, tenant_id, run_id, rows)
    except Exception as exc:  # noqa: BLE001 - accounting must never fail a run; no driver text
        return f"error:{type(exc).__name__}"
    return None
