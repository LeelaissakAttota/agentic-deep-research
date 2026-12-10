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
from tests.unit.test_p1_control_hardening import seed_stored_run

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
    # SEC-03: tenant tokens are configured, so the legacy token is refused by
    # default (fail closed). This suite explicitly opts in to keep exercising
    # the legacy full-access path in the RBAC matrix.
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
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


# --- D2: control-plane route role matrix (tenant-bound tokens) --------------------------------
#
# RESEARCHER-level (D2 run mutations): POST /control/runs, pause/resume/stop,
# approve/reject. ADMIN-level (D2): logs, approvals, audit, artifacts, shares.
# The legacy single admin token (DEEP_RESEARCH_CONTROL_TOKEN) keeps the old
# bearer-scope path: every allow case below still succeeds for it.

RID = "run-abc123"
SID = "step-xyz"
SHARE_REPORT: dict[str, Any] = {"title": "T", "content": "# T\n\nbody", "citations": []}


def _denied_without_ids(resp: httpx.Response, *ids: str) -> None:
    assert resp.status_code == 403
    assert resp.json() == DENIED
    for value in ids:
        assert value not in resp.text


class _StubRun:
    def to_dict(self) -> dict[str, Any]:
        return {"run_id": "stub", "status": "created"}


@pytest.fixture()
def stub_create(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid starting a real background run when testing the POST /control/runs guard."""
    from deep_research.control.runtime import RunManager

    monkeypatch.setattr(RunManager, "create", lambda self, params, approval_mode=None: _StubRun())


class _FakeArtifactStore:
    def __init__(self) -> None:
        self._items = {"runs/r1/a.md": b"# hi"}

    def list(self, prefix: str = "") -> list[dict[str, Any]]:
        return [{"key": key, "size": len(value)} for key, value in self._items.items() if key.startswith(prefix)]

    def get(self, key: str) -> bytes:
        if key not in self._items:
            raise KeyError(key)
        return self._items[key]


@pytest.fixture()
def control_full(tmp_path: Path) -> TestClient:
    """Control app with a share store and a deterministic artifact store."""
    from deep_research.assistant.store import AssistantStore
    from deep_research.control.api import build_control_app
    from deep_research.control.service import DeepResearchControl
    from deep_research.core.config import Settings

    ctl = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path,
                             assistant_db=tmp_path / "assistant.db")
    app = build_control_app(ctl.manager, ctl.secrets, admin_token=LEGACY, title="t",
                           assistant=AssistantStore(ctl.assistant_db), artifacts=_FakeArtifactStore())
    # SEC-07: share tests now need an owned run with a server-stored report.
    seed_stored_run(ctl, SHARE_REPORT, "r1", tenant_id="t1", owner_user_id="u-admin")
    return TestClient(app, raise_server_exceptions=False)


# D2 run mutations: RESEARCHER-level. A missing run yields 404 after the guard,
# which proves the role check passed (a 403 would mean the guard denied).
RUN_MUTATIONS = [
    ("POST", "/control/runs/{rid}/pause", {}),
    ("POST", "/control/runs/{rid}/resume", {}),
    ("POST", "/control/runs/{rid}/stop", {}),
    ("POST", "/control/runs/{rid}/steps/{sid}/approve", {"json": {}}),
    ("POST", "/control/runs/{rid}/steps/{sid}/reject", {"json": {}}),
    ("POST", "/control/runs/{rid}/cancel", {}),
    ("POST", "/control/runs/{rid}/steps/{sid}/retry", {"json": {}}),
]

# D2 admin-level reads/writes. Expected post-guard status for a valid admin token.
ADMIN_ROUTES = [
    ("GET", "/control/runs/{rid}/logs", {}, 404),
    ("GET", "/control/runs/{rid}/logs/stream?max_seconds=0.1", {}, 404),
    ("GET", "/control/approvals", {}, 200),
    ("GET", "/control/audit", {}, 200),
    ("POST", "/control/runs/{rid}/artifacts", {"json": {}}, 404),
    ("GET", "/control/artifacts", {}, 200),
    ("GET", "/control/artifacts/runs/r1/a.md", {}, 200),
]


@pytest.mark.parametrize("method,path,kwargs", RUN_MUTATIONS)
def test_viewer_cannot_run_run_mutations(control: TestClient, method: str, path: str, kwargs: dict[str, Any]) -> None:
    resp = control.request(method, path.format(rid=RID, sid=SID), headers=_auth("viewer-token-000000001"), **kwargs)
    _denied_without_ids(resp, RID, SID)


@pytest.mark.parametrize("method,path,kwargs", RUN_MUTATIONS)
@pytest.mark.parametrize("token", ["researcher-token-00001", "admin-token-0000000001",
                                 "owner-token-0000000001", LEGACY])
def test_researcher_and_above_can_run_mutations(control: TestClient, method: str, path: str, token: str,
                                               kwargs: dict[str, Any]) -> None:
    resp = control.request(method, path.format(rid=RID, sid=SID), headers=_auth(token), **kwargs)
    assert resp.status_code == 404  # guard passed, then run not found


@pytest.mark.parametrize("token,expected", [
    ("viewer-token-000000001", 403),
    ("researcher-token-00001", 201),
    ("admin-token-0000000001", 201),
    ("owner-token-0000000001", 201),
    (LEGACY, 201),
])
def test_create_run_role_matrix(control: TestClient, stub_create: None, token: str, expected: int) -> None:
    resp = control.post("/control/runs", json={}, headers=_auth(token))
    assert resp.status_code == expected
    if expected == 403:
        assert resp.json() == DENIED


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ROUTES)
@pytest.mark.parametrize("token", ["viewer-token-000000001", "researcher-token-00001"])
def test_below_admin_cannot_use_admin_routes(control_full: TestClient, method: str, path: str, kwargs: dict[str, Any],
                                            expected: int, token: str) -> None:
    resp = control_full.request(method, path.format(rid=RID, sid=SID), headers=_auth(token), **kwargs)
    _denied_without_ids(resp, RID)


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ROUTES)
@pytest.mark.parametrize("token", ["admin-token-0000000001", "owner-token-0000000001", LEGACY])
def test_admin_and_legacy_can_use_admin_routes(control_full: TestClient, method: str, path: str, kwargs: dict[str, Any],
                                              expected: int, token: str) -> None:
    resp = control_full.request(method, path.format(rid=RID, sid=SID), headers=_auth(token), **kwargs)
    assert resp.status_code == expected


def test_admin_can_create_list_and_revoke_shares(control_full: TestClient) -> None:
    admin = _auth("admin-token-0000000001")
    created = control_full.post("/control/runs/r1/shares", json={"report": SHARE_REPORT}, headers=admin)
    assert created.status_code == 201
    share_id = created.json()["id"]
    # The public share view is intentionally NOT admin-guarded: it works by token.
    token = created.json()["legacy_path"].split("token=")[1]
    assert control_full.get(f"/share/{share_id}?token={token}").status_code == 200
    listed = control_full.get("/control/shares", headers=admin)
    assert listed.status_code == 200 and [s["id"] for s in listed.json()] == [share_id]
    revoked = control_full.post(f"/control/shares/{share_id}/revoke", headers=admin)
    assert revoked.status_code == 200 and revoked.json()["active"] is False


@pytest.mark.parametrize("method,path,kwargs", [
    ("POST", "/control/runs/{rid}/shares", {"json": {"report": SHARE_REPORT}}),
    ("GET", "/control/shares", {}),
    ("POST", "/control/shares/{sid}/revoke", {}),
])
@pytest.mark.parametrize("token", ["viewer-token-000000001", "researcher-token-00001"])
def test_below_admin_cannot_manage_shares(control_full: TestClient, method: str, path: str, token: str,
                                          kwargs: dict[str, Any]) -> None:
    resp = control_full.request(method, path.format(rid=RID, sid="share-1"), headers=_auth(token), **kwargs)
    _denied_without_ids(resp, RID)


@pytest.mark.parametrize("token", ["admin-token-0000000001", LEGACY])
def test_admin_and_legacy_can_create_share(control_full: TestClient, token: str) -> None:
    resp = control_full.post("/control/runs/r1/shares", json={"report": SHARE_REPORT}, headers=_auth(token))
    assert resp.status_code == 201
