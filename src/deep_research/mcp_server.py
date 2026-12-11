"""Minimal opt-in MCP stdio server over JSON-RPC 2.0.

Read-only by default. It exposes RAG retrieval and saved-report access to an
MCP client without opening a socket or reading credentials from the shell.
Write tools (``rag_backfill``) require ``ADR_MCP_WRITE=true``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from deep_research.dashboard.core import RunStore
from deep_research.rag.config import RagSettings
from deep_research.rag.service import build_service

PROTOCOL_VERSION = "2025-06-18"
READ_ONLY_TOOLS = (
    {
        "name": "rag_search",
        "description": "Hybrid BM25+vector search over indexed reports (advisory).",
        "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "k": {"type": "integer"}}, "required": ["query"]},
    },
    {
        "name": "list_runs",
        "description": "List saved research runs (run_id, status, objective).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_report",
        "description": "Read one saved report by run id.",
        "inputSchema": {"type": "object", "properties": {"run_id": {"type": "string"}}, "required": ["run_id"]},
    },
    {"name": "rag_status", "description": "Resolved RAG index and embedding status.", "inputSchema": {"type": "object", "properties": {}}},
)
WRITE_TOOLS = (
    {
        "name": "rag_backfill",
        "description": "Reindex saved reports (write; requires ADR_MCP_WRITE=true).",
        "inputSchema": {"type": "object", "properties": {"force": {"type": "boolean"}}},
    },
)


def enabled() -> bool:
    return os.environ.get("ADR_MCP_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")


def write_enabled() -> bool:
    return os.environ.get("ADR_MCP_WRITE", "false").strip().lower() in ("1", "true", "yes", "on")


def _store() -> RunStore:
    folder = Path(os.environ.get("DEEP_RESEARCH_DASHBOARD_DIR") or Path.cwd() / "dashboard_runs")
    return RunStore(folder)


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments or {}
    if name == "rag_search":
        query = str(args.get("query") or "")
        service = build_service()
        if service is None:
            return {"error": "RAG is not available (ADR_RAG_ENABLED / rag extra)"}
        k = args.get("k")
        hits = service.search(query, k=int(k) if isinstance(k, int) else None)
        return {
            "hits": [
                {
                    "text": h.chunk.text,
                    "run_id": h.chunk.run_id,
                    "kind": h.chunk.kind,
                    "source_id": h.chunk.source_id,
                    "score": round(float(h.score), 6),
                }
                for h in hits
            ]
        }
    if name == "list_runs":
        return {
            "runs": [
                {"run_id": r.get("run_id"), "status": r.get("status"), "objective": (r.get("params") or {}).get("objective")}
                for r in _store().list()
            ]
        }
    if name == "get_report":
        run = _store().get(str(args.get("run_id") or ""))
        if not run:
            return {"error": "run not found"}
        result = run.get("result")
        report = result.get("report") if isinstance(result, dict) else None
        return {"report": report} if isinstance(report, dict) else {"error": "run has no report"}
    if name == "rag_status":
        from deep_research.rag.service import status

        return {"status": status(RagSettings())}
    if name == "rag_backfill":
        if not write_enabled():
            return {"error": "write tools disabled (set ADR_MCP_WRITE=true)"}
        from deep_research.cli import rag_backfill

        return {"exit_code": rag_backfill(str(args.get("runs_dir") or None), force=bool(args.get("force")))}
    return {"error": f"unknown tool: {name}"}


def handle(message: dict[str, Any]) -> dict[str, Any] | None:
    method = str(message.get("method") or "")
    msg_id = message.get("id")
    if method.startswith("notifications/"):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agentic-deep-research", "version": "1.3.0"},
            },
        }
    if method == "tools/list":
        tools = list(READ_ONLY_TOOLS) + (list(WRITE_TOOLS) if write_enabled() else [])
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools}}
    if method == "tools/call":
        raw_params = message.get("params")
        params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
        payload = call_tool(str(params.get("name") or ""), params.get("arguments") if isinstance(params.get("arguments"), dict) else {})
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}]},
        }
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "method not found"}}


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    if not enabled():
        print("MCP server disabled (set ADR_MCP_ENABLED=true)", file=sys.stderr)
        return 2
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}), flush=True)
            continue
        if not isinstance(message, dict):
            continue
        reply = handle(message)
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=False, default=str), flush=True)
    return 0
