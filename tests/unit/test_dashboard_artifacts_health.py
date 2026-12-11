"""Dashboard Artifacts browser and Health monitor: control client, pure helpers, page wiring."""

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
    ControlClient,
    ControlError,
    artifact_downloadable,
    artifact_ext,
    artifact_rows,
    artifact_run_id,
    artifact_viewable,
    check_endpoint,
    decode_preview,
    filter_artifacts,
    health_report,
    health_table,
    human_size,
    runs_with_reports,
    safe_artifact_key,
)
from deep_research.scale.storage import LocalArtifactStore

TOKEN = "f" * 32
APP = Path(core.__file__).with_name("app.py")


@pytest.fixture()
def api(tmp_path: Path) -> ControlClient:
    control = DeepResearchControl(Settings(research_mode="offline"), config_dir=tmp_path)
    app = build_control_app(
        control.manager, control.secrets, admin_token=TOKEN, title="deep-research", artifacts=LocalArtifactStore(tmp_path / "art")
    )
    test_client = TestClient(app)

    def handler(request: httpx.Request) -> httpx.Response:
        resp = test_client.request(
            request.method, request.url.path, params=request.url.params, headers=dict(request.headers), content=request.content
        )
        return httpx.Response(resp.status_code, content=resp.content, headers=resp.headers)

    return ControlClient("http://test", TOKEN, transport=httpx.MockTransport(handler))


def _done_run(client: ControlClient) -> str:
    rid = client.create_run("What are SMR benefits?", mode="offline", approval_mode=False)["run_id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        run = client.get_run(rid)
        if run["status"] in core.TERMINAL:
            assert run["status"] == "completed"
            return str(rid)
        time.sleep(0.05)
    raise AssertionError("timeout")


# ----- artifacts: control client against the real control app ---------------------------------------------


def test_save_list_download_roundtrip(api: ControlClient) -> None:
    rid = _done_run(api)
    saved = api.save_artifact(rid, "md")
    api.save_artifact(rid, "json")
    items = api.list_artifacts()
    assert {artifact_ext(i["key"]) for i in items} == {"md", "json"}
    assert all(artifact_run_id(i["key"]) == rid for i in items)
    data = api.download_artifact(saved["key"])
    assert data and data == api.download_artifact(saved["key"])
    assert api.list_artifacts(rid) and api.list_artifacts("nothere") == []
    rows = artifact_rows(filter_artifacts(items, run_id=rid[:5]))
    assert len(rows) == 2 and rows[0]["Run"] == rid[:12] and rows[0]["Saved"].endswith("IST")


def test_download_errors_are_safe(api: ControlClient) -> None:
    with pytest.raises(ControlError, match="404"):
        api.download_artifact("runs/none/missing.md")
    for bad in ("../etc/passwd", "runs/../x.md", "/abs/x.md", "a\\b.md", "runs//x.md", ""):
        with pytest.raises(ValueError):
            api.download_artifact(bad)
    wrong = ControlClient("http://test", "x" * 32, transport=api._client._transport)
    with pytest.raises(ControlError, match="401"):
        wrong.list_artifacts()
    with pytest.raises(ControlError, match="401"):
        wrong.download_artifact("runs/a/b.md")


def test_save_artifact_for_unknown_run_is_rejected(api: ControlClient) -> None:
    with pytest.raises(ControlError):
        api.save_artifact("no-such-run", "md")


# ----- artifacts: pure helpers --------------------------------------------------------------------------


def test_artifact_key_and_names() -> None:
    assert safe_artifact_key("runs/abc/report-abc.md") == "runs/abc/report-abc.md"
    assert artifact_run_id("runs/abc/x.md") == "abc" and artifact_run_id("other/x.md") == ""
    assert artifact_ext("runs/a/Report.PDF") == "pdf" and artifact_ext("runs/a/noext") == ""
    assert human_size(0) == "0 B" and human_size(2048) == "2.0 KB" and human_size("x") == "—"


def test_viewable_downloadable_limits() -> None:
    assert artifact_viewable({"key": "runs/a/r.md", "size": 10})
    assert not artifact_viewable({"key": "runs/a/r.pdf", "size": 10})
    assert not artifact_viewable({"key": "runs/a/r.md", "size": core.ARTIFACT_PREVIEW_MAX_BYTES + 1})
    assert not artifact_viewable({"key": "runs/a/r.md", "size": "bad"})
    assert artifact_downloadable({"size": 5}) and not artifact_downloadable({"size": core.ARTIFACT_DOWNLOAD_MAX_BYTES + 1})


def test_filter_artifacts_newest_first_and_skips_junk() -> None:
    items: list[Any] = [
        {"key": "runs/aaa/a.md", "modified": "2026-12-11T01:00:00+00:00"},
        {"key": "runs/bbb/b.json", "modified": "2026-12-11T02:00:00+00:00"},
        {"nokey": 1},
        "junk",
    ]
    assert [i["key"] for i in filter_artifacts(items)] == ["runs/bbb/b.json", "runs/aaa/a.md"]
    assert [i["key"] for i in filter_artifacts(items, run_id="AA")] == ["runs/aaa/a.md"]
    assert [i["key"] for i in filter_artifacts(items, fmt="json")] == ["runs/bbb/b.json"]


def test_decode_preview_and_runs_with_reports() -> None:
    assert decode_preview(b"abc\xff", 10) == "abc\ufffd" and decode_preview(b"abcdef", 3) == "abc"
    runs = [{"run_id": "1", "result": {"report": {"content": "x"}}}, {"run_id": "2"}, {"result": {"report": {"content": "x"}}}]
    assert [r["run_id"] for r in runs_with_reports(runs)] == ["1"]


# ----- health monitor -------------------------------------------------------------------------------------


def _health_transport(down: set[str] | None = None, bad_ready: bool = False) -> httpx.MockTransport:
    down = down or set()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host in down:
            raise httpx.ConnectError("refused", request=request)
        if path == "/control/settings" and request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"detail": "unauthorized"})
        if path == "/ready" and bad_ready:
            return httpx.Response(503, json={"status": "not ready", "detail": "database unavailable"})
        bodies = {
            "/health": {"status": "ok"},
            "/ready": {"status": "ready"},
            "/version": {"app_name": "adr", "version": "1.3.0", "environment": "development", "secret": "nope"},
            "/control/health": {"status": "ok", "service": "deep-research"},
            "/control/settings": {"approval_mode": False},
        }
        return httpx.Response(200, json=bodies[path])

    return httpx.MockTransport(handler)


