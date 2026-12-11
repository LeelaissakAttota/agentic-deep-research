"""Tenant provisioning (F7)."""

from __future__ import annotations

from typing import Any

from deep_research.tenancy.models import new_id, now_utc, tenants


def provision_tenant(engine: Any, *, name: str, slug: str) -> str:
    tenant_id = new_id()
    conn = engine.connect()
    try:
        conn.execute(
            tenants.insert().values(
                tenant_id=tenant_id,
                name=name,
                slug=slug,
                status="active",
                created_at=now_utc(),
                updated_at=now_utc(),
            )
        )
        conn.commit()
    finally:
        conn.close()
    return tenant_id
