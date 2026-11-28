"""Deterministic offline/demo research agent.

This agent is synthetic by design: it registers :mod:`deep_research.demo.tools`
alongside local-only file tools. It is selected only for ``research_mode=offline``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from deep_research.context.context_builder import AgentContext
from deep_research.core.agents.research_agent import ResearchAgent
from deep_research.demo.tools import (
    DEMO_DOCUMENT_READER_TOOL_ID,
    DEMO_WEB_SEARCH_TOOL_ID,
    DemoDocumentReaderTool,
    DemoWebSearchTool,
)
from deep_research.domain.research.research_task import ResearchTask
from deep_research.scale.tracing import traced_tool
from deep_research.tools.registry import ToolRegistry
from deep_research.tools.selector import ToolSelector
from deep_research.tools.tool import ToolRequest, ToolResult


class DeterministicResearchAgent(ResearchAgent):
    """Offline demo agent. All web/document results are synthetic."""

    def __init__(self) -> None:
        self.registry = ToolRegistry()
        self.selector = ToolSelector(self.registry)
        self._tools: Dict[str, Any] = {}
        self._register_default_tools()

    @property
    def synthetic(self) -> bool:
        return True

    def _register_default_tools(self) -> None:
        """Register the explicitly-named demo tools plus local-only readers."""
        web_search_tool = DemoWebSearchTool()
        self.registry.register(type(web_search_tool))
        self._tools[DEMO_WEB_SEARCH_TOOL_ID] = web_search_tool

        document_reader_tool = DemoDocumentReaderTool()
        self.registry.register(type(document_reader_tool))
        self._tools[DEMO_DOCUMENT_READER_TOOL_ID] = document_reader_tool

        # Real offline multimodal tools (no web access): local parsing/OCR only.
        from deep_research.tools.document_tool import DocumentReaderTool
        from deep_research.tools.image_tool import ImageAnalysisTool
        from deep_research.tools.media_tool import MediaAnalysisTool
        from deep_research.tools.pdf_tool import PdfReaderTool
        from deep_research.tools.web_page_tool import WebPageReaderTool

        for tool in (PdfReaderTool(), ImageAnalysisTool(), DocumentReaderTool(), WebPageReaderTool(offline=True),
                     MediaAnalysisTool()):
            self.registry.register(type(tool))
            self._tools[tool.name] = tool

    async def execute_task(
        self, task: ResearchTask, context: AgentContext | None = None
    ) -> ToolResult:
        """Execute a task with a demo tool or a local-only reader."""
        if task.assigned_tool:
            tool_definition = self.registry.get_definition(task.assigned_tool)
            if not tool_definition:
                return ToolResult(
                    success=False,
                    error=f"Tool class not found for identifier: {task.assigned_tool}",
                    tool_name=task.assigned_tool,
                    execution_time_ms=0.0,
                )
        else:
            tool_definition = self.selector.select_tool(task)
            if not tool_definition:
                tool_definition = self.registry.get_definition(DEMO_WEB_SEARCH_TOOL_ID)
                if not tool_definition:
                    return ToolResult(
                        success=False,
                        error=f"No suitable demo tool found for task: {task.objective}",
                        tool_name="unknown",
                        execution_time_ms=0.0,
                    )

        tool_class = self.registry.get(tool_definition.identifier)
        if not tool_class:
            return ToolResult(
                success=False,
                error=f"Tool class not found for identifier: {tool_definition.identifier}",
                tool_name=tool_definition.identifier,
                execution_time_ms=0.0,
            )

        # The web-page reader must keep its offline configuration; other tools are built fresh.
        configured = self._tools.get(tool_definition.identifier)
        tool_instance = configured if tool_definition.identifier == "web_page_reader" and configured else tool_class()

        tool_request = ToolRequest(
            tool_name=tool_definition.identifier,
            parameters=task.tool_input or {},
        )
        try:
            return await traced_tool(tool_instance, tool_request)
        except Exception as exc:
            failure_kind = (
                "timeout"
                if isinstance(exc, asyncio.TimeoutError)
                else "transient" if isinstance(exc, ConnectionError) else "permanent"
            )
            return ToolResult(
                success=False,
                error="Tool execution failed",
                tool_name=tool_definition.identifier,
                execution_time_ms=0.0,
                metadata={
                    "exception_type": type(exc).__name__,
                    "failure_kind": failure_kind,
                    "retryable": failure_kind in {"timeout", "transient"},
                },
            )


DemoResearchAgent = DeterministicResearchAgent

__all__ = [
    "DeterministicResearchAgent",
    "DemoResearchAgent",
    "DEMO_WEB_SEARCH_TOOL_ID",
    "DEMO_DOCUMENT_READER_TOOL_ID",
]
