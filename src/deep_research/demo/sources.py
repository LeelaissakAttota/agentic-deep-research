"""Offline demo source fixtures: synthetic, numbered, strictly network-free.

The fixtures live in ``examples/demo_sources/*.json`` so an interviewer can edit
titles, URLs and snippets without touching Python. Every entry must explicitly
say ``"synthetic": true``; anything else is ignored, so a stray file can never
present itself as real research. No URL in this module is ever fetched.

The loader returns a ``live_findings``-shaped record because that is the
report agent's single, already-tested path for numbered citations and H5 claim
verification. Nothing here calls a model, a search provider or a socket.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from deep_research.demo import DEMO_BANNER, DEMO_REPORT_MODE

_FIXTURE_DIRNAME = "examples/demo_sources"
_REQUIRED_TEXT_FIELDS = ("title", "url", "snippet", "claim")


def fixture_directory() -> Path | None:
    """Locate the fixture directory from the source tree or the current directory."""
    candidates = (
        Path(__file__).resolve().parents[3] / _FIXTURE_DIRNAME,
        Path.cwd() / _FIXTURE_DIRNAME,
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def load_demo_sources() -> list[dict[str, Any]]:
    """Return validated synthetic fixture entries, sorted by file name.

    Malformed, missing or non-synthetic entries are skipped rather than raising:
    the demo must stay runnable, and only explicitly synthetic data is allowed.
    """
    root = fixture_directory()
    if root is None:
        return []
    entries: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or payload.get("synthetic") is not True:
            continue
        if any(not isinstance(payload.get(key), str) or not str(payload[key]).strip()
               for key in _REQUIRED_TEXT_FIELDS):
            continue
        entries.append(payload)
    return entries


def demo_live_findings() -> list[dict[str, Any]]:
    """Build one synthetic finding whose claims cite the fixture sources.

    The ``[n]`` placeholder in each fixture's ``claim`` is replaced with that
    source's report-wide citation number. A fixture with
    ``excerpt_available: false`` keeps its URL/citation but contributes no
    excerpt, so H5 must fail closed with ``no_evidence`` for its claim.
    """
    entries = load_demo_sources()
    if not entries:
        return []
    sources: list[dict[str, Any]] = []
    claims: list[str] = []
    for number, entry in enumerate(entries, start=1):
        url = str(entry["url"]).strip()
        source: dict[str, Any] = {
            "source_id": str(uuid5(NAMESPACE_URL, url)),
            "url": url,
            "title": str(entry["title"]).strip(),
            # Stable, derived ids let the claim-evidence map resolve the cited
            # claim to the synthetic source instead of reporting missing evidence.
            "evidence_ids": [str(uuid5(NAMESPACE_URL, f"demo:evidence:{url}"))],
            "provider": str(entry.get("provider") or "demo_synthetic"),
            "tool": "demo_web_search",
        }
        if entry.get("excerpt_available") is not False:
            source["excerpt"] = str(entry["snippet"]).strip()
        sources.append(source)
        claims.append(str(entry["claim"]).strip().replace("[n]", f"[{number}]"))
    return [{
        "kind": "web",
        "section": "Synthetic Demo Findings",
        "objective": "Offline demo evidence with traceable synthetic citations",
        "summary": " ".join(claims),
        "sources": sources,
        "synthesis": "snippets",
        "search_providers": ["demo_synthetic"],
        "notice": DEMO_BANNER,
        "research_mode": DEMO_REPORT_MODE,
    }]


__all__ = ["demo_live_findings", "fixture_directory", "load_demo_sources"]
