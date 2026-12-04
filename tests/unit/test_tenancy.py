"""Unit tests for F7 tenancy primitives and role/security contracts."""

from __future__ import annotations

import pytest

from deep_research.security import api_tokens
from deep_research.tenancy import (
    Role,
    TenantContext,
    check_permission,
    has_permission,
)
from deep_research.tenancy.context import require_tenant_context, reset_tenant_context, set_tenant_context
from deep_research.tenancy.rbac import ROLE_RANK


def test_role_rank_order():
    assert ROLE_RANK[Role.OWNER] > ROLE_RANK[Role.ADMIN] > ROLE_RANK[Role.RESEARCHER] > ROLE_RANK[Role.VIEWER]


def test_has_permission():
    assert has_permission(Role.ADMIN, Role.RESEARCHER) is True
    assert has_permission(Role.VIEWER, Role.RESEARCHER) is False
    assert has_permission(None, Role.VIEWER) is False


def test_check_permission():
    assert check_permission(Role.ADMIN, "provider.configure") is True
    assert check_permission(Role.OWNER, "provider.configure") is True
    assert check_permission(Role.RESEARCHER, "provider.configure") is False
    assert check_permission(Role.VIEWER, "provider.configure") is False
    assert check_permission(Role.RESEARCHER, "research.create") is True
    assert check_permission(Role.VIEWER, "research.create") is False
    assert check_permission(Role.VIEWER, "research.read") is True
    assert check_permission(Role.RESEARCHER, "research.delete") is True
    assert check_permission(Role.VIEWER, "research.delete") is False
    assert check_permission(None, "research.read") is False
    assert check_permission(Role.VIEWER, "unknown.permission") is False


def test_removed_permissions_fail_closed():
    # U-5: these permissions no longer exist; even the highest role is denied (deny by default).
    for removed in ("member.manage", "tenant.admin", "tenant.owner", "audit.read", "export.request"):
        assert check_permission(Role.OWNER, removed) is False


def test_tenant_context_require():
    token = set_tenant_context(TenantContext(tenant_id="t1", role=Role.ADMIN))
    try:
        ctx = require_tenant_context()
        assert ctx.tenant_id == "t1"
    finally:
        reset_tenant_context(token)
    with pytest.raises(PermissionError):
        require_tenant_context()


def test_token_tenant_identity_parsing_and_authorization():
    raw = '{"scoped-token-123456": {"tenant_id": "t1", "user_id": "u1"}}'
    reg = api_tokens.TokenRegistry(
        single="",
        scoped={"scoped-token-123456": frozenset({api_tokens.SCOPE_SUBMIT})},
        tenants=api_tokens.parse_tenant_identities(raw),
    )
    result = api_tokens.authorize(
        "Bearer scoped-token-123456", api_tokens.SCOPE_SUBMIT, registry=reg
    )
    assert isinstance(result, api_tokens.Authorized)
    assert result.tenant is not None
    assert result.tenant.tenant_id == "t1"
    assert result.tenant.user_id == "u1"
    # Legacy single token remains tenant-free for self-hosted deployments.
    legacy = api_tokens.TokenRegistry(single="a" * 20, scoped={}, tenants={})
    legacy_result = api_tokens.authorize("Bearer " + "a" * 20, api_tokens.SCOPE_SUBMIT, registry=legacy)
    assert isinstance(legacy_result, api_tokens.Authorized) and legacy_result.tenant is None
