"""Phase 2 honesty checks: offline synthetic labelling and live citation fields.

These tests keep the two requirements that must not regress:

* offline mode still ships the fixture, but labels it ``SYNTHETIC — not about
  <question>`` in the report metadata/content;
* a fetched source keeps its URL, excerpt/quote/snippet and ``retrieved_at``
  in the citation, and the rendered line carries the access date.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from deep_research.api.research_service import ResearchApplication, ResearchSubmission
from deep_research.core.agents.report_agent import _CitationBuilder, _citation_line
from deep_research.core.config import Settings
from deep_research.persistence.factory import build_ephemeral_session_repository


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_citation_builder_keeps_url_quote_snippet_and_retrieved_at() -> None:
    builder = _CitationBuilder()
    source = {
        "source_id": "src-1",
        "title": "Gold price overview",
        "url": "https://example.com/gold",
        "retrieved_at": "2026-12-12T10:00:00Z",
        "excerpt": "Gold is a commodity with a long history.",
        "provider": "wikipedia",
        "source_type": "web",
    }
    builder.map_sources([source])
    citation = builder.citations[0]
    assert citation["url"] == "https://example.com/gold"
    assert citation["retrieved_at"] == "2026-12-12T10:00:00Z"
    assert citation["quote"] == "Gold is a commodity with a long history."
    assert citation["snippet"] == citation["quote"]
    assert citation["excerpt"] == citation["quote"]
    line = _citation_line(citation)
    assert "https://example.com/gold" in line
    assert "accessed 2026-12-12" in line


def test_offline_report_is_synthetic_not_about_question() -> None:
    app = ResearchApplication(
        Settings(_env_file=None),
        session_repository=build_ephemeral_session_repository(),
    )
    resp = run(app.submit(ResearchSubmission(objective="Explain photosynthesis")))
    report = resp.report
    assert report is not None
    assert report.get("synthetic") is True
    content = str(report.get("content") or "")
    metadata = json.dumps(report.get("metadata") or {}, ensure_ascii=False)
    assert "SYNTHETIC" in content or "SYNTHETIC" in metadata
    assert "not about Explain photosynthesis" in content or "not about Explain photosynthesis" in metadata
