"""Synthetic tools used by offline demo runs only.

These tools are not real web/document integrations. Identifiers are prefixed
with ``demo_`` so they can never be mistaken for the real ``web_search`` /
``document_reader`` tools, and their outputs say so explicitly. Live mode must
never register or execute them.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field

from deep_research.domain.modality import Modality
from deep_research.tools.definition import ToolCapability, ToolDefinition, ToolInput, ToolOutput
from deep_research.tools.tool import Tool, ToolRequest, ToolResult
DEMO_WEB_SEARCH_TOOL_ID = "demo_web_search"
DEMO_DOCUMENT_READER_TOOL_ID = "demo_document_reader"

#: Also exposed in tool metadata so downstream consumers can refuse demo data.
SYNTHETIC_METADATA = {"synthetic": True, "research_mode": "offline", "network_required": False}


class DemoWebSearchInput(ToolInput):
    query: str
    limit: Optional[int] = 10


class DemoWebSearchOutput(ToolOutput):
    results: List[Dict[str, Any]] = Field(default_factory=list)
    total_results: int = 0
    summary: str = ""
    evidence_ids: list[UUID] = Field(default_factory=list)
    source_ids: list[UUID] = Field(default_factory=list)


class DemoWebSearchTool(Tool):
    """Fake search that returns example.com placeholders. No network access."""

    def __init__(self) -> None:
        self._definition = ToolDefinition(
            identifier=DEMO_WEB_SEARCH_TOOL_ID,
            name="Demo Web Search (synthetic)",
            description="SYNTHETIC DEMO: example.com placeholders, not real web results. No network access.",
            modality=Modality.WEB,
            capabilities=[ToolCapability.SEARCH],
            input_schema=DemoWebSearchInput,
            output_schema=DemoWebSearchOutput,
            cost_class="FREE",
            network_required=False,
            auth_required=False,
            reliability="MEDIUM",
        )

    async def execute(self, request: ToolRequest) -> ToolResult:
        await asyncio.sleep(0.01)
        params = request.parameters
        query = str(params.get("query", ""))
        try:
            limit = int(params.get("limit", 10))
        except (TypeError, ValueError):
            limit = 10
        results = [
            {
                "title": f"[DEMO] Result {i + 1} for '{query}'",
                "url": f"https://example.com/result/{i + 1}",
                "snippet": f"SYNTHETIC DEMO DATA — not a real result for query: {query}",
                "source": "example.com",
                "synthetic": True,
            }
            for i in range(min(max(limit, 0), 3))
        ]
        output = DemoWebSearchOutput(
            results=results,
            total_results=len(results),
            summary=f"SYNTHETIC DEMO: {len(results)} placeholder results for: {query}",
            evidence_ids=[uuid5(NAMESPACE_URL, f"demo:evidence:{item['url']}:{query}") for item in results],
            source_ids=[uuid5(NAMESPACE_URL, f"demo:source:{item['url']}") for item in results],
        )
        return ToolResult(
            success=True,
            output=output,
            tool_name=DEMO_WEB_SEARCH_TOOL_ID,
            execution_time_ms=10.0,
            metadata={"query": query, "limit": limit, **SYNTHETIC_METADATA},
        )

    async def health_check(self) -> bool:
        return True

    @property
    def name(self) -> str:
        return DEMO_WEB_SEARCH_TOOL_ID

    def get_definition(self) -> ToolDefinition:
        return self._definition


class DemoDocumentReaderInput(ToolInput):
    document_path: str
    extract_text: bool = True


class DemoDocumentReaderOutput(ToolOutput):
    text_content: str = ""
    page_count: int = 0
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DemoDocumentReaderTool(Tool):
    """Fake document reader that returns placeholder text. No file is opened."""

    def __init__(self) -> None:
        self._definition = ToolDefinition(
            identifier=DEMO_DOCUMENT_READER_TOOL_ID,
            name="Demo Document Reader (synthetic)",
            description="SYNTHETIC DEMO: placeholder document text, not extracted from any file.",
            modality=Modality.DOCUMENT,
            capabilities=[ToolCapability.READ, ToolCapability.EXTRACT],
            input_schema=DemoDocumentReaderInput,
            output_schema=DemoDocumentReaderOutput,
            cost_class="FREE",
            network_required=False,
            auth_required=False,
            reliability="HIGH",
        )

    async def execute(self, request: ToolRequest) -> ToolResult:
        await asyncio.sleep(0.01)
        params = request.parameters
        document_path = str(params.get("document_path", ""))
        extract_text = bool(params.get("extract_text", True))
        output = DemoDocumentReaderOutput(
            text_content=(
                f"SYNTHETIC DEMO DATA — placeholder text for: {document_path}\n"
                "No document was opened and no facts were extracted."
            ),
            page_count=2,
            metadata={"document_path": document_path, "extract_text": extract_text, **SYNTHETIC_METADATA},
        )
        return ToolResult(
            success=True,
            output=output,
            tool_name=DEMO_DOCUMENT_READER_TOOL_ID,
            execution_time_ms=15.0,
            metadata={"document_path": document_path, **SYNTHETIC_METADATA},
        )

    async def health_check(self) -> bool:
        return True

    @property
    def name(self) -> str:
        return DEMO_DOCUMENT_READER_TOOL_ID

    def get_definition(self) -> ToolDefinition:
        return self._definition


DEMO_TOOL_IDS = frozenset({DEMO_WEB_SEARCH_TOOL_ID, DEMO_DOCUMENT_READER_TOOL_ID})

# Backwards-compatible aliases for callers that used the old (pre-H1) names.
# The identifiers above are what the tools report at runtime.
FakeWebSearchTool = DemoWebSearchTool
FakeDocumentReaderTool = DemoDocumentReaderTool
FakeWebSearchInput = DemoWebSearchInput
FakeWebSearchOutput = DemoWebSearchOutput
FakeDocumentReaderInput = DemoDocumentReaderInput
FakeDocumentReaderOutput = DemoDocumentReaderOutput

__all__ = [
    "DEMO_WEB_SEARCH_TOOL_ID",
    "DEMO_DOCUMENT_READER_TOOL_ID",
    "DEMO_TOOL_IDS",
    "SYNTHETIC_METADATA",
    "DemoWebSearchInput",
    "DemoWebSearchOutput",
    "DemoWebSearchTool",
    "DemoDocumentReaderInput",
    "DemoDocumentReaderOutput",
    "DemoDocumentReaderTool",
]
