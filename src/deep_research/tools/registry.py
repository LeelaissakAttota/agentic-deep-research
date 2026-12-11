"""
Tool registry for managing and discovering research tools.
"""

from typing import Dict, List, Optional, Type
from deep_research.tools.definition import ToolDefinition, ToolCapability
from deep_research.tools.tool import Tool
from deep_research.domain.modality import Modality


class ToolRegistry:
    """Registry for research tools."""

    def __init__(self) -> None:
        self._tools: Dict[str, Type[Tool]] = {}
        self._definitions: Dict[str, ToolDefinition] = {}

    def register(self, tool_class: Type[Tool]) -> None:
        """
        Register a tool class.

        Args:
            tool_class: The tool class to register (must have a no-arg constructor)

        Raises:
            ValueError: If a tool with the same identifier is already registered
        """
        # Instantiate the tool to get its definition
        tool_instance = tool_class()
        definition = tool_instance.get_definition()
        identifier = definition.identifier

        if identifier in self._tools:
            raise ValueError(f"Tool with identifier '{identifier}' is already registered")

        self._tools[identifier] = tool_class
        self._definitions[identifier] = definition

    def get(self, identifier: str) -> Optional[Type[Tool]]:
        """
        Get a tool class by identifier.

        Args:
            identifier: The tool identifier

        Returns:
            The tool class if found, None otherwise
        """
        return self._tools.get(identifier)

    def get_definition(self, identifier: str) -> Optional[ToolDefinition]:
        """
        Get a tool definition by identifier.

        Args:
            identifier: The tool identifier

        Returns:
            The tool definition if found, None otherwise
        """
        return self._definitions.get(identifier)

    def list_tools(self) -> List[str]:
        """
        List all registered tool identifiers.

        Returns:
            List of tool identifiers
        """
        return list(self._tools.keys())

    def list_definitions(self) -> List[ToolDefinition]:
        """
        List all registered tool definitions.

        Returns:
            List of tool definitions
        """
        return list(self._definitions.values())

    def filter_by_modality(self, modality: Modality) -> List[ToolDefinition]:
        """
        Filter tools by modality.

        Args:
            modality: The modality to filter by

        Returns:
            List of tool definitions that support the modality
        """
        return [definition for definition in self._definitions.values() if definition.modality == modality]

    def filter_by_capability(self, capability: ToolCapability) -> List[ToolDefinition]:
        """
        Filter tools by capability.

        Args:
            capability: The capability to filter by

        Returns:
            List of tool definitions that have the capability
        """
        return [definition for definition in self._definitions.values() if capability in definition.capabilities]

    def filter_by_modality_and_capability(self, modality: Modality, capability: ToolCapability) -> List[ToolDefinition]:
        """
        Filter tools by modality and capability.

        Args:
            modality: The modality to filter by
            capability: The capability to filter by

        Returns:
            List of tool definitions that match both criteria
        """
        return [
            definition
            for definition in self._definitions.values()
            if definition.modality == modality and capability in definition.capabilities
        ]


# ---------------------------------------------------------------------------
# Phase 2 public-source tools (keyless, live mode only)
# ---------------------------------------------------------------------------

#: Source tool id -> (source type label used in citations, planner hint).
SOURCE_TOOLS: Dict[str, tuple[str, str]] = {
    "academic_search": ("academic", "peer-reviewed papers and preprints (arXiv, Semantic Scholar, OpenAlex)"),
    "youtube_transcript": ("video", "YouTube video transcripts (lectures, talks, explainers)"),
    "reddit_search": ("social", "Reddit community discussion (opinions, first-hand experience; not authoritative)"),
    "commons_image_search": ("image", "freely licensed images/diagrams from Wikimedia Commons"),
    "hackernews_search": ("social", "Hacker News stories and comments (tech/startup discussion; not authoritative)"),
    "bluesky_search": ("social", "public Bluesky posts (recent reactions and commentary; not authoritative)"),
    "stackexchange_search": ("social", "Stack Overflow / Stack Exchange Q&A (stats, math, physics, quant, money; community answers)"),
}
SOURCE_TOOL_IDS: tuple[str, ...] = tuple(SOURCE_TOOLS)

# ---------------------------------------------------------------------------
# Opt-in external research connectors (P6-02; OFF by default)
# ---------------------------------------------------------------------------

#: Connector id -> (source type label, question that justifies the integration).
#: These are keyless and never registered unless a caller explicitly opts in.
CONNECTOR_TOOLS: Dict[str, tuple[str, str]] = {
    "sec_filings": ("structured_data", "Compare recent filings for two companies (SEC EDGAR, keyless)"),
}
CONNECTOR_TOOL_IDS: tuple[str, ...] = tuple(CONNECTOR_TOOLS)


def parse_connector_tools(value: str | None) -> List[str]:
    """``None``/empty/``none``/``off`` -> no connectors; ``all`` or a comma list -> opt-in ids."""
    text = (value if value is not None else "").strip().lower()
    if text in ("", "none", "off"):
        return []
    if text == "all":
        return list(CONNECTOR_TOOL_IDS)
    return [t for t in dict.fromkeys(p.strip() for p in text.split(",")) if t in CONNECTOR_TOOLS]


