"""Audit logging (F7, P0-5 security events)."""

from __future__ import annotations

import json
from typing import Any

from deep_research.observability.logging import get_logger
from deep_research.tenancy.db import tenant_transaction
from deep_research.tenancy.models import audit_logs, new_id, now_utc

logger = get_logger("deep_research.tenancy.audit")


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
    """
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
