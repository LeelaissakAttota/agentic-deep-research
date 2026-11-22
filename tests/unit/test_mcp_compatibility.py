"""P6-07: descriptor-only MCP compatibility (opt-in, offline, no SDK)."""

from __future__ import annotations

from unittest.mock import MagicMock

from deep_research.core.config import Settings
from deep_research.domain.modality import Modality
from deep_research.tools.definition import ToolCapability, ToolDefinition, ToolInput, ToolOutput
from deep_research.tools.mcp_adapter import MAX_DESCRIPTORS, build_mcp_tool_list, mcp_tool_descriptor
from deep_research.tools.registry import ToolRegistry


class _Input(ToolInput):
    query: str = ""


class _Output(ToolOutput):
    pass


def _definition(identifier: str, *, network: bool = False) -> ToolDefinition:
    return ToolDefinition(
        identifier=identifier,
        name=identifier.replace("_", " ").title(),
        description=f"Description for {identifier}",
        modality=Modality.TEXT,
        capabilities=[ToolCapability.READ] if not network else [ToolCapability.SEARCH],
        input_schema=_Input,
        output_schema=_Output,
        network_required=network,
        cost_class="FREE",
        reliability="HIGH",
        metadata={"internal_note": "must-not-be-exported"},
    )


def _registry(*definitions: ToolDefinition) -> ToolRegistry:
    registry = MagicMock(spec=ToolRegistry)
    registry.list_definitions.return_value = list(definitions)
    return registry


def test_disabled_by_default_returns_no_descriptors() -> None:
    registry = _registry(_definition("beta"), _definition("alpha"))
    result = build_mcp_tool_list(registry)
    assert result["enabled"] is False
    assert result["tools"] == []
    assert Settings(_env_file=None).mcp_descriptors_enabled is False


def test_descriptors_are_deterministic_sorted_and_sanitized() -> None:
    registry = _registry(_definition("beta", network=True), _definition("alpha"))
    first = build_mcp_tool_list(registry, enabled=True)
    second = build_mcp_tool_list(registry, enabled=True)
    assert first == second
    assert [item["name"] for item in first["tools"]] == ["alpha", "beta"]
    assert first["tools"][0]["annotations"]["readOnlyHint"] is True
    assert first["tools"][1]["annotations"]["openWorldHint"] is True
    assert all("inputSchema" in item for item in first["tools"])
    assert "internal_note" not in str(first)
    assert "must-not-be-exported" not in str(first)


def test_descriptor_count_is_bounded() -> None:
    registry = _registry(*(_definition(f"tool_{i}") for i in range(MAX_DESCRIPTORS + 5)))
    result = build_mcp_tool_list(registry, enabled=True)
    assert len(result["tools"]) == MAX_DESCRIPTORS


def test_unknown_cost_class_maps_to_unknown() -> None:
    definition = _definition("x")
    definition.cost_class = "UNLISTED"
    descriptor = mcp_tool_descriptor(definition)
    assert descriptor["annotations"]["costClass"] == "unknown"
