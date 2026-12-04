"""Audit logging (F7)."""

from __future__ import annotations

import json
from typing import Any

from deep_research.tenancy.models import audit_logs, new_id, now_utc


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
    audit_id = new_id()
    conn = engine.connect()
    try:
        conn.execute(
            audit_logs.insert().values(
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
        )
        conn.commit()
    finally:
        conn.close()
    return audit_id
