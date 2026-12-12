"""Dashboard missing options: audit log + approval history, step retry, decision notes, build info, banner fix."""

from __future__ import annotations

import time
import warnings
from pathlib import Path
from typing import Any

import httpx
import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from deep_research.control.api import build_control_app
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings
from deep_research.dashboard import core
from deep_research.dashboard.core import (
    MODEL_POLICY_DOC,
    SOURCE_TOOL_ROWS,
    ControlClient,
    ControlError,
    StageRow,
    approval_rows,
    audit_actions,
    APP_VERSION,
    audit_rows,
    build_info,
    build_info_line,
    clamp_limit,
    clean_note,
    default_preselect_tools,
    filter_audit,
    git_commit,
    model_policy_line,
    paginate,
    stage_rows,
)

TOKEN = "e" * 32
APP = Path(core.__file__).with_name("app.py")


@pytest.fixture()
def api(tmp_path: Path) -> ControlClient:
    control = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path)
    app = build_control_app(control.manager, control.secrets, admin_token=TOKEN, title="deep-research")
    test_client = TestClient(app)

    def handler(request: httpx.Request) -> httpx.Response:
        resp = test_client.request(
            request.method, request.url.path, params=request.url.params, headers=dict(request.headers), content=request.content
        )
        return httpx.Response(resp.status_code, content=resp.content, headers=resp.headers)

    return ControlClient("http://test", TOKEN, transport=httpx.MockTransport(handler))


def _wait(client: ControlClient, run_id: str, pred: Any, timeout: float = 20.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = client.get_run(run_id)
        if pred(run):
            return run
        time.sleep(0.05)
    raise AssertionError("timeout")


# ----- control client: notes, approvals, audit, retry (real control app, offline) ----------------------


def test_decision_note_reaches_approval_history_and_audit(api: ControlClient) -> None:
    api.update_settings(approval_mode=True, auto_approve_low_risk=False)
    rid = api.create_run("Notes on approvals", mode="offline")["run_id"]
    cur = _wait(api, rid, lambda r: r["pending_approvals"])
    api.decide(rid, cur["pending_approvals"][0], "approve", "  looks   fine  ")
    history = api.approvals(rid)
    assert history and history[0]["note"] == "looks fine" and history[0]["decision"] == "manual"
    rows = approval_rows(history)
    assert rows[0]["Note"] == "looks fine" and rows[0]["Run"] == rid[:12]
    events = api.audit(50)
    assert {"run_created", "step_decision"} <= set(audit_actions(events))
    mine = filter_audit(events, run_id=rid[:6])
    assert mine and all(e["run_id"] == rid for e in mine)
    api.lifecycle(rid, "stop")


def test_retry_step_adds_a_new_research_step(api: ControlClient) -> None:
    api.update_settings(approval_mode=False, auto_approve_low_risk=False)
    rid = api.create_run("What are SMR benefits?", mode="offline", approval_mode=False)["run_id"]
    done = _wait(api, rid, lambda r: r["status"] in core.TERMINAL)
    rows = stage_rows(done["steps"])
    task = next(r for r in rows if r.kind == "research_task")
    assert task.retryable
    assert not next(r for r in rows if r.kind == "planning").retryable  # API re-runs research tasks only
    new = api.retry_step(rid, task.step_id)
    assert new["step_id"] != task.step_id and "re-run of #" in new["name"]
    assert new["state"] in ("succeeded", "failed")
    after = api.get_run(rid)
    assert len(after["steps"]) == len(done["steps"]) + 1


def test_retry_unknown_step_and_bad_token_are_safe_errors(api: ControlClient) -> None:
    rid = api.create_run("x", mode="offline", approval_mode=False)["run_id"]
    _wait(api, rid, lambda r: r["status"] in core.TERMINAL)
    with pytest.raises(ControlError, match="404"):
        api.retry_step(rid, "nope")
    wrong = ControlClient("http://test", "x" * 32, transport=api._client._transport)
    for call in (lambda: wrong.audit(), lambda: wrong.approvals(), lambda: wrong.retry_step(rid, "nope")):
        with pytest.raises(ControlError, match="401"):
            call()


def test_client_sends_expected_requests() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[] if request.method == "GET" else {"step_id": "n"})

    client = ControlClient("http://test", TOKEN, transport=httpx.MockTransport(handler))
    client.audit(5000)
    client.approvals("run1", 0)
    client.retry_step("run1", "s1")
    client.decide("run1", "s1", "reject", "x" * 600)
    assert seen[0].url.path == "/control/audit" and seen[0].url.params["limit"] == "1000"
    assert seen[1].url.params["run_id"] == "run1" and seen[1].url.params["limit"] == "1"
    assert seen[2].url.path == "/control/runs/run1/steps/s1/retry" and seen[2].content == b"{}"
    assert len(httpx.Response(200, content=seen[3].content).json()["note"]) == core.NOTE_MAX_CHARS
    assert all(r.headers["Authorization"] == f"Bearer {TOKEN}" for r in seen)


# ----- pure helpers ---------------------------------------------------------------------------------


