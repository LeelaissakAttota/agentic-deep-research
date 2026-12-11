"""Synthetic demo building blocks.

Everything in this package is deliberately fake: no network calls, no real
sources and no factual claims. It exists for deterministic tests, offline
interviews and UI walkthroughs. Live research must never import from here.

The existing offline scenario runner now lives in :mod:`deep_research.demo.scenarios`
and is re-exported here for backwards compatibility.
"""

DEMO_BANNER = "DEMO – synthetic data, not real research"
DEMO_REPORT_MODE = "offline"


def __getattr__(name: str) -> object:
    """Lazy re-export of the scenario runner (avoids a circular import with the API)."""
    if name in {"DEFAULT_DEMO_OBJECTIVES", "MAX_DEMO_SCENARIOS", "main", "run_demo_scenarios"}:
        from deep_research.demo import scenarios

        return getattr(scenarios, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DEMO_BANNER",
    "DEMO_REPORT_MODE",
    "DEFAULT_DEMO_OBJECTIVES",
    "MAX_DEMO_SCENARIOS",
    "main",
    "run_demo_scenarios",
]
