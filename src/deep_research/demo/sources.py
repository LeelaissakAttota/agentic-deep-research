"""Offline demo source fixtures: synthetic, numbered, strictly network-free.

Fixtures live in ``examples/demo_sources/`` so an interviewer can edit titles,
URLs and snippets without touching Python. The JSON files in the directory root
are the default (grid-storage) set; each immediate subdirectory is another
named set with its own ``_manifest.json`` of selection keywords. Every entry
must explicitly say ``"synthetic": true``; anything else is ignored, so a stray
file can never present itself as real research. No URL here is ever fetched.

The loader returns a ``live_findings``-shaped record because that is the report
agent's single, already-tested path for numbered citations and H5 claim
verification. Nothing here calls a model, a search provider or a socket.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from deep_research.demo import DEMO_BANNER, DEMO_REPORT_MODE

_FIXTURE_DIRNAME = "examples/demo_sources"
_REQUIRED_TEXT_FIELDS = ("title", "url", "snippet", "claim")


@dataclass(frozen=True)
class FixtureSet:
    """One synthetic fixture set and the keywords used to select it."""

    name: str
    label: str
    keywords: tuple[str, ...]
    is_default: bool
    entries: tuple[dict[str, Any], ...]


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


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _load_entries(directory: Path) -> list[dict[str, Any]]:
    """Return validated synthetic fixture entries, sorted by file name.

    Malformed, missing or non-synthetic entries are skipped rather than raising:
    the demo must stay runnable, and only explicitly synthetic data is allowed.
    """
    entries: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        if path.name.startswith("_"):
            continue
        payload = _read_json(path)
        if payload is None or payload.get("synthetic") is not True:
            continue
        if any(not isinstance(payload.get(key), str) or not str(payload[key]).strip()
               for key in _REQUIRED_TEXT_FIELDS):
            continue
        entries.append(payload)
    return entries


def load_demo_sources() -> list[dict[str, Any]]:
    """Return the default fixture set's entries (backwards-compatible helper)."""
    root = fixture_directory()
    return _load_entries(root) if root is not None else []


def fixture_sets() -> list[FixtureSet]:
    """Enumerate the default set first, then each named subdirectory set."""
    root = fixture_directory()
    if root is None:
        return []
    sets: list[FixtureSet] = []
    for directory, is_default in [(root, True), *[(d, False) for d in sorted(root.iterdir()) if d.is_dir()]]:
        entries = _load_entries(directory)
        if not entries:
            continue
        manifest = _read_json(directory / "_manifest.json") or {}
        name = str(manifest.get("name") or ("default" if is_default else directory.name))
        label = str(manifest.get("label") or name)
        keywords = tuple(
            str(k).strip().casefold()
            for k in (manifest.get("keywords") or [])
            if isinstance(k, str) and k.strip()
        )
        sets.append(FixtureSet(name, label, keywords, is_default, tuple(entries)))
    return sets


def select_fixture_set(objective: str | None, sets: list[FixtureSet] | None = None) -> FixtureSet | None:
    """Pick the set with the most whole-word keyword hits; ties keep the default.

    Deterministic and offline: no ordering besides file/manifest order and no
    model or network call. An empty objective (or no keyword hit) uses the
    default set.
    """
    available = sets if sets is not None else fixture_sets()
    if not available:
        return None
    text = " ".join(str(objective or "").split()).casefold()
    if not text:
        return next((item for item in available if item.is_default), available[0])
    best = available[0]
    best_score = -1
    for item in available:
        score = sum(
            1 for keyword in dict.fromkeys(item.keywords)
            if re.search(r"\b" + re.escape(keyword) + r"\b", text) is not None
        )
        if score > best_score:
            best, best_score = item, score
    return best


def demo_live_findings(objective: str | None = None) -> list[dict[str, Any]]:
    """Build one synthetic finding whose claims cite the selected fixture set.

    The ``[n]`` placeholder in each fixture's ``claim`` is replaced with that
    source's report-wide citation number. A fixture with
    ``excerpt_available: false`` keeps its URL/citation but contributes no
    excerpt, so H5 must fail closed with ``no_evidence`` for its claim.
    """
    chosen = select_fixture_set(objective)
    if chosen is None:
        return []
    sources: list[dict[str, Any]] = []
    claims: list[str] = []
    for number, entry in enumerate(chosen.entries, start=1):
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
        claim = str(entry["claim"]).strip()
        claims.append(re.sub(r"\[(?:n|\d+)\]", f"[{number}]", claim, flags=re.IGNORECASE))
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
        "fixture_set": chosen.name,
        "fixture_set_label": chosen.label,
    }]


__all__ = [
    "FixtureSet",
    "demo_live_findings",
    "fixture_directory",
    "fixture_sets",
    "load_demo_sources",
    "select_fixture_set",
]
