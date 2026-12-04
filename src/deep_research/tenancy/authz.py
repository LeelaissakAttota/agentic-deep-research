"""Route-level RBAC enforcement (P0-4).

``enforce_permission`` is the single place an HTTP route turns the bound
:class:`~deep_research.tenancy.context.TenantContext` into an allow/deny
decision using :data:`deep_research.tenancy.rbac.PERMISSIONS`.

Policy (fail closed):

* A bound tenant context: the member's role must grant ``permission``;
  otherwise :class:`PermissionError` (rendered as the generic 403 by the API
  error handlers, D7).
* Execution marked tenant-bound but the context is missing: denied (D1).
* Genuine legacy/self-hosted mode (no tenant binding at all): token scopes are
  the only authorization layer, so this helper allows the call. The bearer
  scope check (``research:submit`` / ``research:read`` / ``control:admin``) has
  already run before any route body executes.

An unknown permission name is always denied, so a typo can never open a route.
"""

from __future__ import annotations

from .context import get_tenant_context, tenant_binding_required
from .rbac import PERMISSIONS, check_permission

# The one generic message. The HTTP layer replaces it with PERMISSION_DENIED_DETAIL
# anyway; keeping it fixed here avoids leaking role or permission names in logs.
_DENIED = "permission denied"


def enforce_permission(permission: str) -> None:
    """Raise :class:`PermissionError` unless the current caller may ``permission``."""
    if permission not in PERMISSIONS:
        raise PermissionError(_DENIED)
    ctx = get_tenant_context()
    if ctx is None:
        if tenant_binding_required():
            raise PermissionError(_DENIED)
        return  # legacy self-hosted mode: bearer scopes already enforced
    if not check_permission(ctx.role, permission):
        raise PermissionError(_DENIED)


__all__ = ["enforce_permission"]
