"""ADR-FV-01/02/03/05: control-plane object ownership and tenant binding.

The control API used to accept a tenant-bound token while installing no tenant
context, so ``run_id`` alone controlled pause/resume/stop/cancel/retry and
unpermissioned read routes could enumerate every tenant's runs. These tests
exercise the real FastAPI app with stubbed membership and an in-memory manager.
"""

from __future__ import annotations

import json
import warnings
from typing import Any

import pytest

from deep_research.security import api_tokens
from deep_research.tenancy.models import Role

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

LEGACY = "l" * 32
ADMIN_SCOPE = api_tokens.SCOPE_ADMIN
T1_RES = "t1-researcher-token-0001"
T1_VIEW = "t1-viewer-token-000001"
T1_ADMIN = "t1-admin-token-0000001"
T2_RES = "t2-researcher-token-0001"
# Tenant-bound token whose user has no active membership -> no role -> no research.read.
T1_NONE = "t1-nomember-token-000001"
TOKENS = {t: [ADMIN_SCOPE] for t in (T1_RES, T1_VIEW, T1_ADMIN, T2_RES, T1_NONE)}
IDENTITIES = {
    T1_RES: {"tenant_id": "t1", "user_id": "u-researcher"},
    T1_VIEW: {"tenant_id": "t1", "user_id": "u-viewer"},
    T1_ADMIN: {"tenant_id": "t1", "user_id": "u-admin"},
    T2_RES: {"tenant_id": "t2", "user_id": "u-t2-researcher"},
    T1_NONE: {"tenant_id": "t1", "user_id": "u-none"},
}
ROLES = {
    "u-researcher": Role.RESEARCHER,
    "u-viewer": Role.VIEWER,
    "u-admin": Role.ADMIN,
    "u-t2-researcher": Role.RESEARCHER,
}
DENIED = {"detail": "permission denied"}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class _Run:
    def __init__(self, run_id: str, tenant_id: str, owner: str) -> None:
        self.run_id, self.tenant_id, self.owner_user_id = run_id, tenant_id, owner
        self.status = "paused"
        self.logs: list[dict[str, Any]] = []
        self.steps: list[Any] = []
        self.result: dict[str, Any] = {"report": {"title": "T", "content": "body", "citations": []}}

    def resume(self) -> None:  # noqa: D102 - test stub
        self.status = "resumed"

    def pause(self) -> None:  # noqa: D102 - test stub
        self.status = "paused"

    def stop(self) -> None:  # noqa: D102 - test stub
        self.status = "stopped"

    def cancel(self) -> None:  # noqa: D102 - test stub
        self.status = "canceled"

    def to_dict(self, *, include_steps: bool = True) -> dict[str, Any]:
        return {"run_id": self.run_id, "status": self.status, "steps": list(self.steps), "result": self.result}


class _Manager:
    def __init__(self) -> None:
        self.runs = {
            "own": _Run("own", "t1", "u-researcher"),
            "other-user": _Run("other-user", "t1", "u-other"),
            "other-tenant": _Run("other-tenant", "t2", "u-t2-researcher"),
        }
        self.settings = type("S", (), {"load": lambda self: {"approval_mode": False, "auto_approve_low_risk": False}})()
        self.audit = type("A", (), {"record": lambda self, event: None})()

    def get(self, run_id: str) -> _Run:
        return self.runs[run_id]

    def list(self) -> list[_Run]:
        return list(self.runs.values())

    def create(self, params: dict[str, Any], *, approval_mode: bool | None = None) -> _Run:
        run = _Run("created", "unset", "unset")
        self.runs["created"] = run
        return run

    def retry(self, run_id: str, step_id: str, *, by: str, inputs: dict[str, Any] | None) -> Any:
        return {}


@pytest.fixture()
def control(monkeypatch: pytest.MonkeyPatch):
    from deep_research.control.api import build_control_app

    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, json.dumps(TOKENS))
    monkeypatch.setenv(api_tokens.TENANT_IDENTITIES_ENV, json.dumps(IDENTITIES))
    # SEC-03: tenant tokens configured -> legacy refused unless explicitly allowed.
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())
    monkeypatch.setattr(
        "deep_research.tenancy.api.resolve_membership",
        lambda engine, *, tenant_id, user_id: ROLES.get(user_id) if tenant_id == "t1" else Role.RESEARCHER,
    )
    manager = _Manager()
    app = build_control_app(manager, type("Secrets", (), {"masked": lambda self: {}})(), admin_token=LEGACY, title="t")
    return TestClient(app, raise_server_exceptions=False), manager