def build_connector_tools(enabled: List[str] | None = None) -> Dict[str, Tool]:
    """Instantiate only the explicitly opted-in connectors (none by default)."""
    from deep_research.tools.sec_connector import SEC_CONNECTOR_ID, EnabledSecFilingsConnectorTool

    if enabled and SEC_CONNECTOR_ID in enabled:
        return {SEC_CONNECTOR_ID: EnabledSecFilingsConnectorTool()}
    return {}


def parse_source_tools(value: str | None) -> List[str]:
    """``"all"``/empty-default -> every source tool; ``"none"``/``""`` -> none; else a comma list (unknown ids dropped)."""
    text = (value if value is not None else "all").strip().lower()
    if text == "all":
        return list(SOURCE_TOOL_IDS)
    if text in ("", "none", "off"):
        return []
    return [t for t in dict.fromkeys(p.strip() for p in text.split(",")) if t in SOURCE_TOOLS]


#: Finite, explicit researcher tool allowlist for supervised runs (A-08). No wildcard:
#: anything outside this set is denied by the supervisor. Kept here so registry policy and
#: the supervisor permission matrix cannot drift apart.
RESEARCHER_TOOL_IDS: frozenset[str] = frozenset(
    {
        # Planner labels plus the registry's real identifiers — both are accepted so
        # the narrow supervisor policy cannot block live web tools (A-08).
        "web_search",
        "web_fetch",
        "live_web_search",
        "live_web_fetch",
        "pdf_reader",
        "image_analyzer",
        "document_parser",
        "web_page_reader",
        "media_analyzer",
        "audio_transcription",
        *SOURCE_TOOL_IDS,
    }
)


def _source_tool_classes() -> Dict[str, Type[Tool]]:
    """Canonical identifier -> class map for keyless public-source tools."""
    from deep_research.tools.academic_tool import AcademicSearchTool
    from deep_research.tools.bluesky_tool import BlueskySearchTool
    from deep_research.tools.commons_image_tool import CommonsImageSearchTool
    from deep_research.tools.hackernews_tool import HackerNewsSearchTool
    from deep_research.tools.reddit_tool import RedditSearchTool
    from deep_research.tools.stackexchange_tool import StackExchangeSearchTool
    from deep_research.tools.youtube_tool import YouTubeTranscriptTool

    return {
        "academic_search": AcademicSearchTool,
        "youtube_transcript": YouTubeTranscriptTool,
        "reddit_search": RedditSearchTool,
        "commons_image_search": CommonsImageSearchTool,
        "hackernews_search": HackerNewsSearchTool,
        "bluesky_search": BlueskySearchTool,
        "stackexchange_search": StackExchangeSearchTool,
    }


def source_tool_registry(enabled: List[str] | None = None) -> ToolRegistry:
    """Registry containing exactly the enabled keyless source tools (A-11).

    Registration, not direct construction, is the single policy boundary used by the
    live research path. Identifiers and classes are unchanged from the legacy builder.
    """
    wanted = list(SOURCE_TOOL_IDS) if enabled is None else enabled
    registry = ToolRegistry()
    for identifier, tool_class in _source_tool_classes().items():
        if identifier in wanted:
            registry.register(tool_class)
    return registry


def build_source_tools_from_registry(enabled: List[str] | None = None, *, registry: ToolRegistry | None = None) -> Dict[str, Tool]:
    """Instantiate source tools resolved through a :class:`ToolRegistry` (A-11).

    The returned mapping has the same keys, order and tool instances as the legacy
    builder; callers keep seeing stable source-tool ids in citations and plans.
    """
    wanted = list(SOURCE_TOOL_IDS) if enabled is None else enabled
    active = registry if registry is not None else source_tool_registry(wanted)
    tools: Dict[str, Tool] = {}
    for tool_id in wanted:
        tool_class = active.get(tool_id)
        if tool_class is not None:
            tools[tool_id] = tool_class()
    return tools


def build_source_tools(enabled: List[str] | None = None) -> Dict[str, Tool]:
    """Instantiate the enabled keyless source tools (all by default).

    Now delegated to the registry-backed builder so every caller shares one policy;
    tool ids and behaviour are unchanged.
    """
    return build_source_tools_from_registry(enabled)


def default_registry(enabled_sources: List[str] | None = None, *, connectors: List[str] | None = None) -> ToolRegistry:
    """Registry with real tools, enabled public-source tools and opted-in connectors.

    ``connectors`` defaults to ``None`` (no external connectors registered).
    """
    # Offline/test registry only. Production wiring: research_service.py
    from deep_research.tools.image_tool import ImageAnalysisTool
    from deep_research.tools.pdf_tool import PdfReaderTool

    registry = ToolRegistry()
    for cls in (PdfReaderTool, ImageAnalysisTool):
        registry.register(cls)
    for tool in build_source_tools(enabled_sources).values():
        registry.register(type(tool))
    for tool in build_connector_tools(connectors).values():
        registry.register(type(tool))
    return registry
