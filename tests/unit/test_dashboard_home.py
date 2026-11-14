"""Dashboard home: no Quick Actions; tool usage rows from real stats."""

from __future__ import annotations

from pathlib import Path

import deep_research
from deep_research.dashboard.core import tool_usage_rows

APP = str(Path(deep_research.__file__).resolve().parent / "dashboard" / "app.py")


def test_page_dashboard_source_has_no_quick_actions() -> None:
    text = Path(APP).read_text(encoding="utf-8")
    assert "Quick Actions" not in text
    assert "Upload Document" not in text
    assert "View Knowledge Base" not in text
    assert "Start New Research" not in text  # qa title; banner still has lowercase "Start new research"
    assert "Research Capabilities" not in text
    assert "Welcome to Agentic Deep Research" in text
    assert "Tool usage" in text


def test_tool_usage_rows_match_stats_and_default_to_zero() -> None:
    catalog = [
        {"name": "Web Search", "icon": "🌐", "detail": "search", "state": "on"},
        {"name": "Academic Search", "icon": "🎓", "detail": "papers", "state": "on", "tool": "academic_search"},
        {"name": "Document Analysis", "icon": "📄", "detail": "pdfs", "state": "on"},
        {"name": "OCR", "icon": "🔤", "detail": "local", "state": "on"},
    ]
    stats = [
        {"tool": "live_web_search", "calls": 10, "success_rate": 0.9, "avg_latency_ms": 100.0, "last_error": None},
        {"tool": "web_search", "calls": 2, "success_rate": 0.5, "avg_latency_ms": 50.0, "last_error": None},
        {"tool": "academic_search", "calls": 1, "success_rate": 1.0, "avg_latency_ms": 20.0, "last_error": None},
        {"tool": "document_parser", "calls": 4, "success_rate": 0.75, "avg_latency_ms": 30.0, "last_error": None},
        {"tool": "pdf_reader", "calls": 1, "success_rate": 1.0, "avg_latency_ms": 40.0, "last_error": None},
    ]
    rows = {r["name"]: r for r in tool_usage_rows(catalog, stats)}
    assert rows["Web Search"]["calls"] == 12
    assert rows["Web Search"]["usage"] == "12 calls · 83% success"
    assert rows["Academic Search"]["calls"] == 1
    assert rows["Document Analysis"]["calls"] == 5
    assert rows["OCR"]["calls"] == 0
    assert rows["OCR"]["usage"] == "0 calls · not used yet"
