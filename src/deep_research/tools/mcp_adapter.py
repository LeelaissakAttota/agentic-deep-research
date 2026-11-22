"""P6-07: opt-in, dependency-free MCP-shaped tool descriptors.

This is a *descriptor adapter*, not an MCP server or transport. It derives
deterministic MCP-style ``tools/list`` descriptors from the existing typed
``ToolDefinition`` contracts. It never invokes a tool, performs I/O, reads
credentials or opens a socket, so the mandatory offline suite makes zero MCP
calls. The adapter is disabled unless a caller explicitly opts in.

No third-party MCP package is required; no public API or report format changes.
"""

from __future__ import annotations

from typing import Any

from deep_research.tools.definition import ToolCapability, ToolDefinition
from deep_research.tools.registry import ToolRegistry

TASK_ID = "P6-07"
SCHEMA_VERSION = "1.0"
MAX_DESCRIPTORS = 100

_COST_CLASSES = frozenset({"FREE", "METERED", "PAID"})
_RELIABILITY = frozenset({"LOW", "MEDIUM", "HIGH"})
_READ_CAPABILITIES = frozenset({ToolCapability.READ, ToolCapability.EXTRACT})


def mcp_tool_descriptor(definition: ToolDefinition) -> dict[str, Any]:
    """Derive one sanitized descriptor from a typed tool definition."""
    capabilities = set(definition.capabilities)
    schema = definition.input_schema.model_json_schema()
    annotations = {
        "title": definition.name[:120],
        "readOnlyHint": bool(capabilities and capabilities <= _READ_CAPABILITIES),
        "openWorldHint": bool(definition.network_required),
        "destructiveHint": False,
        "costClass": definition.cost_class if definition.cost_class in _COST_CLASSES else "unknown",
        "reliability": definition.reliability if definition.reliability in _RELIABILITY else "unknown",
    }
    return {
        "name": definition.identifier,
        "description": definition.description[:500],
        "inputSchema": schema,
        "annotations": annotations,
    }


def build_mcp_tool_list(registry: ToolRegistry, *, enabled: bool = False) -> dict[str, Any]:
    """Return a deterministic MCP-shaped tool list; empty and disabled by default."""
    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "enabled": bool(enabled),
        "tools": [],
    }
    if not enabled:
        return result
    definitions = sorted(registry.list_definitions(), key=lambda item: item.identifier)
    result["tools"] = [mcp_tool_descriptor(item) for item in definitions[:MAX_DESCRIPTORS]]
    return result
