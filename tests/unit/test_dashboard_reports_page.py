"""Dashboard demo-gap fixes: per-format downloads, Reports page, version source, health token, counts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_research.dashboard.core import APP_VERSION, build_info
from deep_research.dashboard.trust import (
    TEST_COUNTS_COMMAND,
    mask_share_url,
    read_system_health,
    render_system_html,
    trace_notice,
)

from tests.unit.test_dashboard_assistant import APP, REPORT, _setup

TOKEN = "unit-test-control-token-0123456789"


def _text(at) -> str:
    return " ".join(m.value for m in at.markdown) + " " + " ".join(c.value for c in at.caption)


def _saved_run(run_id: str, objective: str, finished: str, publication: dict | None = None) -> dict:
    report = {
        "content": f"## {objective}\n\nX grew [1].\n\n## Sources\n\n[1] S - https://example.org",
        "citations": [{"number": 1, "title": "S", "url": "https://example.org"}],
    }
    if publication is not None:
        report["publication"] = publication
    return {
        "run_id": run_id,
        "status": "completed",
        "created_at": finished,
        "finished_at": finished,
        "params": {"objective": objective, "mode": "offline"},
        "result": {"report": report},
    }


def _health_values(monkeypatch: pytest.MonkeyPatch, **env: str) -> dict[str, str]:
    monkeypatch.setenv("DEEP_RESEARCH_DISABLE_DOTENV", "1")
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    monkeypatch.delenv("DEEP_RESEARCH_API_TOKEN_TENANTS", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    health = read_system_health()
    return {row["name"]: row["value"] for row in health["rows"]}


def test_build_info_version_comes_from_package_metadata() -> None:
    """A stale research API /version must not move the sidebar/Settings version."""
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"app_name": "Agentic Deep Research", "version": "1.2.0", "environment": "test"},
        )

    info = build_info(transport=httpx.MockTransport(handler))
    assert info["version"] == APP_VERSION
    assert APP_VERSION != "1.2.0"
    from importlib.metadata import version

    assert APP_VERSION == version("agentic_deep_research")


def test_read_system_health_reports_legacy_token_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _health_values(monkeypatch, DEEP_RESEARCH_CONTROL_TOKEN=TOKEN)
    assert values["Legacy control token"] == "allowed"
    rendered = render_system_html(
        {"rows": [{"name": "Legacy control token", "value": values["Legacy control token"], "detail": ""}]},
        {"available": False, "reason": "no generated test-count file"},
    )
    assert TOKEN not in rendered


def test_read_system_health_refuses_legacy_token_when_tenants_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = _health_values(
        monkeypatch,
        DEEP_RESEARCH_CONTROL_TOKEN=TOKEN,
        DEEP_RESEARCH_API_TOKEN_TENANTS=json.dumps({TOKEN: {"tenant_id": "t1", "user_id": "u1"}}),
    )
    assert values["Legacy control token"] == "refused"


def test_read_system_health_reports_off_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _health_values(monkeypatch)
    assert values["Legacy control token"] == "off"


def test_missing_test_counts_point_at_the_populate_command() -> None:
    rendered = render_system_html(
        {"rows": [{"name": "Tenant mode", "value": "on", "detail": ""}]},
        {"available": False, "reason": "no generated test-count file"},
    )
    assert "Run pytest to populate" in rendered
    assert TEST_COUNTS_COMMAND in rendered
    assert "not available — no generated test-count file" not in rendered


def test_mask_share_url_hides_the_token() -> None:
    masked = mask_share_url("https://example.test/s/abc123secrettoken?expires=1&token=zzz")
    assert "abc123secrettoken" not in masked
    assert "zzz" not in masked
    assert masked.startswith("https://example.test/s/")
    assert "•" in masked


def test_trace_notice_is_explicit_when_nothing_was_recorded() -> None:
    disabled = trace_notice(False, 0)
    assert disabled.startswith("No trace for this run")
    assert "not enabled" in disabled
    empty = trace_notice(True, 0)
    assert empty.startswith("No trace for this run")
    assert "no spans were recorded" in empty
    assert trace_notice(True, 3) == ""


def test_report_page_has_one_download_per_format_and_no_dead_port(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    _setup(tmp_path, monkeypatch)
    at = testing.AppTest.from_file(APP, default_timeout=30)
    at.query_params.update({"page": "researches", "run": "tea1", "view": "report"})
    at.run()
    assert not at.exception, [e.value for e in at.exception]

    labels = [d.label for d in at.download_button] + [b.label for b in at.button if b.label.startswith("⤓")]
    for expected in ("⤓ PDF", "⤓ Word", "⤓ Slides", "⤓ JSON", "⤓ Markdown", "⤓ HTML"):
        assert expected in labels, labels
    # The old single "Format" selectbox is gone: each format is its own button.
    assert not any(s.label == "Format" for s in at.selectbox)
    # The dead :8765 preview link is gone; the preview is rendered in-page.
    assert "8765" not in _text(at)
    assert not any("8765" in label for label in labels)
    assert any("HTML preview" in expander.label for expander in at.expander)

    # Clicking a download must not error or rebuild the page.
    at.download_button[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    after = [d.label for d in at.download_button] + [b.label for b in at.button if b.label.startswith("⤓")]
    assert all(expected in after for expected in ("⤓ PDF", "⤓ HTML")), after


def test_reports_page_lists_runs_statuses_and_downloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    _setup(tmp_path, monkeypatch)
    from deep_research.dashboard.core import RunStore

    runs = RunStore(tmp_path / "runs")
    runs.save(_saved_run("verified1", "Verified reactor study", "2026-11-01T10:00:00+00:00", {"status": "verified"}))
    runs.save(_saved_run("blocked1", "Blocked drug claim", "2026-11-02T10:00:00+00:00", {"status": "blocked"}))

    at = testing.AppTest.from_file(APP, default_timeout=30)
    at.query_params.update({"page": "reports"})
    at.run()
    assert not at.exception, [e.value for e in at.exception]

    text = _text(at)
    assert "Verified reactor study" in text
    assert "Blocked drug claim" in text
    assert "Verified" in text and "Blocked" in text
    labels = [d.label for d in at.download_button] + [b.label for b in at.button if b.label.startswith("⤓")]
    assert len(labels) == 6, labels
    for expected in ("⤓ PDF", "⤓ Word", "⤓ Slides", "⤓ JSON", "⤓ Markdown", "⤓ HTML"):
        assert expected in labels
    assert "8765" not in text


def test_reports_page_empty_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    _setup(tmp_path, monkeypatch)
    # Move the only run out of the terminal state so the Reports page has nothing to list.
    from deep_research.dashboard.core import RunStore

    runs = RunStore(tmp_path / "runs")
    run = json.loads((tmp_path / "runs" / "tea1.json").read_text(encoding="utf-8"))
    run["status"] = "running"
    runs.save(run)
    at = testing.AppTest.from_file(APP, default_timeout=30)
    at.query_params.update({"page": "reports"})
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    messages = " ".join(i.value for i in at.info) + " " + " ".join(m.value for m in at.markdown)
    assert "No completed reports yet" in messages
    assert list(at.download_button) == [] and not [b for b in at.button if b.label.startswith("⤓")]