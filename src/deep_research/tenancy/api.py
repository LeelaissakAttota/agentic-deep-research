"""Request-time tenant resolution (F7-C2/F7-C3)."""

from __future__ import annotations

from typing import Any

from deep_research.tenancy.context import TenantContext
from deep_research.tenancy.db import tenant_transaction
from deep_research.tenancy.models import Role, memberships


def resolve_membership(engine: Any, *, tenant_id: str, user_id: str) -> Role | None:
    """Return the user's active role for a tenant, or None (deny by default)."""
    with tenant_transaction(engine, tenant_id) as conn:
        row = conn.execute(
            memberships.select().where(
                memberships.c.tenant_id == tenant_id,
                memberships.c.user_id == user_id,
                memberships.c.status == "active",
            )
        ).first()
    if row is None:
        return None
    try:
        return Role(str(row._mapping["role"]))
    except ValueError:
        return None


def build_tenant_context(engine: Any, *, tenant_id: str, user_id: str, requested_tenant: str | None = None) -> TenantContext:
    """Resolve + validate membership; reject unauthorized tenant switching."""
    if requested_tenant is not None and requested_tenant != tenant_id:
        raise PermissionError("tenant switching not authorized")
    role = resolve_membership(engine, tenant_id=tenant_id, user_id=user_id)
    if role is None:
        raise PermissionError("no active membership for tenant")
    return TenantContext(tenant_id=tenant_id, user_id=user_id, role=role)


def assert_tenant_access(ctx: TenantContext, *, resource_tenant_id: str) -> None:
    """Deny access when a resource belongs to a different tenant (IDOR guard)."""
    if ctx.tenant_id != resource_tenant_id:
        raise PermissionError("cross-tenant resource access denied")
