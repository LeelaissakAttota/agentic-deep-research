"""Tenant context propagation (F7).

A request that was authenticated with a tenant-bound token must never silently
fall back to unscoped (legacy) access when its tenant context is missing. The
binding flag below distinguishes the two cases explicitly:

* tenant context present -> its ``tenant_id`` is authoritative;
* no tenant context, but the execution is marked tenant-bound -> fail closed;
* no tenant context and not tenant-bound -> legacy single-tenant/self-hosted mode.

:func:`bind_tenant_context` sets both pieces atomically and returns a token that
:func:`reset_tenant_context` understands, so middleware can unbind in ``finally``.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Optional

from deep_research.tenancy.models import Role


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    user_id: str | None = None
    role: Role | None = None

    def has_role(self, minimum: Role) -> bool:
        if self.role is None:
            return False
        from deep_research.tenancy.models import ROLE_RANK

        return ROLE_RANK.get(self.role, 0) >= ROLE_RANK.get(minimum, 0)


@dataclass(frozen=True)
class TenantBinding:
    """The two contextvars tokens installed by :func:`bind_tenant_context`."""

    context: Token[Optional[TenantContext]]
    required: Token[bool]


_current: ContextVar[Optional[TenantContext]] = ContextVar("tenant_context", default=None)
_tenant_binding_required: ContextVar[bool] = ContextVar("tenant_binding_required", default=False)


def get_tenant_context() -> TenantContext | None:
    return _current.get()


def set_tenant_context(ctx: TenantContext) -> Token[Optional[TenantContext]]:
    """Install a context without marking the execution tenant-bound.

    This stays the low-level primitive used by tests and direct callers; request
    middleware should use :func:`bind_tenant_context` so a lost context fails
    closed instead of being mistaken for legacy mode.
    """
    return _current.set(ctx)


def reset_tenant_context(token: Token[Optional[TenantContext]] | TenantBinding) -> None:
    """Undo either :func:`set_tenant_context` or :func:`bind_tenant_context`."""
    if isinstance(token, TenantBinding):
        _current.reset(token.context)
        _tenant_binding_required.reset(token.required)
        return
    _current.reset(token)


def set_tenant_binding_required() -> Token[bool]:
    """Mark this execution as tenant-bound before/without installing a context."""
    return _tenant_binding_required.set(True)


def reset_tenant_binding_required(token: Token[bool]) -> None:
    _tenant_binding_required.reset(token)


def bind_tenant_context(ctx: TenantContext) -> TenantBinding:
    """Atomically mark the execution tenant-bound and install its context."""
    required = _tenant_binding_required.set(True)
    context = _current.set(ctx)
    return TenantBinding(context=context, required=required)


def tenant_binding_required() -> bool:
    return _tenant_binding_required.get()


def require_tenant_id() -> str | None:
    """Return the active tenant id, or ``None`` only for legacy unbound mode.

    Raises :class:`PermissionError` when the execution is marked tenant-bound but
    the context is missing. Callers must not treat that case as unscoped access.
    """
    ctx = _current.get()
    if ctx is not None:
        return ctx.tenant_id
    if _tenant_binding_required.get():
        raise PermissionError("tenant context required")
    return None


def require_tenant_context() -> TenantContext:
    ctx = _current.get()
    if ctx is None:
        raise PermissionError("tenant context required")
    return ctx
