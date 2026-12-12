"""Supervised-control API: gates, lifecycle, risk auto-approval, masked keys."""

from __future__ import annotations

import inspect
import json
import os
import stat
import threading
import time
from pathlib import Path
from typing import Any

import warnings

import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # starlette httpx deprecation notice
    from fastapi.testclient import TestClient

from deep_research.control import api as control_api
from deep_research.control.api import build_control_app
from deep_research.control.risk import RiskLevel, classify_step
from deep_research.control.runtime import AuditLog, ControlRun, DecisionKind
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}", "X-Operator": "tester"}


@pytest.fixture()
def ctl(tmp_path: Path) -> tuple[TestClient, DeepResearchControl]:
    control = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path)
    app = build_control_app(control.manager, control.secrets, admin_token=TOKEN, title="deep-research")
    return TestClient(app), control


def _wait(client: TestClient, run_id: str, pred: Any, timeout: float = 10.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = client.get(f"/control/runs/{run_id}", headers=H).json()
        if pred(run):
            return dict(run)
        time.sleep(0.05)
    raise AssertionError(f"timeout: {run}")


def _pending(run: dict[str, Any]) -> bool:
    return bool(run["pending_approvals"])


def _done(run: dict[str, Any]) -> bool:
    return run["status"] in ("completed", "failed", "stopped")


# --- risk classification --------------------------------------------------------


def test_classification_low_and_high() -> None:
    for kind in ("planning", "analysis", "evaluation", "reporting", "fetch", "render_report"):
        assert classify_step(kind) is RiskLevel.LOW
    for kind in ("send_message", "delete", "publish", "spend", "key_change", "modify"):
        assert classify_step(kind) is RiskLevel.HIGH
    assert classify_step("research_task") is RiskLevel.HIGH


def test_unknown_kind_defaults_high() -> None:
    assert classify_step("something_new") is RiskLevel.HIGH
    assert classify_step("") is RiskLevel.HIGH
    assert classify_step(None) is RiskLevel.HIGH


def _gate_in_thread(run: ControlRun, kind: str) -> dict[str, Any]:
    box: dict[str, Any] = {}
    thread = threading.Thread(target=lambda: box.update(r=run.gate(kind, kind, {})), daemon=True)
    thread.start()
    box["thread"] = thread
    return box


def test_high_risk_never_auto_approved(tmp_path: Path) -> None:
    run = ControlRun("r", {}, settings={"approval_mode": True, "auto_approve_low_risk": True}, audit=AuditLog(tmp_path / "a.jsonl"))
    box = _gate_in_thread(run, "publish")
    time.sleep(0.3)
    assert box["thread"].is_alive()  # blocked
    assert run.steps[0].state.value == "pending_approval"
    run.approve(run.steps[0].step_id, by="human")
    box["thread"].join(2)
    assert run.steps[0].decision is DecisionKind.MANUAL
    # low-risk is auto-approved without blocking
    step, result = run.gate("planning", "p", {})
    assert result.approved and step.decision is DecisionKind.AUTO


def test_toggle_off_blocks_everything(tmp_path: Path) -> None:
    run = ControlRun("r", {}, settings={"approval_mode": True, "auto_approve_low_risk": False}, audit=AuditLog(tmp_path / "a.jsonl"))
    box = _gate_in_thread(run, "research_task")
    time.sleep(0.3)
    assert box["thread"].is_alive()
    run.reject(run.steps[0].step_id, by="human", note="no")
    box["thread"].join(2)
    assert box["r"][1].approved is False


# --- API ------------------------------------------------------------------------


def test_requires_bearer_token(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    assert client.get("/control/health").status_code == 200
    assert client.get("/control/runs").status_code == 401
    assert client.get("/control/runs", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_short_token_rejected(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    _, control = ctl
    with pytest.raises(ValueError):
        build_control_app(control.manager, control.secrets, admin_token="short", title="x")


def test_approval_off_runs_unchanged(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    run = client.post("/control/runs", json={"params": {"objective": "solar panels"}}, headers=H).json()
    final = _wait(client, run["run_id"], _done)
    assert final["status"] == "completed", final
    assert final["result"]["status"] == "completed"
    assert all(s["decision"] == "not_required" for s in final["steps"])


def _approve_all(client: TestClient, run_id: str, *, reject_first_task: bool = False, override: str | None = None) -> dict[str, Any]:
    rejected = overridden = False
    while True:
        run = _wait(client, run_id, lambda r: _pending(r) or _done(r))
        if _done(run):
            return run
        sid = run["pending_approvals"][0]
        step = next(s for s in run["steps"] if s["step_id"] == sid)
        base = f"/control/runs/{run_id}/steps/{sid}"
        if step["kind"] == "research_task" and reject_first_task and not rejected:
            assert client.post(base + "/reject", json={"note": "skip"}, headers=H).status_code == 200
            rejected = True
        elif step["kind"] == "research_task" and override and not overridden:
            r = client.post(base + "/approve", json={"inputs": {"objective": override}}, headers=H)
            assert r.json()["overridden"] is True
            overridden = True
        else:
            assert client.post(base + "/approve", json={}, headers=H).status_code == 200


def test_gates_block_and_approve_reject_override(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    assert client.put("/control/settings", json={"approval_mode": True}, headers=H).json()["approval_mode"]
    run = client.post("/control/runs", json={"params": {"objective": "battery recycling"}}, headers=H).json()
    first = _wait(client, run["run_id"], _pending)
    assert first["status"] == "waiting_approval"
    assert first["steps"][0]["kind"] == "planning" and first["steps"][0]["state"] == "pending_approval"
    time.sleep(0.3)  # still blocked: nothing executed
    assert len(client.get(f"/control/runs/{run['run_id']}/steps", headers=H).json()) == 1
    final = _approve_all(client, run["run_id"], reject_first_task=True, override="battery recycling economics")
    steps = final["steps"]
    assert any(s["state"] == "rejected" for s in steps)
    assert any(s["overridden"] and s["inputs"]["objective"] == "battery recycling economics" for s in steps)
    feed = client.get("/control/approvals", params={"run_id": run["run_id"]}, headers=H).json()
    assert {e["decision"] for e in feed} >= {"manual", "rejected"}
    assert all(e["by"] == "tester" for e in feed)
    # retry a finished research step with overridden input
    task = next(s for s in steps if s["kind"] == "research_task" and s["state"] == "succeeded")
    retried = client.post(
        f"/control/runs/{run['run_id']}/steps/{task['step_id']}/retry", json={"inputs": {"objective": "retry objective"}}, headers=H
    ).json()
    assert retried["state"] == "succeeded" and retried["inputs"]["objective"] == "retry objective"


def test_auto_approve_low_risk_runs_without_human(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    client.put("/control/settings", json={"approval_mode": True, "auto_approve_low_risk": True}, headers=H)
    run = client.post("/control/runs", json={"params": {"objective": "wind"}}, headers=H).json()
    final = _approve_all(client, run["run_id"])
    assert final["status"] == "completed"
    assert any(s["kind"] == "research_task" for s in final["steps"])
    for s in final["steps"]:
        assert s["decision"] == ("manual" if s["kind"] == "research_task" else "auto"), s


def test_pause_resume_stop(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    client.put("/control/settings", json={"approval_mode": True}, headers=H)
    run = client.post("/control/runs", json={"params": {"objective": "x"}}, headers=H).json()
    rid = run["run_id"]
    _wait(client, rid, _pending)
    assert client.post(f"/control/runs/{rid}/pause", headers=H).status_code == 200
    assert client.post(f"/control/runs/{rid}/resume", headers=H).status_code == 200
    assert client.post(f"/control/runs/{rid}/stop", headers=H).status_code == 200
    final = _wait(client, rid, _done)
    assert final["status"] == "stopped"
    logs = client.get(f"/control/runs/{rid}/logs", headers=H).json()["logs"]
    assert any("stop requested" in x["message"] for x in logs)


# --- cancellation (P8-06) -------------------------------------------------------


def test_cancel_endpoint_cancels_running_run(ctl: tuple[TestClient, DeepResearchControl], monkeypatch: pytest.MonkeyPatch) -> None:
    client, control = ctl
    started, release = threading.Event(), threading.Event()

    def blocking_worker(run: ControlRun) -> dict[str, Any]:
        started.set()
        release.wait(timeout=5)
        return {"status": "completed"}

    monkeypatch.setattr(control.manager, "_worker", blocking_worker)
    run = client.post("/control/runs", json={"params": {"objective": "x"}}, headers=H).json()
    rid = run["run_id"]
    assert started.wait(2)
    resp = client.post(f"/control/runs/{rid}/cancel", headers=H)
    assert resp.status_code == 200
    assert resp.json()["status"] == "canceling"
    assert control.manager.get(rid).token.cancelled is True
    assert client.post(f"/control/runs/{rid}/cancel", headers=H).status_code == 200  # idempotent
    release.set()
    final = _wait(client, rid, lambda r: r["status"] == "canceled")
    assert final["status"] == "canceled"
    logs = client.get(f"/control/runs/{rid}/logs", headers=H).json()["logs"]
    assert any("cancel requested" in x["message"] for x in logs)


def test_cancel_requires_bearer_token(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    assert client.post("/control/runs/missing/cancel").status_code == 401


def test_cancel_invalid_run_id_404(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    assert client.post("/control/runs/does-not-exist/cancel", headers=H).status_code == 404


def test_cancel_terminal_run_409(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, _ = ctl
    run = client.post("/control/runs", json={"params": {"objective": "solar panels"}}, headers=H).json()
    rid = run["run_id"]
    _wait(client, rid, _done)
    resp = client.post(f"/control/runs/{rid}/cancel", headers=H)
    assert resp.status_code == 409
    assert "finished" in resp.json()["detail"]


def test_control_api_scoped_token(ctl: tuple[TestClient, DeepResearchControl], monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = ctl
    read_only = "ctrl-read-only-token-01"
    admin = "ctrl-admin-scoped-01"
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps({read_only: ["research:read"], admin: ["control:admin"]}))
    denied = client.get("/control/runs", headers={"Authorization": f"Bearer {read_only}"})
    assert denied.status_code == 403
    allowed = client.get("/control/runs", headers={"Authorization": f"Bearer {admin}"})
    assert allowed.status_code == 200
    # SEC-03: scoped tokens are configured, so the legacy admin token is
    # refused (fail closed) by default ...
    assert client.get("/control/runs", headers=H).status_code == 401
    # ... unless explicitly allowed.
    monkeypatch.setenv("DEEP_RESEARCH_ALLOW_LEGACY_CONTROL_TOKEN", "true")
    assert client.get("/control/runs", headers=H).status_code == 200


def test_keys_masked_write_only_and_reloaded(ctl: tuple[TestClient, DeepResearchControl], tmp_path: Path) -> None:
    client, control = ctl
    secret = "sk-or-v1-abcdefghijklmnop1234"
    resp = client.put("/control/keys/OPENROUTER_API_KEY", json={"value": secret}, headers=H)
    assert resp.status_code == 200 and secret not in resp.text and resp.json()["masked"] == "****1234"
    listing = client.get("/control/keys", headers=H)
    assert secret not in listing.text
    assert listing.json()["keys"]["OPENROUTER_API_KEY"] == {"configured": True, "masked": "****1234"}
    assert client.put("/control/keys/NOT_ALLOWED", json={"value": "x"}, headers=H).status_code == 404
    path = tmp_path / "secrets.json"
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # reload without restart: next run's settings see the new key
    assert control.settings_with_keys().openrouter_api_key is not None
    assert control.settings_with_keys().openrouter_api_key.get_secret_value() == secret  # type: ignore[union-attr]
    audit = client.get("/control/audit", headers=H).text
    assert secret not in audit and "key_changed" in audit


# --- application lifespan (F-02) ----------------------------------------------------


def _app_for_lifespan(tmp_path: Path) -> Any:
    control = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path)
    return build_control_app(control.manager, control.secrets, admin_token=TOKEN, title="deep-research")


def test_control_app_uses_lifespan_not_on_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No deprecated ``on_event`` registration; the lifespan handler really runs.

    Deliberately avoids FastAPI private internals such as ``_merge_lifespan_context``
    and ``lifespan_context.__qualname__``: the wrapper name changed in 0.166.0.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        app = _app_for_lifespan(tmp_path)
    assert not [w for w in caught if "on_event" in str(w.message)]
    # Public API: no startup/shutdown handlers registered through on_event.
    assert app.router.on_startup == []
    assert app.router.on_shutdown == []

    # Behavioral proof: the lifespan is the only place that calls
    # warn_legacy_token_status on the control app. Spy on that observable side
    # effect before the app is built, then enter the app via TestClient.
    started: list[Any] = []
    monkeypatch.setattr(
        control_api.api_tokens,
        "warn_legacy_token_status",
        lambda **kwargs: started.append(kwargs.get("single_token")),
    )
    app = _app_for_lifespan(tmp_path)
    with TestClient(app) as client:
        assert client.get("/control/health").status_code == 200
    assert started == [TOKEN]

    # Static check (best effort): the factory passes lifespan=_control_lifespan.
    try:
        source = inspect.getsource(build_control_app)
    except (OSError, TypeError):
        pass
    else:
        assert "lifespan=_control_lifespan" in source


def test_control_lifespan_backfill_runs_once_on_startup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The opt-in backfill runs exactly once during lifespan startup."""
    import deep_research.cli as cli
    import deep_research.rag.config as rag_config

    calls: list[Any] = []

    class _Settings:
        backfill_on_start = True

    monkeypatch.setattr(rag_config, "RagSettings", lambda: _Settings())
    monkeypatch.setattr(cli, "rag_backfill", lambda runs: calls.append(runs))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with TestClient(_app_for_lifespan(tmp_path)) as client:
            assert client.get("/control/health").status_code == 200
    assert calls == [None]


def test_control_lifespan_skips_backfill_when_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No backfill runs when the opt-in setting is disabled."""
    import deep_research.cli as cli
    import deep_research.rag.config as rag_config

    calls: list[Any] = []

    class _Settings:
        backfill_on_start = False

    monkeypatch.setattr(rag_config, "RagSettings", lambda: _Settings())
    monkeypatch.setattr(cli, "rag_backfill", lambda runs: calls.append(runs))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with TestClient(_app_for_lifespan(tmp_path)) as client:
            assert client.get("/control/health").status_code == 200
    assert calls == []


def test_control_lifespan_backfill_failure_does_not_stop_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A backfill exception is logged and never prevents the API from starting."""
    import deep_research.cli as cli
    import deep_research.rag.config as rag_config

    class _Settings:
        backfill_on_start = True

    def _boom(runs: Any) -> None:
        raise RuntimeError("index unavailable")

    monkeypatch.setattr(rag_config, "RagSettings", lambda: _Settings())
    monkeypatch.setattr(cli, "rag_backfill", _boom)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with caplog.at_level("WARNING"), TestClient(_app_for_lifespan(tmp_path)) as client:
            assert client.get("/control/health").status_code == 200
    assert "rag_backfill_on_start_failed" in caplog.text


def test_export_endpoint_returns_files(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    pytest.importorskip("fpdf")
    client, _ = ctl
    run = client.post("/control/runs", json={"params": {"objective": "solar panels"}}, headers=H).json()
    _wait(client, run["run_id"], _done)
    pdf = client.get(f"/control/runs/{run['run_id']}/export?format=pdf", headers=H)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert pdf.headers["content-type"] == "application/pdf" and ".pdf" in pdf.headers["content-disposition"]
    assert client.get(f"/control/runs/{run['run_id']}/export?format=json", headers=H).json()["title"]
    assert client.get(f"/control/runs/{run['run_id']}/export?format=exe", headers=H).status_code == 422
    assert client.get(f"/control/runs/{run['run_id']}/export", headers={}).status_code == 401


def test_per_run_override_omitted_is_accepted(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, control = ctl
    before = control.base_settings.max_research_time_seconds
    r = client.post("/control/runs", json={"params": {"objective": "solar panels"}}, headers=H)
    assert r.status_code == 201
    assert "max_research_time_seconds" not in r.json()["params"]
    assert control.base_settings.max_research_time_seconds == before


def test_per_run_override_valid_is_stored(ctl: tuple[TestClient, DeepResearchControl]) -> None:
    client, control = ctl
    global_time = control.base_settings.max_research_time_seconds
    global_tasks = control.base_settings.agent_max_plan_tasks
    r = client.post(
        "/control/runs",
        json={"params": {"objective": "solar panels", "max_research_time_seconds": 600, "agent_max_plan_tasks": 2}},
        headers=H,
    )
    assert r.status_code == 201
    params = r.json()["params"]
    assert params["max_research_time_seconds"] == 600
    assert params["agent_max_plan_tasks"] == 2
    assert control.base_settings.max_research_time_seconds == global_time
    assert control.base_settings.agent_max_plan_tasks == global_tasks


@pytest.mark.parametrize(
    "params",
    [
        {"objective": "solar panels", "max_research_time_seconds": 601},
        {"objective": "solar panels", "agent_max_plan_tasks": 3},
        {"objective": "solar panels", "max_research_time_seconds": 0},
    ],
)
def test_per_run_override_invalid_is_422(ctl: tuple[TestClient, DeepResearchControl], params: dict[str, object]) -> None:
    client, _ = ctl
    r = client.post("/control/runs", json={"params": params}, headers=H)
    assert r.status_code == 422
    body = r.json()
    assert "detail" in body
    dumped = str(body)
    assert "601" not in dumped and "solar panels" not in dumped
