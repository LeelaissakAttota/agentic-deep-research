"""P1 control hardening: SEC-04 HITL floor, SEC-07 share ownership, attachment redaction, clips RBAC.

Offline and deterministic: no network, no model, no database writes outside tmp_path.
"""

from __future__ import annotations

import base64
import json
import threading
import time
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL
from deep_research.assistant.store import AssistantStore
from deep_research.control.api import build_control_app
from deep_research.control.clips import ClipStore
from deep_research.control.runtime import AuditLog, ControlRun, DecisionKind, StepState
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings
from deep_research.security import api_tokens
from deep_research.tenancy.models import Role

LEGACY = "p1-legacy-token-00001"
DENIED = {"detail": PERMISSION_DENIED_DETAIL}
ALL_SCOPES = list(api_tokens.ALL_SCOPES)

#: token -> (tenant, user, role). t2-admin has ADMIN rights but is a foreigner to t1.
IDENTITIES: dict[str, tuple[str, str, Role]] = {
    "p1-admin-token-000001": ("t1", "u-admin", Role.ADMIN),
    "p1-researcher-token-0001": ("t1", "u-researcher", Role.RESEARCHER),
    "p1-viewer-token-0000001": ("t1", "u-viewer", Role.VIEWER),
    "p1-foreign-admin-token-01": ("t2", "u-foreign-admin", Role.ADMIN),
}
ADMIN = "p1-admin-token-000001"
RESEARCHER = "p1-researcher-token-0001"
VIEWER = "p1-viewer-token-0000001"
FOREIGN_ADMIN = "p1-foreign-admin-token-01"

STORED_REPORT: dict[str, Any] = {
    "title": "Stored solar report",
    "content": "# Stored solar report\n\nFindings from the run stored on the server.",
    "citations": [],
}
HOSTILE_REPORT: dict[str, Any] = {
    "title": "Hostile client report",
    "content": "# INJECTED-CLIENT-REPORT\n\nThis must never be shared.",
    "citations": [],
}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def seed_stored_run(
    control: DeepResearchControl,
    report: dict[str, Any],
    run_id: str = "r1",
    *,
    tenant_id: str | None = None,
    owner_user_id: str | None = None,
) -> ControlRun:
    """Register a finished run with a stored report, without starting a worker thread."""
    run = ControlRun(
        run_id,
        {},
        settings=control.manager.settings.load(),
        audit=control.manager.audit,
    )
    run.tenant_id = tenant_id
    run.owner_user_id = owner_user_id
    run.finish(result={"status": "completed", "report": report})
    control.manager._runs[run_id] = run
    return run


def _build_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, DeepResearchControl, Any]:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(api_tokens.SCOPED_TOKENS_ENV, json.dumps({token: ALL_SCOPES for token in IDENTITIES}))
    monkeypatch.setenv(api_tokens.TENANT_IDENTITIES_ENV, json.dumps(
        {token: {"tenant_id": tenant, "user_id": user} for token, (tenant, user, _) in IDENTITIES.items()}
    ))
    # SEC-03: tenant/scoped tokens are configured, so the legacy token is
    # refused by default (fail closed). Explicitly opt in so these tests keep
    # exercising the legacy full-access path.
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())

    def fake_membership(_engine: Any, *, tenant_id: str, user_id: str) -> Role | None:
        expected = next(
            ((tenant, role) for tenant, user, role in IDENTITIES.values() if user == user_id), None
        )
        return expected[1] if expected and expected[0] == tenant_id else None

    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", fake_membership)

    control = DeepResearchControl(
        Settings(research_mode="offline"),
        config_dir=tmp_path / "cfg",
        assistant_db=tmp_path / "data" / "assistant.db",
    )
    app = build_control_app(
        control.manager,
        control.secrets,
        admin_token=LEGACY,
        title="p1-control-hardening",
        assistant=AssistantStore(tmp_path / "data" / "assistant.db"),
        clips=ClipStore(tmp_path / "cfg" / "clips.jsonl"),
    )
    return TestClient(app, client=("127.0.0.1", 1234), raise_server_exceptions=False), control, app


