"""Offline Phase 7 demo scenarios for the bounded product integration."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from typing import Any

from deep_research.api.research_service import (
    ResearchApplication,
    ResearchRunResponse,
    ResearchSubmission,
)
from deep_research.core.config import Settings

DEFAULT_DEMO_OBJECTIVES = (
    "Assess reliability considerations for grid-scale battery storage",
    "Compare evidence needs for responsible multimodal research systems",
)
MAX_DEMO_SCENARIOS = 10


async def run_demo_scenarios(
    objectives: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
) -> list[ResearchRunResponse]:
    """Run a small bounded batch through the zero-network product path."""
    selected = list(DEFAULT_DEMO_OBJECTIVES if objectives is None else objectives)
    if not selected:
        raise ValueError("At least one demo objective is required")
    if len(selected) > MAX_DEMO_SCENARIOS:
        raise ValueError(f"Demo scenarios cannot exceed {MAX_DEMO_SCENARIOS}")

    application = ResearchApplication(settings or Settings(), max_sessions=len(selected))
    responses: list[ResearchRunResponse] = []
    for index, objective in enumerate(selected, start=1):
        submission = ResearchSubmission(
            objective=objective,
            metadata={"scenario": index, "mode": "offline_deterministic"},
        )
        responses.append(await application.submit(submission))
    return responses


def format_markdown_report(report: dict[str, Any] | None) -> str:
    """Render only the report markdown plus a three-line summary.

    The summary never adds a verdict of its own: it reads the already-computed
    verification counts and honesty labels, so the H5 fail-closed result stays
    authoritative.
    """
    report = report or {}
    content = str(report.get("content") or "").strip()
    verification = report.get("verification")
    counts = verification.get("counts") if isinstance(verification, dict) else {}
    verdicts = ", ".join(f"{key}={value}" for key, value in (counts or {}).items() if value) or "none"
    citations = report.get("citations")
    citation_count = len(citations) if isinstance(citations, list) else 0
    synthetic = report.get("synthetic")
    honesty = "synthetic" if synthetic is True else "live" if synthetic is False else "unknown"
    mode = str(report.get("research_mode") or "unknown")
    return (
        f"{content}\n\n"
        f"Citations: {citation_count}\n"
        f"Verdicts: {verdicts}\n"
        f"Mode: {honesty}/{mode}"
    )


def main() -> None:
    """Run objectives and emit JSON (default) or markdown plus a 3-line summary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--objective",
        action="append",
        dest="objectives",
        help="Research objective; repeat to run multiple bounded scenarios.",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output format; JSON is unchanged, markdown prints report.content plus a 3-line summary.",
    )
    args = parser.parse_args()
    responses = asyncio.run(run_demo_scenarios(args.objectives))
    if args.format == "markdown":
        # Report markdown contains emoji (verdict badges); a Windows cp1252
        # console would raise UnicodeEncodeError. Keep JSON output untouched.
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
        for index, response in enumerate(responses):
            if index:
                print()
            print(format_markdown_report(response.report))
        return
    payload = [response.model_dump(mode="json") for response in responses]
    print(json.dumps(payload, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