def test_clean_note_and_clamp_limit() -> None:
    assert clean_note(None) is None and clean_note("   ") is None
    assert clean_note(" a \n b ") == "a b"
    assert clamp_limit("abc") == 200 and clamp_limit(0) == 1 and clamp_limit(99999) == 1000 and clamp_limit(50) == 50


def test_retryable_states() -> None:
    def row(kind: str, state: str) -> StageRow:
        return StageRow(0, "s", "L", "a", "", state, "low", "", kind)

    assert row("research_task", "failed").retryable and row("research_task", "succeeded").retryable
    for state in ("pending_approval", "running", "approved"):
        assert not row("research_task", state).retryable
    assert not row("analysis", "failed").retryable


def test_audit_rows_filter_and_hide_sensitive_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_DISPLAY_TZ", "Asia/Kolkata")
    events: list[Any] = [
        {"at": "2026-12-11T06:30:00+00:00", "event": "key_changed", "name": "OPENROUTER_API_KEY", "by": "bob",
         "tenant_id": "22222222-2222", "value": "sk-should-never-show", "cleared": False},
        {"at": "2026-12-11T06:31:00+00:00", "event": "run_created", "run_id": "abc123def456789", "approval_mode": True},
        "not-a-dict",
    ]
    rows = audit_rows(events)
    assert len(rows) == 2
    assert rows[0]["Time"] == "2026-12-11 12:00 IST" and rows[0]["Actor"] == "bob" and rows[0]["Tenant"] == "22222222"
    assert "sk-should-never-show" not in str(rows) and "name=OPENROUTER_API_KEY" in rows[0]["Details"]
    assert rows[1]["Actor"] == "—" and rows[1]["Run"] == "abc123def456"
    assert filter_audit(events, action="run_created") == [events[1]]
    assert filter_audit(events, run_id="ABC1") == [events[1]]
    assert audit_actions(events) == ["key_changed", "run_created"]


def test_paginate_bounds() -> None:
    rows = list(range(53))
    part, page, pages = paginate(rows, 3, 25)
    assert part == [50, 51, 52] and page == 3 and pages == 3
    assert paginate(rows, 99, 25)[1] == 3 and paginate(rows, 0, 25)[0][0] == 0
    assert paginate([], 1, 25) == ([], 1, 1)


def test_model_policy_line_cites_policy_doc_once() -> None:
    line = model_policy_line()
    assert line.count(MODEL_POLICY_DOC) == 1 and "provider health" in line
    assert "· policy:" not in line


def test_build_info_reads_version_endpoint_without_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"app_name": "deep-research", "version": "9.9.9", "environment": "demo"})

    info = build_info("http://api.test", transport=httpx.MockTransport(handler))
    # G7: the version comes from package metadata, never from the API response; app_name/environment still come from /version
    assert info["version"] == APP_VERSION
    assert info["app_name"] == "deep-research" and info["environment"] == "demo"
    assert info["source"] == "research API /version (version from the installed package)"
    assert len(seen) == 1 and seen[0].url.path == "/version"
    assert "authorization" not in {key.lower() for key in seen[0].headers}
    assert seen[0].url.path == "/version" and "authorization" not in {k.lower() for k in seen[0].headers}
    assert build_info_line(info).startswith(f"v{APP_VERSION} · demo · commit ")


def test_build_info_falls_back_when_api_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    info = build_info("http://api.test", transport=httpx.MockTransport(handler))
    assert info["version"] == core.APP_VERSION and "not reachable" in info["source"]


def test_git_commit_reads_checkout_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_BUILD_COMMIT", raising=False)
    sha = "e227f46a277da856f732331282bdab03d33387b5"
    git = tmp_path / ".git"
    (git / "refs/heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "refs/heads/main").write_text(sha + "\n", encoding="utf-8")
    assert git_commit(tmp_path) == "e227f46"
    (git / "refs/heads/main").unlink()
    (git / "packed-refs").write_text(f"# pack-refs\n{sha} refs/heads/main\n", encoding="utf-8")
    assert git_commit(tmp_path) == "e227f46"
    assert git_commit(tmp_path / "missing") is None
    monkeypatch.setenv("ADR_BUILD_COMMIT", "ABCDEF1234")
    assert git_commit(tmp_path / "missing") == "abcdef1"


def test_default_preselect_tools_follow_settings() -> None:
    every = [t for t, *_ in SOURCE_TOOL_ROWS]
    assert default_preselect_tools(None) == every and default_preselect_tools([]) == every
    assert default_preselect_tools(["reddit_search", "bogus", "academic_search"]) == ["academic_search", "reddit_search"]
    assert default_preselect_tools("academic_search") == every


def test_app_wires_new_options() -> None:
    src = APP.read_text(encoding="utf-8")
    assert '("audit", "Audit"' in src and '"audit": page_audit' in src
    assert "client().audit(" in src and "client().approvals(" in src
    assert "client().retry_step(run_id, r.step_id)" in src
    assert 'decide(run_id, r.step_id, "approve", note)' in src and 'decide(run_id, r.step_id, "reject", note)' in src
    assert "build_info_line(cached_build_info())" in src
    assert "default_preselect_tools(prefs.load().get(\"enabled_tools\"))" in src
    assert "these boxes do not change them" in src
