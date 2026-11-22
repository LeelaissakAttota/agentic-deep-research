"""P5-01: transparent, inspectable source-credibility signals.

Every signal is traceable to a retrieved field on a report citation. No numeric
credibility score is invented: the legacy domain-tier heuristic in
``evidence/scoring.py`` remains available for display only and is explicitly
marked insufficient on its own. Pure, deterministic, offline.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

SCHEMA_VERSION = "1.0"
TASK_ID = "P5-01"
MAX_SOURCES = 60
MAX_TEXT = 200

RUBRIC = (
    "A source is well-supported when at least two independent retrieved signals "
    "(primary-source status, author information, publication metadata, or an "
    "explicit source type) are present. A single signal is limited. Domain-tier "
    "information alone is never sufficient and is recorded as context only."
)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(_text(value).split())[:limit]


def _signal(field: str, value: Any, source: str, *, sufficient: bool) -> dict[str, Any]:
    return {"field": field, "value": _clean(value) if isinstance(value, str) else value,
            "source": source, "sufficient_alone": sufficient}


def _assess(index: int, row: Mapping[str, Any]) -> dict[str, Any]:  # noqa: C901 - flat signal table
    source = f"citations[{index}]"
    signals: list[dict[str, Any]] = []
    if row.get("primary_source") is True:
        signals.append(_signal("primary_source", True, source, sufficient=True))
    authors = row.get("authors")
    if isinstance(authors, (list, tuple)) and any(_text(a).strip() for a in authors):
        signals.append(_signal("authors", ", ".join(_text(a) for a in authors if _text(a).strip()),
                               source, sufficient=True))
    elif _text(authors).strip():
        signals.append(_signal("authors", authors, source, sufficient=True))
    for key in ("venue", "publication_name", "year"):
        value = row.get(key)
        if value not in (None, ""):
            signals.append(_signal(key, value, source, sufficient=True))
    kind = _text(row.get("kind"))
    if kind and kind not in ("web", "link"):
        signals.append(_signal("kind", kind, source, sufficient=True))
    url = _text(row.get("url"))
    if url:
        signals.append(_signal("url", url.split("://", 1)[-1][:MAX_TEXT], source, sufficient=False))
        signals.append(_signal("scheme", "https" if url.lower().startswith("https://") else "http",
                               source, sufficient=False))
    retrieved = row.get("retrieved_at")
    if retrieved not in (None, ""):
        signals.append(_signal("retrieved_at", retrieved, source, sufficient=False))

    sufficient = [s for s in signals if s["sufficient_alone"]]
    if len(sufficient) >= 2:
        status = "well_supported"
    elif sufficient:
        status = "limited"
    else:
        status = "insufficient_metadata"
    return {
        "number": row.get("number", index + 1),
        "title": _clean(row.get("title") or url or "Unnamed source"),
        "status": status,
        "signals": signals[:MAX_SOURCES],
        "domain_tier_context_only": True,
    }


def build_source_credibility(report: Mapping[str, Any]) -> dict[str, Any]:
    """Return an additive ``source_credibility`` object for the report."""
    report = report if isinstance(report, Mapping) else {}
    rows = report.get("citations")
    rows = rows if isinstance(rows, list) else []
    sources = [_assess(i + 1, row) for i, row in enumerate(rows) if isinstance(row, Mapping)][:MAX_SOURCES]
    counts = {status: sum(1 for s in sources if s["status"] == status)
              for status in ("well_supported", "limited", "insufficient_metadata")}
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "rubric": RUBRIC,
        "domain_only_is_sufficient": False,
        "summary": {"sources_reviewed": len(sources), **counts},
        "sources": sources,
    }


def source_credibility_markdown(result: Mapping[str, Any]) -> str:
    """Render the structured assessment as one advisory Markdown section."""
    summary = result.get("summary")
    summary = summary if isinstance(summary, Mapping) else {}
    lines = [
        "## Source Credibility (Advisory)",
        "",
        (f"**{summary.get('sources_reviewed', 0)} source(s):** "
         f"{summary.get('well_supported', 0)} well supported, "
         f"{summary.get('limited', 0)} limited, "
         f"{summary.get('insufficient_metadata', 0)} with insufficient metadata. "
         "Domain tier alone is never treated as proof."),
        "",
    ]
    rows = result.get("sources")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, Mapping):
            continue
        fields = ", ".join(_text(s.get("field")) for s in row.get("signals", [])
                           if isinstance(s, Mapping) and s.get("sufficient_alone"))
        lines.append(f"- [{row.get('status')}] {_clean(row.get('title'))} — traceable fields: {fields or 'none'}")
    return "\n".join(lines)