def _ids(resp: Any) -> list[str]:
    return [run["run_id"] for run in resp.json()]


def test_owner_can_resume_own_run(control: tuple[TestClient, _Manager]) -> None:
    client, manager = control
    resp = client.post("/control/runs/own/resume", headers=_auth(T1_RES))
    assert resp.status_code == 200
    assert manager.runs["own"].status == "resumed"


def test_same_tenant_admin_can_resume_other_users_run(control: tuple[TestClient, _Manager]) -> None:
    client, manager = control
    assert client.post("/control/runs/other-user/resume", headers=_auth(T1_ADMIN)).status_code == 200
    assert manager.runs["other-user"].status == "resumed"


@pytest.mark.parametrize(
    "token,run_id",
    [
        (T1_RES, "other-user"),  # different user, same tenant
        (T2_RES, "own"),  # different tenant
    ],
)
def test_foreign_run_mutation_is_404_without_disclosure(control: tuple[TestClient, _Manager], token: str, run_id: str) -> None:
    client, _ = control
    for action in ("resume", "pause", "stop", "cancel"):
        resp = client.post(f"/control/runs/{run_id}/{action}", headers=_auth(token))
        assert resp.status_code == 404
        assert run_id not in resp.text


def test_list_runs_is_tenant_and_user_scoped(control: tuple[TestClient, _Manager]) -> None:
    client, _ = control
    assert _ids(client.get("/control/runs", headers=_auth(T1_RES))) == ["own"]
    assert set(_ids(client.get("/control/runs", headers=_auth(T1_ADMIN)))) == {"own", "other-user"}
    assert _ids(client.get("/control/runs", headers=_auth(T2_RES))) == ["other-tenant"]


def test_viewer_can_read_but_cannot_mutate(control: tuple[TestClient, _Manager]) -> None:
    client, manager = control
    assert client.get("/control/runs", headers=_auth(T1_VIEW)).status_code == 200
    resp = client.post("/control/runs/own/resume", headers=_auth(T1_VIEW))
    assert resp.status_code == 403 and resp.json() == DENIED
    assert manager.runs["own"].status == "paused"


def test_legacy_admin_token_keeps_single_operator_access(control: tuple[TestClient, _Manager]) -> None:
    client, manager = control
    assert client.post("/control/runs/other-tenant/resume", headers=_auth(LEGACY)).status_code == 200
    assert manager.runs["other-tenant"].status == "resumed"
    assert len(_ids(client.get("/control/runs", headers=_auth(LEGACY)))) == 3


def test_create_stamps_owner_from_verified_context_not_client(control: tuple[TestClient, _Manager]) -> None:
    client, manager = control
    resp = client.post("/control/runs", json={"params": {"objective": "x"}}, headers=_auth(T1_RES))
    assert resp.status_code == 201
    run = manager.runs["created"]
    assert run.tenant_id == "t1" and run.owner_user_id == "u-researcher"


def test_authorized_user_can_read_steps(control: tuple[TestClient, _Manager]) -> None:
    client, manager = control
    step = type("Step", (), {"to_dict": lambda self: {"step_id": "s1", "state": "succeeded"}})()
    manager.runs["own"].steps = [step]
    resp = client.get("/control/runs/own/steps", headers=_auth(T1_RES))
    assert resp.status_code == 200
    assert resp.json() == [{"step_id": "s1", "state": "succeeded"}]


def test_user_without_research_read_is_denied_on_steps(control: tuple[TestClient, _Manager]) -> None:
    client, _ = control
    resp = client.get("/control/runs/own/steps", headers=_auth(T1_NONE))
    assert resp.status_code == 403 and resp.json() == DENIED
    # The same guard applies to the other read routes.
    for path in ("/control/runs", "/control/runs/own", "/control/runs/own/export?format=json"):
        assert client.get(path, headers=_auth(T1_NONE)).status_code == 403


