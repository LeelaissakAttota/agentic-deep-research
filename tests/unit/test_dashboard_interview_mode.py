"""Interview readiness: demo-mode prefs/helpers, masking, honest status, tour and verification panel.

The helpers live in ``core.py`` (no Streamlit runtime); a couple of AppTest checks cover the
wiring that can only be seen once the script renders.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from deep_research.dashboard import core
from deep_research.dashboard.core import (
    DEMO_BADGE,
    HONEST_STATUS_LINE,
    INTERVIEW_TOUR_STEPS,
    MODEL_POLICY_DOC,
    NOT_RECORDED,
    TEST_SUITE_LINE,
    Prefs,
    demo_mode_enabled,
    model_policy_line,
    sanitize_text,
    verification_stats,
)

APP = str(Path(core.__file__).resolve().parent / "app.py")


# ----- preferences / state ------------------------------------------------------------------------

def test_prefs_demo_mode_defaults_off_and_roundtrips(tmp_path: Path) -> None:
    path = tmp_path / "prefs.json"
    prefs = Prefs(path)
    assert prefs.load()["demo_mode"] is False
    assert demo_mode_enabled(prefs) is False

    prefs.save(demo_mode=True)
    assert Prefs(path).load()["demo_mode"] is True
    assert demo_mode_enabled(Prefs(path)) is True

    prefs.save(demo_mode=False)
    assert demo_mode_enabled(Prefs(path)) is False


def test_demo_mode_enabled_is_persistence_safe() -> None:
    path = Path("/nonexistent/dashboard/prefs.json")
    assert demo_mode_enabled(Prefs(path)) is False  # missing / unreadable file -> unlocked

    assert demo_mode_enabled({"demo_mode": True}) is True
    assert demo_mode_enabled({"demo_mode": "true"}) is False
    assert demo_mode_enabled({"demo_mode": 1}) is False
    assert demo_mode_enabled({"default_mode": "live"}) is False
    assert demo_mode_enabled(None) is False
    assert demo_mode_enabled("yes") is False


def test_demo_mode_enabled_survives_legacy_prefs_file(tmp_path: Path) -> None:
    path = tmp_path / "prefs.json"
    path.write_text('{"default_mode": "live"}', encoding="utf-8")
    assert Prefs(path).load()["demo_mode"] is False
    path.write_text("{bad", encoding="utf-8")
    assert demo_mode_enabled(Prefs(path)) is False


# ----- masking ------------------------------------------------------------------------------------

def test_sanitize_text_is_identity_when_demo_off() -> None:
    raw = (r"failed at C:\Users\leela\Desktop\x.json  "
           r"http://admin:secret@example.org/share/abc?token=abc123  "
           r"Authorization: Bearer abcdef1234567890  key sk-or-v1-abcdefghijk")
    assert sanitize_text(raw) == raw
    assert sanitize_text(raw, demo_mode=False) == raw


def test_sanitize_text_masks_paths_tokens_and_credentials() -> None:
    raw = (r"failed at C:\Users\leela\Desktop\x.json  "
           r"http://admin:secret@example.org/share/abc?token=S3cr3tToken123  "
           r"Authorization: Bearer abcdef1234567890  key sk-or-v1-abcdefghijk  "
           r"home /home/alice/data/x.json")
    masked = sanitize_text(raw, demo_mode=True)
    for needle in ("leela", "admin:secret", "S3cr3tToken123", "abcdef1234567890", "sk-or-v1-abcdefghijk", "alice"):
        assert needle not in masked, needle
    assert r"C:\Users\***" in masked
    assert "C:/Users/***" in sanitize_text(r"oops C:/Users/leela/secret.txt", demo_mode=True)
    assert "http://***@example.org" in masked
    assert "token=***" in masked
    assert "Bearer ***" in masked
    assert "/home/***" in masked


# ----- honest status ------------------------------------------------------------------------------

def test_model_policy_line_is_derived_with_doc_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    line = model_policy_line()
    assert "provider health" in line and MODEL_POLICY_DOC in line
    assert "only free models are used" not in line

    monkeypatch.setattr(core, "provider_health", lambda *_a, **_k: [])
    fallback = model_policy_line()
    assert "not confirmed" in fallback and MODEL_POLICY_DOC in fallback


def test_honest_status_line() -> None:
    assert HONEST_STATUS_LINE == "28/28 tasks implemented · 56 High CVEs documented"
    src = Path(APP).read_text(encoding="utf-8")
    for stale in ("100% capabilities shipped", "capabilities shipped", "only free models are used", "Free-model guard: on"):
        assert stale not in src, stale


# ----- Interview Tour structure -------------------------------------------------------------------

def test_interview_tour_steps_structure() -> None:
    assert len(INTERVIEW_TOUR_STEPS) == 8
    assert all(page and title.strip() and point.strip() for page, title, point in INTERVIEW_TOUR_STEPS)
    titles = [title for _, title, _ in INTERVIEW_TOUR_STEPS]
    for expected in ("Dashboard", "New Research", "Live View", "Report", "Knowledge Base", "Sources + Tools",
                     "Identity & Learning", "Settings"):
        assert any(expected in title for title in titles), expected


# ----- Verification / Evidence panel data ---------------------------------------------------------

def test_verification_stats_is_defensive_on_empty_data() -> None:
    v = verification_stats({})
    for key in ("claims", "evidence_ids", "sources", "verdicts", "support", "contradictions", "external_api_calls"):
        assert v[key] == NOT_RECORDED, key
    assert v["cost"] == "₹0 in offline mode"
    assert v["test_suite"] == TEST_SUITE_LINE


def test_verification_stats_reads_real_report_data() -> None:
    report: dict[str, Any] = {
        "claims": [{"text": "x", "evidence_ids": ["e1", "e2"]}],
        "evidence_gathered": ["e1", "e2", "e3"],
        "citations": [{"number": 1, "title": "A", "url": "https://a.org"}],
        "verification": {"support_score": 0.75, "methods": ["heuristic"],
                         "claims": [{"claim": "x", "verdict": "supported", "citations": [1]}]},
    }
    run = {"params": {"mode": "offline"},
           "result": {"report": report, "runtime": {"usage": {"external_api_calls": 2, "tool_calls": 1}}}}
    v = verification_stats(run)
    assert (v["claims"], v["evidence_ids"], v["sources"]) == ("1", "3", "1")
    assert (v["verdicts"], v["support"], v["contradictions"]) == ("1", "75%", "0")
    assert v["external_api_calls"] == "2"
    assert v["cost"] == "₹0 in offline mode"


def test_verification_stats_prefers_scores_and_live_cost_estimate() -> None:
    report = {"claim_scores": [{"text": "a"}, {"text": "b"}], "claims": [{"text": "old"}]}
    run = {"params": {"mode": "live"}, "result": {"runtime": {"cost_estimate": {"total": 0.0123, "currency": "USD"}}}}
    v = verification_stats(run, report)
    assert v["claims"] == "2"  # claim_scores take precedence over engine claims
    assert v["cost"] == "USD 0.0123 (estimated)"
    assert v["external_api_calls"] == NOT_RECORDED


def test_verification_stats_never_raises_on_junk() -> None:
    v = verification_stats({"result": {"runtime": None}, "params": None})  # type: ignore[arg-type]
    assert v["test_suite"] == TEST_SUITE_LINE
    assert v["cost"] == "₹0 in offline mode"


# ----- app wiring (static) ------------------------------------------------------------------------

def test_app_wires_demo_mode_tour_and_verification() -> None:
    src = Path(APP).read_text(encoding="utf-8")
    assert "Interview Tour 🎤" in src and '"interview": page_interview_tour' in src
    assert "page_interview_tour" in src and "Recommended flow: 6–8 minutes" in src
    assert "Interview / Demo Mode" in src and "DEMO_BADGE" in src
    assert "Verification / Evidence" in src and "verification_stats" in src
    assert src.count("disabled=DEMO") >= 10
    assert "st.code(sanitize_text(" in src
    assert "safe_error(exc)" in src


# ----- AppTest smoke (offline) --------------------------------------------------------------------

def test_interview_tour_page_renders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    from tests.unit.test_dashboard_assistant import _setup

    _setup(tmp_path, monkeypatch)
    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = "interview"
    at.run()
    assert not at.exception, [err.value for err in at.exception]
    text = " ".join(m.value for m in at.markdown)
    assert "Interview Tour" in text and "Recommended flow: 6–8 minutes" in text
    for _, title, _ in INTERVIEW_TOUR_STEPS:
        # Titles are HTML-escaped by the page's e() helper before rendering.
        assert title.replace("&", "&amp;") in text, title


def test_demo_mode_badge_and_settings_toggle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    from tests.unit.test_dashboard_assistant import _setup

    _setup(tmp_path, monkeypatch)
    Prefs(tmp_path / "runs" / "prefs.json").save(demo_mode=True)

    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = "dashboard"
    at.run()
    assert not at.exception, [err.value for err in at.exception]
    assert DEMO_BADGE in " ".join(m.value for m in at.markdown)

    settings = testing.AppTest.from_file(APP, default_timeout=60)
    settings.query_params["page"] = "settings"
    settings.run()
    assert not settings.exception, [err.value for err in settings.exception]
    toggle = next(t for t in settings.toggle if t.label == "Interview / Demo Mode")
    assert toggle.value is True
    mode = next(s for s in settings.selectbox if s.label == "Default research mode")
    assert mode.value == "offline"