def test_health_report_all_up_in_ist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_DISPLAY_TZ", "Asia/Kolkata")
    report = health_report("http://research.test", "http://control.test", TOKEN, transport=_health_transport())
    assert report["ok"] and len(report["rows"]) == 5 and report["checked_at"].endswith("IST")
    version = next(r for r in report["rows"] if r["path"] == "/version")
    assert "version=1.3.0" in version["detail"] and "nope" not in str(report)  # only whitelisted fields
    table = health_table(report)
    assert all(row["Status"] == "🟢 up" for row in table) and table[0]["HTTP"] == "200"


def test_health_report_marks_failures() -> None:
    report = health_report("http://research.test", "http://control.test", TOKEN, transport=_health_transport(bad_ready=True))
    assert not report["ok"]
    ready = next(r for r in report["rows"] if r["path"] == "/ready")
    assert not ready["ok"] and ready["code"] == 503 and "database unavailable" in ready["detail"]
    assert [r["Status"] for r in health_table(report)].count("🔴 down") == 1


def test_health_unreachable_and_bad_token_never_raise() -> None:
    report = health_report("http://research.test", "http://control.test", "wrong", transport=_health_transport(down={"research.test"}))
    rows = {(r["service"], r["path"]): r for r in report["rows"]}
    assert all(not r["ok"] and r["code"] is None and "not reachable" in r["detail"] for k, r in rows.items() if k[0] == "Research API")
    assert rows[("Control API", "/control/health")]["ok"]
    assert rows[("Control API", "/control/settings")]["code"] == 401 and not rows[("Control API", "/control/settings")]["ok"]
    assert health_table(report)[0]["HTTP"] == "—"


def test_public_checks_send_no_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="not json")

    row = check_endpoint("Research API", "http://r.test", "/health", token="", transport=httpx.MockTransport(handler))
    assert row["ok"] and row["detail"] == "" and "authorization" not in {k.lower() for k in seen[0].headers}


def test_app_wires_new_pages() -> None:
    src = APP.read_text(encoding="utf-8")
    assert '("artifacts", "Artifacts"' in src and '("health", "Health"' in src
    assert '"artifacts": page_artifacts' in src and '"health": page_health' in src
    assert "client().list_artifacts()" in src and "client().download_artifact(key)" in src and "client().save_artifact(" in src
    assert "health_report(" in src and "↻ Refresh" in src