@pytest.mark.parametrize("path", ["/control/runs/other-user/steps", "/control/runs/other-tenant/steps"])
def test_foreign_run_steps_are_undisclosed(control: tuple[TestClient, _Manager], path: str) -> None:
    client, _ = control
    run_id = path.split("/")[3]
    resp = client.get(path, headers=_auth(T1_RES))
    assert resp.status_code == 404
    assert run_id not in resp.text


def test_legacy_operator_token_retains_steps_access(control: tuple[TestClient, _Manager]) -> None:
    client, _ = control
    assert client.get("/control/runs/other-tenant/steps", headers=_auth(LEGACY)).status_code == 200


def test_list_get_export_behavior_remains_unchanged(control: tuple[TestClient, _Manager]) -> None:
    client, _ = control
    assert _ids(client.get("/control/runs", headers=_auth(T1_RES))) == ["own"]
    assert client.get("/control/runs/own", headers=_auth(T1_RES)).status_code == 200
    export = client.get("/control/runs/own/export?format=json", headers=_auth(T1_RES))
    assert export.status_code == 200 and export.json()["title"] == "T"
    assert client.get("/control/runs/other-tenant/export?format=json", headers=_auth(T1_RES)).status_code == 404


def test_artifact_store_receives_tenant_id(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.control.api import build_control_app

    seen: list[str | None] = []
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, json.dumps(TOKENS))
    monkeypatch.setenv(api_tokens.TENANT_IDENTITIES_ENV, json.dumps(IDENTITIES))
    # SEC-03: tenant tokens configured -> legacy refused unless explicitly allowed.
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())
    monkeypatch.setattr(
        "deep_research.tenancy.api.resolve_membership",
        lambda engine, *, tenant_id, user_id: ROLES.get(user_id),
    )
    monkeypatch.setattr(
        "deep_research.scale.storage.build_artifact_store",
        lambda *, tenant_id: seen.append(tenant_id) or type("Store", (), {"list": lambda self, prefix="": []})(),
    )
    manager = _Manager()
    app = build_control_app(manager, type("Secrets", (), {"masked": lambda self: {}})(), admin_token=LEGACY, title="t")
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/control/artifacts", headers=_auth(T1_ADMIN)).status_code == 200
    assert client.get("/control/artifacts", headers=_auth(LEGACY)).status_code == 200
    assert seen == ["t1", None]


# ---- Group A D-1 / D-2 regression tests -------------------------------------------------------


def _artifact_client(monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]] | None = None):
    from deep_research.control.api import build_control_app

    saved: list[str] = []
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, json.dumps(TOKENS))
    monkeypatch.setenv(api_tokens.TENANT_IDENTITIES_ENV, json.dumps(IDENTITIES))
    # SEC-03: tenant tokens configured -> legacy refused unless explicitly allowed.
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())
    monkeypatch.setattr(
        "deep_research.tenancy.api.resolve_membership",
        lambda engine, *, tenant_id, user_id: ROLES.get(user_id) if tenant_id == "t1" else Role.RESEARCHER,
    )
    monkeypatch.setattr("deep_research.scale.storage.build_artifact_store", lambda *, tenant_id: object())
    monkeypatch.setattr(
        "deep_research.scale.storage.save_export",
        lambda store, run_id, report, fmt: saved.append(run_id) or {"key": f"runs/{run_id}/r.{fmt}", "store": "spy"},
    )
    manager = _Manager()
    log = list(events or [])
    manager.audit = type(
        "A",
        (),
        {  # type: ignore[assignment]
            "record": lambda self, event: None,
            "tail": lambda self, limit=200, run_id=None: [e for e in log if not run_id or e.get("run_id") == run_id][:limit],
        },
    )()
    app = build_control_app(manager, type("Secrets", (), {"masked": lambda self: {}})(), admin_token=LEGACY, title="t")
    return TestClient(app, raise_server_exceptions=False), saved


