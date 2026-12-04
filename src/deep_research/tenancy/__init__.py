"""Multi-tenant isolation (F7)."""

from .authz import enforce_permission
from .api import assert_tenant_access, build_tenant_context, resolve_membership
from .audit import record_audit
from .db import clear_tenant_setting, tenant_transaction
from .context import (
    TenantBinding,
    TenantContext,
    bind_tenant_context,
    get_tenant_context,
    require_tenant_context,
    require_tenant_id,
    reset_tenant_binding_required,
    reset_tenant_context,
    set_tenant_binding_required,
    set_tenant_context,
    tenant_binding_required,
)
from .models import Role
from .rbac import check_permission, has_permission
from .service import provision_tenant

__all__ = [
    "TenantBinding",
    "TenantContext",
    "get_tenant_context",
    "require_tenant_context",
    "require_tenant_id",
    "set_tenant_context",
    "bind_tenant_context",
    "reset_tenant_context",
    "set_tenant_binding_required",
    "reset_tenant_binding_required",
    "tenant_binding_required",
    "Role",
    "has_permission",
    "check_permission",
    "enforce_permission",
    "record_audit",
    "provision_tenant",
    "tenant_transaction",
    "clear_tenant_setting",
    "build_tenant_context",
    "resolve_membership",
    "assert_tenant_access",
]
