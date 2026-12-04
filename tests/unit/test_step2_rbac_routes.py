"""Step 2 / P0-4: route-level RBAC on the research API and the control API.

Offline and mock-only: membership lookups and the research application are
stubbed, so no orchestrator, network or tenant database row is involved. Every
denial must be the single generic 403 body (D7).
"""

from __future__ import annotations

import asyncio
import json
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from deep_research.api import main as api_main
from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL
from deep_research.api.research_service import ResearchRunResponse, ResearchSubmission
from deep_research.security import api_tokens
from deep_research.tenancy import rbac
from deep_research.tenancy.authz import enforce_permission
from deep_research.tenancy.context import (
    TenantContext,
    bind_tenant_context,
    reset_tenant_binding_required,
    reset_tenant_context,
    set_tenant_binding_required,
)
from deep_research.tenancy.models import Role

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

DENIED = {"detail": PERMISSION_DENIED_DETAIL}
LEGACY = "l" * 32
TOKENS = {
    "viewer-token-000000001": "viewer",
    "researcher-token-00001": "researcher",
    "admin-token-0000000001": "admin",
    "owner-token-0000000001": "owner",
}
ROLE_BY_USER = {"u-viewer": Role.VIEWER, "u-researcher": Role.RESEARCHER, "u-admin": Role.ADMIN,
                "u-owner": Role.OWNER}
ALL = [api_tokens.SCOPE_SUBMIT, api_tokens.SCOPE_READ, api_tokens.SCOPE_ADMIN]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _tenant_tokens(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    calls: list[str] = []

    async def fake_submit(submission: ResearchSubmission) -> ResearchRunResponse:
        calls.append("submit")
        return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="completed")

    def fake_get(session_id: object) -> ResearchRunResponse:
        calls.append("get")
        return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="completed")

    def fake_membership(engine: Any, *, tenant_id: str, user_id: str) -> Role | None:
        return ROLE_BY_USER.get(user_id) if tenant_id == "t1" else None

    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, json.dumps({t: ALL for t in TOKENS}))
    monkeypatch.setenv(api_tokens.TENANT_IDENTITIES_ENV, json.dumps(
        {t: {"tenant_id": "t1", "user_id": f"u-{r}"} for t, r in TOKENS.items()}))
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())
    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", fake_membership)
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 0)
    monkeypatch.setattr(api_main.research_application, "submit", fake_submit)
    monkeypatch.setattr(api_main.research_application, "get", fake_get)
    yield calls


async def _request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=api_main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, **kwargs)


def _call(method: str, path: str, **kwargs: Any) -> httpx.Response:
    return asyncio.run(_request(method, path, **kwargs))


SESSION = "/research/00000000-0000-0000-0000-000000000001"
BODY = {"objective": "Deterministic battery research"}


# --- enforce_permission (unit) -------------------------------------------------------------


@pytest.mark.parametrize(("role", "permission", "allowed"), [
    (Role.VIEWER, "research.read", True),
    (Role.VIEWER, "research.create", False),
    (Role.VIEWER, "provider.configure", False),
    (Role.RESEARCHER, "research.create", True),
    (Role.RESEARCHER, "provider.configure", False),
    (Role.ADMIN, "provider.configure", True),
    (Role.OWNER, "provider.configure", True),
    (None, "research.read", False),
])
def test_enforce_permission_matrix(role: Role | None, permission: str, allowed: bool) -> None:
    binding = bind_tenant_context(TenantContext(tenant_id="t1", user_id="u1", role=role))
    try:
        if allowed:
            enforce_permission(permission)
        else:
            with pytest.raises(PermissionError) as info:
                enforce_permission(permission)
            assert str(info.value) == "permission denied"
    finally:
        reset_tenant_context(binding)


def test_enforce_permission_unknown_name_always_denied() -> None:
    with pytest.raises(PermissionError):
        enforce_permission("research.creat")  # typo must never open a route
    binding = bind_tenant_context(TenantContext(tenant_id="t1", user_id="u1", role=Role.OWNER))
    try:
        with pytest.raises(PermissionError):
            enforce_permission("tenant.admin")  # removed by U-5; unknown now
    finally:
        reset_tenant_context(binding)


def test_enforce_permission_lost_context_fails_closed() -> None:
    marker = set_tenant_binding_required()
    try:
        with pytest.raises(PermissionError):
            enforce_permission("research.read")
    finally:
        reset_tenant_binding_required(marker)


def test_enforce_permission_legacy_unbound_mode_defers_to_token_scopes() -> None:
    enforce_permission("research.create")  # no tenant binding at all: no exception


# --- research API wiring ---------------------------------------------------------------------


def test_viewer_cannot_create_research_and_no_run_starts(_tenant_tokens: list[str]) -> None:
    resp = _call("POST", "/research", json=BODY, headers=_auth("viewer-token-000000001"))
    assert resp.status_code == 403
    assert resp.json() == DENIED
    assert _tenant_tokens == []  # denied before the run slot / application call


@pytest.mark.parametrize("token", ["researcher-token-00001", "admin-token-0000000001", "owner-token-0000000001"])
def test_researcher_and_above_can_create_research(token: str, _tenant_tokens: list[str]) -> None:
    resp = _call("POST", "/research", json=BODY, headers=_auth(token))
    assert resp.status_code == 200
    assert _tenant_tokens == ["submit"]


