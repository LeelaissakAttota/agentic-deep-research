"""Compatibility shim for the offline demo agent.

The synthetic tools now live in :mod:`deep_research.demo`; import them and
:class:`DeterministicResearchAgent` from there in new code.
"""

from deep_research.demo.agent import DEMO_DOCUMENT_READER_TOOL_ID, DEMO_WEB_SEARCH_TOOL_ID  # noqa: F401
from deep_research.demo.agent import DemoResearchAgent, DeterministicResearchAgent  # noqa: F401
from deep_research.demo.tools import (  # noqa: F401
    DemoDocumentReaderTool,
    DemoWebSearchTool,
    FakeDocumentReaderTool,
    FakeWebSearchTool,
)

__all__ = [
    "DeterministicResearchAgent",
    "DemoResearchAgent",
    "DemoWebSearchTool",
    "DemoDocumentReaderTool",
    "FakeWebSearchTool",
    "FakeDocumentReaderTool",
    "DEMO_WEB_SEARCH_TOOL_ID",
    "DEMO_DOCUMENT_READER_TOOL_ID",
]
