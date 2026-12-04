"""Focused F7 tests for API tenant binding, cache and service-level IDOR guards."""

from __future__ import annotations

from uuid import UUID

import pytest

from deep_research.api import research_service
from deep_research.api.main import _establish_tenant_context
from deep_research.core.config import Settings
from deep_research.security import api_tokens
from deep_research.tenancy.context import TenantContext, reset_tenant_context, set_tenant_context
from tests.unit.test_research_intelligence import make_snapshot


def test_authorization_carries_server_side_tenant_binding(monkeypatch):
    token = "tenant-token-123456"
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, f'{{"{token}": ["research:submit"]}}')
    monkeypatch.setenv(api_tokens.TENANT_IDENTITIES_ENV, f'{{"{token}": {{"tenant_id": "t1", "user_id": "u1"}}}}')
    registry = api_tokens.TokenRegistry.from_env()
    result = api_tokens.authorize(
        f"Bearer {token}", api_tokens.SCOPE_SUBMIT, registry=registry
    )
    assert isinstance(result, api_tokens.Authorized)
    assert result.tenant is not None and result.tenant.tenant_id == "t1"


def test_establish_tenant_context_rejects_switch_and_missing_membership(monkeypatch):
    result = api_tokens.Authorized(
        frozenset({api_tokens.SCOPE_SUBMIT}), tenant=api_tokens.TenantIdentity("t1", "u1")
    )

    def _build(engine, **kwargs):
        if kwargs.get("requested_tenant") == "t2":
            raise PermissionError("tenant switching not authorized")
        return TenantContext(tenant_id="t1", user_id="u1")

    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())
    monkeypatch.setattr("deep_research.tenancy.api.build_tenant_context", _build)

    token = _establish_tenant_context({"headers": [(b"x-tenant-id", b"t1")]}, result)
    assert token is not None
    reset_tenant_context(token)
    with pytest.raises(PermissionError):
        _establish_tenant_context({"headers": [(b"x-tenant-id", b"t2")]}, result)


def test_missing_user_binding_fails_closed():
    result = api_tokens.Authorized(
        frozenset({api_tokens.SCOPE_SUBMIT}), tenant=api_tokens.TenantIdentity("t1")
    )
    with pytest.raises(PermissionError):
        _establish_tenant_context({}, result)


def test_service_idor_guard_denies_cross_tenant_session_read():
    snapshot = make_snapshot(
        session_id=UUID(int=91_001),
        request_id=UUID(int=91_002),
    )

    class _Repo:
        def load_session(self, session_id: UUID):
            return snapshot

        def session_tenant_id(self, session_id: UUID) -> str:
            return "t2"

        def session_saved_at(self, session_id: UUID) -> str:
            return snapshot.saved_at.isoformat()

    app = research_service.ResearchApplication(Settings(), session_repository=_Repo())
    token = set_tenant_context(TenantContext(tenant_id="t1", user_id="u1"))
    try:
        with pytest.raises(PermissionError):
            app.get(snapshot.state.id)
    finally:
        reset_tenant_context(token)