@pytest.mark.parametrize("body", [{}, {"report": {"title": "X", "content": "c", "citations": []}}])
def test_tenant_admin_cannot_save_artifact_for_foreign_run(monkeypatch: pytest.MonkeyPatch, body: dict[str, Any]) -> None:
    client, saved = _artifact_client(monkeypatch)
    resp = client.post("/control/runs/other-tenant/artifacts?format=md", json=body, headers=_auth(T1_ADMIN))
    assert resp.status_code == 404
    assert "other-tenant" not in resp.text
    assert saved == []  # nothing written


def test_tenant_admin_saves_artifact_for_own_tenant_run(monkeypatch: pytest.MonkeyPatch) -> None:
    client, saved = _artifact_client(monkeypatch)
    assert client.post("/control/runs/own/artifacts?format=md", json={}, headers=_auth(T1_ADMIN)).status_code == 201
    assert saved == ["own"]


def test_legacy_artifact_save_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    client, saved = _artifact_client(monkeypatch)
    assert client.post("/control/runs/other-tenant/artifacts?format=md", json={}, headers=_auth(LEGACY)).status_code == 201
    body = {"report": {"title": "D", "content": "c", "citations": []}}
    assert client.post("/control/runs/dashboard-only/artifacts?format=md", json=body, headers=_auth(LEGACY)).status_code == 201
    assert saved == ["other-tenant", "dashboard-only"]


_EVENTS = [
    {"event": "step_decision", "run_id": "own", "step_id": "a"},
    {"event": "step_decision", "run_id": "other-user", "step_id": "b"},
    {"event": "step_decision", "run_id": "other-tenant", "step_id": "c"},
    {"event": "settings_changed", "tenant_id": "t1"},
    {"event": "settings_changed", "tenant_id": "t2"},
    {"event": "key_changed", "name": "legacy-global"},
    {"event": "artifact_saved", "run_id": "gone", "tenant_id": "t2"},
]


def test_tenant_admin_approvals_foreign_run_is_404(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _artifact_client(monkeypatch, _EVENTS)
    resp = client.get("/control/approvals?run_id=other-tenant", headers=_auth(T1_ADMIN))
    assert resp.status_code == 404 and "other-tenant" not in resp.text
    assert client.get("/control/approvals?run_id=missing", headers=_auth(T1_ADMIN)).status_code == 404
    own = client.get("/control/approvals?run_id=own", headers=_auth(T1_ADMIN))
    assert own.status_code == 200 and [e["step_id"] for e in own.json()] == ["a"]


def test_tenant_admin_approvals_and_audit_are_tenant_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _artifact_client(monkeypatch, _EVENTS)
    approvals = client.get("/control/approvals", headers=_auth(T1_ADMIN))
    assert approvals.status_code == 200
    assert [e["step_id"] for e in approvals.json()] == ["a", "b"]
    audit = client.get("/control/audit", headers=_auth(T1_ADMIN))
    assert audit.status_code == 200
    seen = audit.json()
    assert [e.get("run_id") or e.get("tenant_id") for e in seen] == ["own", "other-user", "t1"]
    assert "other-tenant" not in audit.text and "t2" not in audit.text and "legacy-global" not in audit.text


def test_legacy_approvals_and_audit_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _artifact_client(monkeypatch, _EVENTS)
    assert len(client.get("/control/audit", headers=_auth(LEGACY)).json()) == len(_EVENTS)
    assert len(client.get("/control/approvals", headers=_auth(LEGACY)).json()) == 3
    missing = client.get("/control/approvals?run_id=missing", headers=_auth(LEGACY))
    assert missing.status_code == 200 and missing.json() == []


def test_audit_log_stamps_bound_tenant(tmp_path: Any) -> None:
    from deep_research.control.runtime import AuditLog
    from deep_research.tenancy.context import TenantContext, bind_tenant_context, reset_tenant_context

    log = AuditLog(tmp_path / "audit.jsonl")
    log.record({"event": "unbound"})
    binding = bind_tenant_context(TenantContext(tenant_id="t9", user_id="u", role=Role.ADMIN))
    try:
        log.record({"event": "bound"})
    finally:
        reset_tenant_context(binding)
    bound, unbound = log.tail(10)
    assert bound["tenant_id"] == "t9" and "tenant_id" not in unbound
