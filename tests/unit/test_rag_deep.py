"""Phase 11–14: RAG onboarding, richer chunks, prior-work context and MCP tools."""

from __future__ import annotations

import json
from types import SimpleNamespace

from deep_research.mcp_server import READ_ONLY_TOOLS, handle
from deep_research.rag.chunking import chunk_report


def _report() -> dict:
    return {
        "title": "Old study",
        "content": "## Findings\n\nPrior evidence supports cooling [1].\n\n## Sources\n\n[1] S - https://a.org",
        "citations": [
            {
                "number": 1,
                "title": "S",
                "url": "https://a.org",
                "source_id": "s1",
                "credibility": {"score": 0.9},
                "retrieved_at": "2026-01-01T00:00:00Z",
            }
        ],
    }


def test_chunks_keep_provenance_metadata() -> None:
    chunks = chunk_report("run1", _report())
    assert chunks and all(c.source_id == "s1" for c in chunks if c.citations)
    assert all(c.credibility == 0.9 for c in chunks if c.citations)
    assert all(c.freshness.startswith("2026-01-01") for c in chunks if c.citations)
    assert all(hasattr(c, "run_id") for c in chunks)


def test_mcp_tools_list_is_read_only_by_default(monkeypatch) -> None:
    monkeypatch.delenv("ADR_MCP_WRITE", raising=False)
    reply = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = [tool["name"] for tool in reply["result"]["tools"]]
    assert "rag_search" in names and "list_runs" in names
    assert "rag_backfill" not in names
    assert len(READ_ONLY_TOOLS) == 4


def test_mcp_initialize_and_unknown_method() -> None:
    init = handle({"jsonrpc": "2.0", "id": 2, "method": "initialize"})
    assert init["result"]["serverInfo"]["name"] == "agentic-deep-research"
    bad = handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})
    assert bad["error"]["code"] == -32601
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_mcp_rag_search_returns_advisory_hits(monkeypatch) -> None:
    import deep_research.mcp_server as mcp

    from deep_research.rag.chunking import Chunk

    chunk = Chunk(chunk_id="c1", run_id="run1", kind="report", ord=0, text="Prior evidence", citations=[1], source_id="s1", credibility=0.9)

    class FakeService:
        def search(self, query, k=None):
            return [SimpleNamespace(chunk=chunk, score=0.75)]

    monkeypatch.setattr(mcp, "build_service", lambda: FakeService())
    reply = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "rag_search", "arguments": {"query": "cooling"}}})
    payload = json.loads(reply["result"]["content"][0]["text"])
    assert payload["hits"][0]["run_id"] == "run1"
    assert payload["hits"][0]["source_id"] == "s1"
