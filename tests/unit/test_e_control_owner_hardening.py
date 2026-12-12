"""Prompt E: fail-closed owner/admin role enforcement on every control endpoint.

For every ADMIN-tier control route this module proves:
  * a lower role (VIEWER / RESEARCHER) is refused with the generic 403 body,
  * an OWNER is allowed through the role guard,
  * a missing or invalid token is refused (401), and
  * denials never echo secrets or resource ids.

It also walks the live FastAPI route table so a future admin route that forgets
its guard is caught automatically. Everything is offline: membership lookups,
the artifact store and the schedule store are stubbed; no database is touched.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL
from deep_research.assistant.store import AssistantStore
from deep_research.control.api import build_control_app
from deep_research.control.clips import ClipStore
from deep_research.control.schedules_store import InMemoryScheduleStore
from deep_research.control.secrets_store import SecretStore
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings
from deep_research.scale.storage import LocalArtifactStore
from deep_research.security import api_tokens
from deep_research.tenancy.models import Role

LEGACY = "e-legacy-token-000001"
TOKENS: dict[str, tuple[str, str, Role]] = {
    "e-owner-token-0000001": ("t1", "u-owner", Role.OWNER),
    "e-admin-token-0000001": ("t1", "u-admin", Role.ADMIN),
    "e-researcher-token-0001": ("t1", "u-researcher", Role.RESEARCHER),
    "e-viewer-token-0000001": ("t1", "u-viewer", Role.VIEWER),
    "e-foreign-owner-token-1": ("t2", "u-foreign-owner", Role.OWNER),
}
OWNER = "e-owner-token-0000001"
ADMIN = "e-admin-token-0000001"
RESEARCHER = "e-researcher-token-0001"
VIEWER = "e-viewer-token-0000001"
ALL_SCOPES = list(api_tokens.ALL_SCOPES)
DENIED = {"detail": PERMISSION_DENIED_DETAIL}
SENTINEL_SECRET = "postgresql://user:sent1nel-secret@db.internal/never-echo"

REPORT: dict[str, Any] = {
    "title": "Hardening fixture",
    "content": "# Hardening fixture\n\nA stored report used for share/export routes.",
    "citations": [],
}
KEY_NAME = "OPENROUTER_API_KEY"
SCHEDULE_BODY = {"name": "E daily", "query": "gold prices", "frequency": "daily", "minute": 0, "hour": 8}

#: Every ADMIN-tier endpoint: (method, path, request kwargs, status when authorized).
#: ``404`` means the role guard passed and the handler then found no such object;
#: the important assertion is that an authorized OWNER never receives 401/403.
ADMIN_ENDPOINTS: list[tuple[str, str, dict[str, Any], int]] = [
    ("GET", "/control/settings", {}, 200),
    ("PUT", "/control/settings", {"json": {"approval_mode": True}}, 200),
    ("GET", "/control/keys", {}, 200),
    ("PUT", f"/control/keys/{KEY_NAME}", {"json": {"value": "e2e-value-000001"}}, 200),
    ("GET", "/control/runs/r1/logs", {}, 200),
    ("GET", "/control/runs/r1/logs/stream?max_seconds=0.1", {}, 200),
    ("GET", "/control/approvals", {}, 200),
    ("GET", "/control/audit", {}, 200),
    ("POST", "/control/clips", {"json": {"url": "https://example.org/a", "title": "A", "selection": "q"}}, 201),
    ("GET", "/control/clips", {}, 200),
    ("POST", "/control/runs/r1/artifacts", {"json": {}}, 201),
    ("GET", "/control/artifacts", {}, 200),
    ("GET", "/control/artifacts/runs/r1/absent.md", {}, 404),
    ("POST", "/control/runs/r1/shares", {"json": {}}, 201),
    ("GET", "/control/shares", {}, 200),
    ("POST", "/control/shares/absent/revoke", {}, 404),
    ("POST", "/control/schedules", {"json": SCHEDULE_BODY}, 201),
    ("PATCH", "/control/schedules/absent", {"json": {"enabled": False}}, 404),
    ("DELETE", "/control/schedules/absent", {}, 404),
    ("POST", "/control/schedules/absent/run-now", {}, 404),
]

#: Endpoints whose result is scoped to a run: a foreign-tenant OWNER must not see it.
RUN_SCOPED_ADMIN_ENDPOINTS = [
    ("GET", "/control/runs/r1/logs", {}),
    ("GET", "/control/runs/r1/logs/stream?max_seconds=0.1", {}),
    ("POST", "/control/runs/r1/artifacts", {"json": {}}),
    ("POST", "/control/runs/r1/shares", {"json": {}}),
]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_run(control: DeepResearchControl) -> None:
    run = control.manager._runs.get("r1")
    if run is None:
        from deep_research.control.runtime import ControlRun

        run = ControlRun(
            "r1",
            {},
            settings=control.manager.settings.load(),
            audit=control.manager.audit,
        )
        control.manager._runs["r1"] = run
    run.tenant_id = "t1"
    run.owner_user_id = "u-admin"
    run.finish(result={"status": "completed", "report": REPORT})


@pytest.fixture()
def admin_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, json.dumps({t: ALL_SCOPES for t in TOKENS}))
    monkeypatch.setenv(
        api_tokens.TENANT_IDENTITIES_ENV,
        json.dumps({t: {"tenant_id": tenant, "user_id": user} for t, (tenant, user, _) in TOKENS.items()}),
    )
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())

    def fake_membership(_engine: Any, *, tenant_id: str, user_id: str) -> Role | None:
        expected = next(((tenant, role) for tenant, user, role in TOKENS.values() if user == user_id), None)
        return expected[1] if expected and expected[0] == tenant_id else None

    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", fake_membership)

    control = DeepResearchControl(
        Settings(research_mode="offline"),
        config_dir=tmp_path / "cfg",
        assistant_db=tmp_path / "data" / "assistant.db",
    )
    _seed_run(control)
    app = build_control_app(
        control.manager,
        SecretStore(tmp_path / "cfg" / "secrets.json", (KEY_NAME,)),
        admin_token=LEGACY,
        title="e-owner-hardening",
        assistant=AssistantStore(tmp_path / "data" / "assistant.db"),
        clips=ClipStore(tmp_path / "cfg" / "clips.jsonl"),
        artifacts=LocalArtifactStore(tmp_path / "artifacts"),
        schedules=InMemoryScheduleStore(),
    )
    yield TestClient(app, client=("127.0.0.1", 1234), raise_server_exceptions=False)


# --- 1. Lower roles are refused on every admin endpoint ---------------------------------------


@pytest.mark.parametrize("token", [VIEWER, RESEARCHER])
@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ENDPOINTS)
def test_lower_role_refused_on_every_admin_endpoint(
    admin_client: TestClient, token: str, method: str, path: str, kwargs: dict[str, Any], expected: int
) -> None:
    resp = admin_client.request(method, path, headers=_auth(token), **kwargs)
    assert resp.status_code == 403, resp.text
    assert resp.json() == DENIED
    # No resource id or secret may be echoed back on a denial.
    assert "r1" not in resp.text
    assert SENTINEL_SECRET not in resp.text


# --- 2. OWNER is allowed on every admin endpoint ----------------------------------------------


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ENDPOINTS)
def test_owner_allowed_on_every_admin_endpoint(
    admin_client: TestClient, method: str, path: str, kwargs: dict[str, Any], expected: int
) -> None:
    resp = admin_client.request(method, path, headers=_auth(OWNER), **kwargs)
    assert resp.status_code == expected, (path, resp.status_code, resp.text)
    assert resp.status_code not in (401, 403)


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ENDPOINTS)
def test_admin_allowed_on_every_admin_endpoint(
    admin_client: TestClient, method: str, path: str, kwargs: dict[str, Any], expected: int
) -> None:
    resp = admin_client.request(method, path, headers=_auth(ADMIN), **kwargs)
    assert resp.status_code == expected, (path, resp.status_code, resp.text)
    assert resp.status_code not in (401, 403)


# --- 3. Missing / invalid tokens are refused on every admin endpoint --------------------------


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ENDPOINTS)
def test_no_token_refused_on_every_admin_endpoint(
    admin_client: TestClient, method: str, path: str, kwargs: dict[str, Any], expected: int
) -> None:
    resp = admin_client.request(method, path, **kwargs)
    assert resp.status_code == 401, (path, resp.status_code, resp.text)
    assert resp.json() == {"detail": api_tokens.AUTH_DETAIL}
    assert SENTINEL_SECRET not in resp.text


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ENDPOINTS)
def test_invalid_token_refused_on_every_admin_endpoint(
    admin_client: TestClient, method: str, path: str, kwargs: dict[str, Any], expected: int
) -> None:
    resp = admin_client.request(method, path, headers=_auth("not-a-configured-token-000"), **kwargs)
    assert resp.status_code == 401, (path, resp.status_code, resp.text)
    assert resp.json() == {"detail": api_tokens.AUTH_DETAIL}


# --- 4. Denials fail closed without leaking driver/secret detail ------------------------------


@pytest.mark.parametrize("method,path,kwargs,expected", ADMIN_ENDPOINTS)
def test_denial_never_leaks_secret_on_membership_failure(
    admin_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    kwargs: dict[str, Any],
    expected: int,
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError(SENTINEL_SECRET)

    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", boom)
    resp = admin_client.request(method, path, headers=_auth(VIEWER), **kwargs)
    assert resp.status_code == 403
    assert resp.json() == DENIED
    assert SENTINEL_SECRET not in resp.text
    assert "sent1nel-secret" not in resp.text


# --- 5. A foreign-tenant OWNER cannot reach run-scoped admin data -----------------------------


@pytest.mark.parametrize("method,path,kwargs", RUN_SCOPED_ADMIN_ENDPOINTS)
def test_foreign_owner_cannot_reach_run_scoped_admin_endpoint(
    admin_client: TestClient, method: str, path: str, kwargs: dict[str, Any]
) -> None:
    resp = admin_client.request(method, path, headers=_auth("e-foreign-owner-token-1"), **kwargs)
    assert resp.status_code == 404, (path, resp.status_code, resp.text)
    assert resp.json() == {"detail": "run not found"}
    assert "r1" not in resp.text


# --- 6. Structural guard: every control route is authenticated -------------------------------


def test_every_control_route_requires_a_token(admin_client: TestClient) -> None:
    """Walk the live route table: no future /control/ route may be anonymous."""
    app = cast(FastAPI, admin_client.app)
    checked = 0
    for route in app.routes:
        path = getattr(route, "path", "")
        if not isinstance(path, str) or not path.startswith("/control/") or path == "/control/health":
            continue
        concrete = (
            path.replace("{run_id}", "r1")
            .replace("{step_id}", "s1")
            .replace("{name}", KEY_NAME)
            .replace("{share_id}", "absent")
            .replace("{schedule_id}", "absent")
            .replace("{key:path}", "runs/r1/absent.md")
        )
        for method in getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}:
            kwargs = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
            resp = admin_client.request(method, concrete, **kwargs)
            assert resp.status_code in (401, 403), (method, path, resp.status_code, resp.text)
            checked += 1
    assert checked >= 30, f"expected the full control route table, checked only {checked}"


def test_unknown_permission_name_is_never_granted() -> None:
    """An owner must not gain access through a typo'd/unknown permission name."""
    from deep_research.tenancy.rbac import check_permission

    assert check_permission(Role.OWNER, "provider.configure") is True
    assert check_permission(Role.OWNER, "provider.configur") is False
    assert check_permission(Role.VIEWER, "provider.configure") is False
    assert check_permission(None, "provider.configure") is False