def test_viewer_can_read_research(_tenant_tokens: list[str]) -> None:
    resp = _call("GET", SESSION, headers=_auth("viewer-token-000000001"))
    assert resp.status_code == 200
    assert _tenant_tokens == ["get"]


def test_get_research_is_wired_to_research_read(monkeypatch: pytest.MonkeyPatch, _tenant_tokens: list[str]) -> None:
    # Raise the bar for research.read: a viewer must now be denied, proving the route consults RBAC.
    monkeypatch.setitem(rbac.PERMISSIONS, "research.read", Role.ADMIN)
    resp = _call("GET", SESSION, headers=_auth("viewer-token-000000001"))
    assert resp.status_code == 403
    assert resp.json() == DENIED
    assert _tenant_tokens == []


def test_legacy_admin_token_keeps_full_access(_tenant_tokens: list[str]) -> None:
    assert _call("POST", "/research", json=BODY, headers=_auth(LEGACY)).status_code == 200
    assert _call("GET", SESSION, headers=_auth(LEGACY)).status_code == 200


# --- control API wiring ----------------------------------------------------------------------


@pytest.fixture()
def control(tmp_path: Path) -> TestClient:
    from deep_research.control.api import build_control_app
    from deep_research.control.service import DeepResearchControl
    from deep_research.core.config import Settings

    ctl = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path)
    app = build_control_app(ctl.manager, ctl.secrets, admin_token=LEGACY, title="deep-research")
    return TestClient(app, raise_server_exceptions=False)


def _first_key_name(client: TestClient) -> str:
    keys = client.get("/control/keys", headers=_auth(LEGACY)).json()["keys"]
    names = list(keys) if isinstance(keys, dict) else [k["name"] for k in keys]
    assert names, "expected at least one configurable key name"
    return str(names[0])


@pytest.mark.parametrize("token", ["viewer-token-000000001", "researcher-token-00001"])
def test_below_admin_cannot_change_keys_or_settings(control: TestClient, token: str) -> None:
    name = _first_key_name(control)
    before = control.get("/control/settings", headers=_auth(LEGACY)).json()
    keys_before = control.get("/control/keys", headers=_auth(LEGACY)).json()["keys"]
    put_key = control.put(f"/control/keys/{name}", json={"value": "x" * 24}, headers=_auth(token))
    put_settings = control.put("/control/settings", json={"approval_mode": not before["approval_mode"]},
                               headers=_auth(token))
    for resp in (put_key, put_settings):
        assert resp.status_code == 403
        assert resp.json() == DENIED
    assert control.get("/control/settings", headers=_auth(LEGACY)).json() == before
    assert control.get("/control/keys", headers=_auth(LEGACY)).json()["keys"] == keys_before


@pytest.mark.parametrize("token", ["admin-token-0000000001", "owner-token-0000000001", LEGACY])
def test_admin_owner_and_legacy_token_can_change_settings(control: TestClient, token: str) -> None:
    resp = control.put("/control/settings", json={"approval_mode": True}, headers=_auth(token))
    assert resp.status_code == 200
    assert resp.json()["approval_mode"] is True


def test_admin_can_set_and_clear_a_key(control: TestClient) -> None:
    name = _first_key_name(control)
    token = "admin-token-0000000001"
    assert control.put(f"/control/keys/{name}", json={"value": "k" * 24}, headers=_auth(token)).status_code == 200
    assert control.put(f"/control/keys/{name}", json={"value": ""}, headers=_auth(token)).status_code == 200


def test_tenant_token_without_membership_is_denied_on_control(control: TestClient,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", lambda *a, **k: None)
    resp = control.put("/control/settings", json={"approval_mode": True}, headers=_auth("admin-token-0000000001"))
    assert resp.status_code == 403
    assert resp.json() == DENIED


def test_membership_lookup_failure_fails_closed_without_leaking(control: TestClient,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("postgresql://secret@db/never-echo")

    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", boom)
    resp = control.put("/control/settings", json={"approval_mode": True}, headers=_auth("admin-token-0000000001"))
    assert resp.status_code == 403
    assert resp.json() == DENIED
    assert "secret" not in resp.text


# --- Step 2b: GET /control/keys and GET /control/settings are Admin-only for tenant tokens ----------


@pytest.mark.parametrize("token", ["viewer-token-000000001", "researcher-token-00001"])
@pytest.mark.parametrize("path", ["/control/keys", "/control/settings"])
def test_below_admin_cannot_read_keys_or_settings(control: TestClient, token: str, path: str) -> None:
    resp = control.get(path, headers=_auth(token))
    assert resp.status_code == 403
    assert resp.json() == DENIED
    assert "keys" not in resp.json() and "approval_mode" not in resp.json()


@pytest.mark.parametrize("token", ["admin-token-0000000001", "owner-token-0000000001", LEGACY])
@pytest.mark.parametrize("path", ["/control/keys", "/control/settings"])
def test_admin_owner_and_legacy_can_read_keys_and_settings(control: TestClient, token: str, path: str) -> None:
    assert control.get(path, headers=_auth(token)).status_code == 200


def test_reading_keys_never_returns_raw_values(control: TestClient) -> None:
    name = _first_key_name(control)
    secret = "sk-test-" + "z" * 24
    assert control.put(f"/control/keys/{name}", json={"value": secret}, headers=_auth(LEGACY)).status_code == 200
    body = control.get("/control/keys", headers=_auth("admin-token-0000000001")).text
    assert secret not in body