@pytest.fixture()
def tenant_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, DeepResearchControl, Any]]:
    monkeypatch.delenv("ADR_HITL_REQUIRED", raising=False)
    yield _build_app(tmp_path, monkeypatch)


# --- SEC-04: global HITL floor ---------------------------------------------------------------


def test_hitl_policy_cannot_be_lowered_on_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_HITL_REQUIRED", "true")
    run = ControlRun(
        "r",
        {},
        settings={"approval_mode": False, "auto_approve_low_risk": True},
        audit=AuditLog(tmp_path / "audit.jsonl"),
        approval_mode=False,  # explicit attempt to disable approval
    )
    assert run.approval_mode is True
    assert run.approval_source == "policy:ADR_HITL_REQUIRED"
    assert run.auto_approve_low_risk is False


def test_hitl_policy_cannot_be_lowered_through_the_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_HITL_REQUIRED", "TRUE")
    client, control, _ = _build_app(tmp_path, monkeypatch)
    resp = client.post(
        "/control/runs",
        json={"params": {"objective": "solar panels"}, "approval_mode": False},
        headers=_auth(LEGACY),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["approval_mode"] is True
    assert body["approval_source"] == "policy:ADR_HITL_REQUIRED"
    assert body["auto_approve_low_risk"] is False
    control.manager.get(body["run_id"]).stop()  # never leave a gated worker running


def test_hitl_default_off_keeps_current_behaviour(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_HITL_REQUIRED", raising=False)
    run = ControlRun(
        "r",
        {},
        settings={"approval_mode": False, "auto_approve_low_risk": True},
        audit=AuditLog(tmp_path / "audit.jsonl"),
        approval_mode=False,
    )
    assert run.approval_mode is False
    assert run.approval_source == "run"


# --- SEC-04: high-risk steps always wait for a human -----------------------------------------


def test_high_risk_step_is_blocked_without_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_HITL_REQUIRED", raising=False)
    run = ControlRun(
        "r",
        {},
        settings={"approval_mode": False, "auto_approve_low_risk": True},
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    box: dict[str, Any] = {}

    def call_gate() -> None:
        box["result"] = run.gate("publish", "publish report", {})

    thread = threading.Thread(target=call_gate, daemon=True)
    thread.start()
    try:
        time.sleep(0.2)
        assert thread.is_alive(), "a high-risk step must not be auto-approved"
        assert run.steps[0].state is StepState.PENDING_APPROVAL
        assert run.steps[0].high_risk is True
        run.approve(run.steps[0].step_id, by="human")
        thread.join(3)
        assert not thread.is_alive()
        assert box["result"][1].approved is True
        assert run.steps[0].decision is DecisionKind.MANUAL
    finally:
        if thread.is_alive():
            run.stop()
            thread.join(3)


def test_unknown_high_risk_step_is_blocked_under_global_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADR_HITL_REQUIRED", "true")
    run = ControlRun(
        "r",
        {},
        settings={"approval_mode": True, "auto_approve_low_risk": True},
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    box: dict[str, Any] = {}
    thread = threading.Thread(target=lambda: box.update(result=run.gate("unknown_destructive", "x", {})), daemon=True)
    thread.start()
    try:
        time.sleep(0.2)
        assert thread.is_alive()
        assert run.steps[0].risk.value == "high"
        run.approve(run.steps[0].step_id, by="human")
        thread.join(3)
        assert not thread.is_alive()
        assert box["result"][1].approved is True
    finally:
        if thread.is_alive():
            run.stop()
            thread.join(3)


# --- SEC-07: share ownership and stored-report-only content ----------------------------------


def test_share_by_non_owner_is_denied(tenant_app: tuple[TestClient, DeepResearchControl, Any]) -> None:
    client, control, _ = tenant_app
    seed_stored_run(control, STORED_REPORT, "r1", tenant_id="t1", owner_user_id="u-admin")

    # A tenant-bound caller below ADMIN fails the role guard with the fixed body.
    for token in (RESEARCHER, VIEWER):
        resp = client.post("/control/runs/r1/shares", json={}, headers=_auth(token))
        assert resp.status_code == 403
        assert resp.json() == DENIED
        assert "r1" not in resp.text

    # An ADMIN from another tenant passes the role guard but fails ownership: 404, no echo.
    foreign = client.post("/control/runs/r1/shares", json={}, headers=_auth(FOREIGN_ADMIN))
    assert foreign.status_code == 404
    assert foreign.json() == {"detail": "run not found"}


def test_share_uses_stored_report_and_ignores_body_content(
    tenant_app: tuple[TestClient, DeepResearchControl, Any],
) -> None:
    client, control, _ = tenant_app
    seed_stored_run(control, STORED_REPORT, "r1")

    created = client.post(
        "/control/runs/r1/shares",
        json={"report": HOSTILE_REPORT, "expires_in_days": 1},
        headers=_auth(LEGACY),
    )
    assert created.status_code == 201
    token = created.json()["legacy_path"].split("token=")[1]
    page = client.get(f"/share/{created.json()['id']}?token={token}")
    assert page.status_code == 200
    assert "Stored solar report" in page.text
    assert "INJECTED-CLIENT-REPORT" not in page.text
    assert "Hostile client report" not in page.text


# --- attachment redaction --------------------------------------------------------------------


def test_to_dict_never_returns_attachment_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_HITL_REQUIRED", raising=False)
    secret = b"ATTACHMENT-SECRET-BYTES" * 20
    data_url = "data:application/pdf;base64," + base64.b64encode(secret).decode("ascii")
    attachment = {"kind": "pdf", "data": data_url, "name": r"C:\Users\leela\private\report.pdf"}
    run = ControlRun(
        "r",
        {"objective": "solar", "attachments": [attachment]},
        settings={"approval_mode": False, "auto_approve_low_risk": False},
        audit=AuditLog(tmp_path / "audit.jsonl"),
    )
    step, _ = run.gate("planning", "plan", {"attachments": [attachment]})
    run.finish(result={"status": "completed", "report": {"content": "ok", "attachments": [attachment]}})

    blob = json.dumps(run.to_dict())
    assert data_url not in blob
    assert base64.b64encode(secret).decode("ascii") not in blob
    assert "ATTACHMENT-SECRET-BYTES" not in blob
    assert "private" not in blob and r"C:\Users\leela" not in blob

    metadata = run.to_dict()["params"]["attachments"][0]
    assert set(metadata) == {"name", "size", "type", "id"}
    assert metadata["name"] == "report.pdf"
    assert metadata["type"] == "pdf"
    assert metadata["size"] > 0
    assert step.to_dict()["inputs"]["attachments"][0]["name"] == "report.pdf"


# --- clips role check ------------------------------------------------------------------------


def test_clips_denied_for_viewer_but_allowed_for_admin(
    tenant_app: tuple[TestClient, DeepResearchControl, Any],
) -> None:
    client, control, app = tenant_app
    body = {"url": "https://example.org/a", "title": "A", "selection": "quote"}

    denied = client.post("/control/clips", json=body, headers=_auth(VIEWER))
    assert denied.status_code == 403
    assert denied.json() == DENIED
    assert client.get("/control/clips", headers=_auth(VIEWER)).status_code == 403

    allowed = client.post("/control/clips", json=body, headers=_auth(ADMIN))
    assert allowed.status_code == 201
    assert client.get("/control/clips", headers=_auth(ADMIN)).json()

    # The loopback restriction is retained: a remote ADMIN is still refused.
    remote = TestClient(app, client=("203.0.113.5", 1234), raise_server_exceptions=False)
    assert remote.post("/control/clips", json=body, headers=_auth(ADMIN)).status_code == 403
    assert control.manager.audit.tail(20)
