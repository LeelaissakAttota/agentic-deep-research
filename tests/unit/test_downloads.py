"""Report downloads: one format at a time, HTML in the export panel, run log for runs without a report. No network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_research.cli import build_parser
from deep_research.dashboard.core import RunStore, run_log_bytes

ROOT = Path(__file__).resolve().parents[2]
REPORT = {"content": "## A\n\nX grew [1].\n\n## Sources\n\n[1] S - https://a.org",
          "citations": [{"number": 1, "title": "S", "url": "https://a.org"}]}


def test_run_log_bytes_is_redacted_json() -> None:
    run = {"run_id": "r1", "status": "failed", "error": "boom api_key=sk-or-v1-abcdefghijklmnop",
           "steps": [{"kind": "planning"}]}
    data = json.loads(run_log_bytes(run))
    assert data["run_id"] == "r1" and data["status"] == "failed" and data["steps"] == [{"kind": "planning"}]
    assert "sk-or-v1-abcdefghijklmnop" not in run_log_bytes(run).decode("utf-8")


def test_cli_accepts_html_export() -> None:
    args = build_parser().parse_args(["run", "q", "--export", "html"])
    assert args.export == ["html"]


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run: dict) -> object:
    testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("DEEP_RESEARCH_DASHBOARD_DIR", str(tmp_path))
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_URL", "http://127.0.0.1:9")
    RunStore(tmp_path).save(run)
    at = testing.AppTest.from_file(str(ROOT / "src/deep_research/dashboard/app.py"), default_timeout=30)
    at.query_params.update({"page": "researches", "run": run["run_id"], "view": "report"})
    at.run()
    assert not at.exception
    return at


def test_failed_run_offers_run_log_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(tmp_path, monkeypatch, {"run_id": "f1", "status": "failed", "created_at": "2026-11-13T02:00:00+00:00",
                                      "params": {"objective": "Q", "mode": "live"}, "error": "timeout"})
    labels = [b.proto.label for b in at.get("download_button")]
    assert "⤓ Run log (JSON)" in labels


def test_report_page_has_html_and_builds_one_format(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(tmp_path, monkeypatch, {"run_id": "c1", "status": "completed", "created_at": "2026-11-13T02:00:00+00:00",
                                      "params": {"objective": "Q", "mode": "live"}, "result": {"report": REPORT}})
    fmt = next(s for s in at.selectbox if s.label == "Format")
    assert "html" in fmt.options or "HTML" in fmt.options
    assert len(at.get("download_button")) <= 2  # one export button (+ Share tab HTML), not five
