"""Dashboard Schedules page: control client methods, payload validation, display helpers, page wiring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from deep_research.dashboard import core
from deep_research.dashboard.core import (
    SCHEDULES_UNAVAILABLE,
    ControlClient,
    ControlError,
    build_schedule_patch,
    build_schedule_payload,
    frequency_text,
    safe_schedule_id,
    schedule_rows,
    schedule_time,
    schedules_unavailable,
)

TOKEN = "s" * 32
APP = Path(core.__file__).with_name("app.py")
SID = "11111111-2222-3333-4444-555555555555"

SAMPLE = {
    "id": SID,
    "name": "Morning gold news",
    "query": "What changed in the gold market in the last 24 hours?",
    "frequency": "daily",
    "minute": 0,
    "hour": 8,
    "weekday": None,
    "timezone": "Asia/Kolkata",
    "enabled": True,
    "next_run_at": "2026-12-12T02:30:00Z",
    "last_run_at": "2026-12-11T02:30:05+00:00",
    "last_run_id": "run_abcdef123456789",
    "last_status": "succeeded",
    "created_at": "2026-12-10T10:00:00Z",
    "updated_at": "2026-12-11T02:30:05Z",
}


def make_client(handler: Any) -> tuple[ControlClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return ControlClient("http://test", TOKEN, transport=httpx.MockTransport(wrapped)), seen


def test_list_schedules_accepts_array_and_envelope() -> None:
    client, seen = make_client(lambda r: httpx.Response(200, json=[SAMPLE, "junk"]))
    assert client.list_schedules() == [SAMPLE]
    assert seen[0].method == "GET" and seen[0].url.path == "/control/schedules"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    client, _ = make_client(lambda r: httpx.Response(200, json={"items": [SAMPLE]}))
    assert client.list_schedules() == [SAMPLE]
    client, _ = make_client(lambda r: httpx.Response(200, json={"items": []}))
    assert client.list_schedules() == []


def test_create_schedule_sends_validated_body() -> None:
    client, seen = make_client(lambda r: httpx.Response(201, json=SAMPLE))
    out = client.create_schedule("  Morning   gold news ", "What changed?", "daily", 0, hour=8)
    assert out["id"] == SID
    assert seen[0].method == "POST" and seen[0].url.path == "/control/schedules"
    assert json.loads(seen[0].content) == {
        "name": "Morning gold news", "query": "What changed?", "frequency": "daily", "minute": 0,
        "hour": 8, "weekday": None, "timezone": "Asia/Kolkata", "enabled": True,
    }


def test_create_schedule_rejects_bad_input_without_calling_api() -> None:
    client, seen = make_client(lambda r: httpx.Response(201, json=SAMPLE))
    with pytest.raises(ValueError, match="hour"):
        client.create_schedule("x", "q", "daily", 0)
    assert seen == []


def test_update_delete_and_run_now_use_expected_routes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.url.path.endswith("/run-now"):
            return httpx.Response(200, json={"schedule_id": SID, "run_id": "run_1"})
        return httpx.Response(200, json={**SAMPLE, "enabled": False})

    client, seen = make_client(handler)
    assert client.update_schedule(SID, enabled=False)["enabled"] is False
    assert seen[0].method == "PATCH" and seen[0].url.path == f"/control/schedules/{SID}"
    assert json.loads(seen[0].content) == {"enabled": False}
    assert client.delete_schedule(SID) == {}
    assert seen[1].method == "DELETE" and seen[1].url.path == f"/control/schedules/{SID}"
    assert client.run_schedule_now(SID) == {"schedule_id": SID, "run_id": "run_1"}
    assert seen[2].method == "POST" and seen[2].url.path == f"/control/schedules/{SID}/run-now"


def test_missing_route_maps_to_friendly_message() -> None:
    client, _ = make_client(lambda r: httpx.Response(404, json={"detail": "Not Found"}))
    for call in (client.list_schedules, lambda: client.run_schedule_now(SID), lambda: client.delete_schedule(SID)):
        with pytest.raises(ControlError) as info:
            call()
        assert str(info.value) == SCHEDULES_UNAVAILABLE == "Scheduling API not available on this server"
        assert schedules_unavailable(info.value)


def test_missing_schedule_404_and_validation_errors_pass_through() -> None:
    client, _ = make_client(lambda r: httpx.Response(404, json={"detail": "schedule not found"}))
    with pytest.raises(ControlError) as info:
        client.run_schedule_now(SID)
    assert "schedule not found" in str(info.value) and not schedules_unavailable(info.value)
    client, _ = make_client(lambda r: httpx.Response(422, json={"detail": "minute: out of range"}))
    with pytest.raises(ControlError, match="422"):
        client.update_schedule(SID, minute=5)


def test_unreachable_api_is_a_control_error() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client, _ = make_client(boom)
    with pytest.raises(ControlError, match="not reachable"):
        client.list_schedules()


@pytest.mark.parametrize("bad", ["", "../etc", "a/b", "a b", "x" * 200, None])
def test_schedule_id_is_path_safe(bad: Any) -> None:
    with pytest.raises(ValueError):
        safe_schedule_id(bad)
    assert safe_schedule_id(SID) == SID


def test_payload_hourly_drops_hour_and_weekday() -> None:
    body = build_schedule_payload(name="n", query="q", frequency="hourly", minute="15", hour=9, weekday=3)
    assert body["hour"] is None and body["weekday"] is None and body["minute"] == 15


def test_payload_weekly_requires_weekday_and_hour() -> None:
    ok = build_schedule_payload(name="n", query="q", frequency="weekly", minute=30, hour=9, weekday=0)
    assert ok["weekday"] == 0 and ok["hour"] == 9 and ok["timezone"] == "Asia/Kolkata" and ok["enabled"] is True
    with pytest.raises(ValueError, match="weekday"):
        build_schedule_payload(name="n", query="q", frequency="weekly", minute=30, hour=9)
    with pytest.raises(ValueError, match="hour"):
        build_schedule_payload(name="n", query="q", frequency="weekly", minute=30, weekday=1)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": "  "}, "name is required"),
        ({"name": "n" * 121}, "too long"),
        ({"query": ""}, "question is required"),
        ({"query": "q" * 4001}, "too long"),
        ({"frequency": "monthly"}, "frequency"),
        ({"minute": 60}, "minute"),
        ({"minute": -1}, "minute"),
        ({"minute": "abc"}, "minute"),
        ({"minute": True}, "minute"),
        ({"minute": 1.5}, "minute"),
        ({"hour": 24}, "hour"),
        ({"weekday": 7}, "weekday"),
        ({"timezone": "Mars/Base"}, "timezone"),
    ],
)
def test_payload_validation_messages(changes: dict[str, Any], message: str) -> None:
    args: dict[str, Any] = {"name": "n", "query": "q", "frequency": "weekly", "minute": 0, "hour": 8, "weekday": 2}
    args.update(changes)
    with pytest.raises(ValueError, match=message):
        build_schedule_payload(**args)


def test_patch_accepts_subsets_only() -> None:
    assert build_schedule_patch({"enabled": False}) == {"enabled": False}
    assert build_schedule_patch({"hour": None, "minute": "5"}) == {"hour": None, "minute": 5}
    with pytest.raises(ValueError, match="nothing"):
        build_schedule_patch({})
    with pytest.raises(ValueError, match="unknown"):
        build_schedule_patch({"id": "x"})
    with pytest.raises(ValueError, match="minute"):
        build_schedule_patch({"minute": 99})


def test_frequency_text_examples() -> None:
    base = {"minute": 0, "hour": 8, "weekday": None, "timezone": "Asia/Kolkata"}
    assert frequency_text({**base, "frequency": "daily"}) == "Daily at 08:00 IST"
    assert frequency_text({**base, "frequency": "weekly", "weekday": 0, "minute": 30, "hour": 9}) == "Weekly Mon 09:30 IST"
    assert frequency_text({**base, "frequency": "weekly", "weekday": 6}) == "Weekly Sun 08:00 IST"
    assert frequency_text({**base, "frequency": "hourly", "minute": 15}) == "Hourly at :15"
    assert frequency_text({**base, "frequency": "daily", "timezone": "UTC"}) == "Daily at 08:00 UTC"
    assert frequency_text({"frequency": "weekly", "hour": 1, "minute": 2, "weekday": 9}) == "Weekly ? 01:02 IST"


def test_schedule_time_formats_in_ist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEP_RESEARCH_DISPLAY_TZ", raising=False)
    assert schedule_time("2026-12-12T02:30:00Z") == "2026-12-12 08:00 IST"
    assert schedule_time("2026-12-11T02:30:05+00:00") == "2026-12-11 08:00 IST"
    assert schedule_time(None) == "\u2014" and schedule_time("") == "\u2014"


def test_schedule_rows_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEP_RESEARCH_DISPLAY_TZ", raising=False)
    off = {**SAMPLE, "id": "s2", "enabled": False, "last_run_id": None, "last_run_at": None, "last_status": None,
           "query": "q" * 300}
    items: list[Any] = [SAMPLE, "junk", off]
    rows = schedule_rows(items)
    assert len(rows) == 2
    first, second = rows
    assert first["Id"] == SID and first["When"] == "Daily at 08:00 IST" and first["Enabled"].endswith("on")
    assert first["Next run"] == "2026-12-12 08:00 IST" and first["Last run"] == "2026-12-11 08:00 IST"
    assert first["Last status"] == "succeeded" and first["Run"] == "run_abcdef12" and first["RunId"] == "run_abcdef123456789"
    assert second["Enabled"].endswith("off") and second["Next run"] == "\u2014"
    assert second["Run"] == "\u2014" and second["RunId"] == "" and len(second["Question"]) <= 80


# ----- page wiring (Streamlit AppTest, control client patched; no network, no database) -----------------

def _page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, demo: bool = False) -> Any:
    testing = pytest.importorskip("streamlit.testing.v1")
    from tests.unit.test_dashboard_assistant import _setup

    _setup(tmp_path, monkeypatch)
    monkeypatch.setenv("DEEP_RESEARCH_MEMORY_DIR", str(tmp_path / "mem"))
    if demo:
        (tmp_path / "runs" / "prefs.json").write_text(json.dumps({"demo_mode": True}), encoding="utf-8")
    monkeypatch.setattr(ControlClient, "health", lambda self: {"status": "ok"})
    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params.update({"page": "schedules"})
    return at


def _text(at: Any) -> str:
    return " ".join(str(m.value) for m in [*at.markdown, *at.info, *at.success, *at.warning, *at.error, *at.caption])


def test_page_shows_friendly_message_when_route_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(self: ControlClient) -> list[dict[str, Any]]:
        raise ControlError(SCHEDULES_UNAVAILABLE)

    monkeypatch.setattr(ControlClient, "list_schedules", missing)
    at = _page(tmp_path, monkeypatch)
    at.run()
    assert not at.exception
    assert any(SCHEDULES_UNAVAILABLE in str(i.value) for i in at.info)
    assert not at.error


def test_page_lists_schedules_and_runs_actions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any]] = []
    monkeypatch.setattr(ControlClient, "list_schedules", lambda self: [SAMPLE])
    monkeypatch.setattr(ControlClient, "run_schedule_now",
                        lambda self, sid: calls.append(("run", sid)) or {"schedule_id": sid, "run_id": "run_9"})
    monkeypatch.setattr(ControlClient, "delete_schedule", lambda self, sid: calls.append(("delete", sid)) or {})
    monkeypatch.setattr(ControlClient, "update_schedule", lambda self, sid, **f: calls.append(("patch", (sid, f))) or SAMPLE)
    monkeypatch.setattr(ControlClient, "create_schedule", lambda self, **kw: calls.append(("create", kw)) or SAMPLE)
    at = _page(tmp_path, monkeypatch)
    at.run()
    assert not at.exception, [x.value for x in at.exception]
    assert "Morning gold news" in _text(at) and "Daily at 08:00 IST" in _text(at)
    assert at.dataframe and not any(b.disabled for b in at.button if b.key and b.key.startswith("sched_"))

    at.button(key=f"sched_run_{SID}").click().run()
    assert calls == [("run", SID)] and not at.exception
    assert "Started run run_9" in _text(at)

    at.toggle(key=f"sched_on_{SID}_1").set_value(False).run()
    assert calls[-1] == ("patch", (SID, {"enabled": False}))

    at.button(key=f"sched_del_{SID}").click().run()
    assert ("delete", SID) not in calls  # asks first
    at.button(key=f"sched_yes_{SID}").click().run()
    assert calls[-1] == ("delete", SID)

    at.text_input(key="sched_name").set_value("Weekly AI news")
    at.text_area(key="sched_query").set_value("Summarize AI news")
    at.selectbox(key="sched_freq").select("weekly")
    at.run()
    assert at.selectbox(key="sched_wd") is not None
    at.button(key="sched_create").click().run()
    kind, kw = calls[-1]
    assert kind == "create" and kw["frequency"] == "weekly" and kw["weekday"] == 0 and kw["hour"] == 8
    assert kw["timezone"] == "Asia/Kolkata" and kw["name"] == "Weekly AI news"


def test_page_create_validation_error_is_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[Any] = []
    monkeypatch.setattr(ControlClient, "list_schedules", lambda self: [])
    monkeypatch.setattr(ControlClient, "create_schedule", lambda self, **kw: created.append(kw) or SAMPLE)
    at = _page(tmp_path, monkeypatch)
    at.run()
    assert "No schedules yet" in _text(at)
    at.button(key="sched_create").click().run()
    assert created == [] and any("name is required" in str(x.value) for x in at.error)


def test_demo_mode_locks_writes_and_masks_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = {**SAMPLE, "query": "use Bearer abcdefghijklmnop1234567890 token"}
    monkeypatch.setattr(ControlClient, "list_schedules", lambda self: [secret])
    at = _page(tmp_path, monkeypatch, demo=True)
    at.run()
    assert not at.exception
    assert "abcdefghijklmnop1234567890" not in json.dumps([c.value for c in at.markdown]) + str(at.dataframe[0].value)
    for key in (f"sched_run_{SID}", f"sched_del_{SID}", "sched_create"):
        assert at.button(key=key).disabled
    assert at.toggle(key=f"sched_on_{SID}_1").disabled
