"""Topbar bell notifications + live process indicator (no person/account icon)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import deep_research
from deep_research.assistant.notes import NotesService
from deep_research.dashboard.core import (
    Prefs,
    RunStore,
    build_header_activity,
    build_header_notifications,
)

# Resolve the real dashboard script via the installed package (avoids the nested src/src copy
# that pythonpath=["src", ...] can make test_dashboard_assistant.APP point at).
APP = str(Path(deep_research.__file__).resolve().parent / "dashboard" / "app.py")


def test_header_helpers_list_reminders_notes_version_and_activity() -> None:
    due = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="minutes")
    reminders = [{"text": "Re-check SMR costs", "due": due, "overdue": True, "run_id": "r1", "done": False}]
    notes = [{"text": "Follow up on coral heatwave section", "run_id": "r2",
              "updated_at": "2026-11-05T10:00:00+00:00", "created_at": "2026-11-05T10:00:00+00:00"}]
    waiting = [{"run_id": "r3", "status": "waiting_approval", "pending_approvals": [{"id": 1}],
                "params": {"objective": "Approve the plan for tea health"}}]
    items = build_header_notifications(
        reminders=reminders, notes=notes, version="1.2.0", last_seen_version="1.0.0", waiting_runs=waiting)
    kinds = [i["kind"] for i in items]
    assert kinds == ["version", "reminder", "note", "approval"]
    assert items[0]["title"] == "Agentic Deep Research v1.2.0 released"
    assert "ack_version=1.2.0" in items[0]["href"]
    assert "Re-check SMR costs" in items[1]["title"] and "Overdue" in items[1]["detail"]
    assert "coral heatwave" in items[2]["title"]
    assert items[3]["title"].startswith("Needs approval:")
    assert build_header_notifications(
        reminders=[], notes=[], version="1.2.0", last_seen_version="1.2.0", waiting_runs=[]) == []

    active = build_header_activity([
        {"run_id": "a", "status": "running", "params": {"objective": "What are SMR risks?"}},
        {"run_id": "b", "status": "waiting_approval", "pending_approvals": [1],
         "params": {"objective": "Coral reefs heatwave impacts"}},
        {"run_id": "c", "status": "completed", "params": {"objective": "done"}},
    ])
    assert [x["label"] for x in active] == [
        "Research running: What are SMR risks?",
        "Waiting for approval: Coral reefs heatwave impacts",
    ]
    assert build_header_activity([{"run_id": "c", "status": "completed", "params": {"objective": "x"}}]) == []


def test_prefs_tracks_last_seen_version(tmp_path: Path) -> None:
    prefs = Prefs(tmp_path / "prefs.json")
    assert prefs.load()["last_seen_version"] == ""
    prefs.save(last_seen_version="1.2.0")
    assert prefs.load()["last_seen_version"] == "1.2.0"


def test_topbar_replaces_person_with_activity_and_lists_bell_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    from tests.unit.test_dashboard_assistant import _setup

    assert "src/src/" not in APP.replace("\\", "/")
    assert "👤" not in Path(APP).read_text(encoding="utf-8")

    store = _setup(tmp_path, monkeypatch)
    monkeypatch.setenv("DEEP_RESEARCH_MEMORY_DIR", str(tmp_path / "mem"))
    svc = NotesService(store)
    svc.add_reminder("Call about version notice", datetime.now(timezone.utc) + timedelta(days=1))
    svc.add_note("tea1", "Message about the tea report")
    Prefs(tmp_path / "runs" / "prefs.json").save(last_seen_version="")  # force version notice
    RunStore(tmp_path / "runs").save({
        "run_id": "live1", "status": "running", "created_at": "2026-11-05T10:00:00+00:00",
        "params": {"objective": "Ongoing coral research question", "mode": "offline"},
    })

    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = "dashboard"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    html = " ".join(m.value for m in at.markdown)
    assert "👤" not in html
    assert "Account and API keys" not in html
    assert "act-ico" in html and "busy" in html
    assert "class='face'" in html and "class='eye'" in html and "orbit" not in html
    src = Path(APP).read_text(encoding="utf-8")
    assert "face-blink" in src and "face-glance" in src and "prefers-reduced-motion" in src
    assert "fill='#000'" in html and "fill='#fff'" in html
    icon = html[html.index("<svg class='face'"):]
    icon = icon[: icon.index("</svg>")]
    assert "#6d5a9a" not in icon and "#fdf3ec" not in icon and "stroke=" not in icon and icon.count("class='eye'") == 2
    assert "Process activity" in html
    assert "Research running: Ongoing coral research question" in html
    assert "Notifications" in html
    assert "Call about version notice" in html
    assert "Message about the tea report" in html
    assert "Agentic Deep Research v" in html and "released" in html


def test_prefs_default_mode_follows_server_mode(tmp_path: Path) -> None:
    from deep_research.dashboard.core import Prefs

    assert Prefs(tmp_path / "a.json", default_mode="live").load()["default_mode"] == "live"
    assert Prefs(tmp_path / "b.json").load()["default_mode"] == "offline"
    saved = Prefs(tmp_path / "c.json", default_mode="live")
    saved.save(default_mode="offline")
    assert Prefs(tmp_path / "c.json", default_mode="live").load()["default_mode"] == "offline"


def test_app_version_matches_package() -> None:
    from importlib.metadata import version

    from deep_research.dashboard.core import APP_VERSION

    assert APP_VERSION == version("agentic_deep_research")
