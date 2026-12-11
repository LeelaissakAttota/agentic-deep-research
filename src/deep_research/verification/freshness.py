"""P6-03: deterministic data-freshness and timestamp validation.

Flags evidence without a usable timestamp and labels stale or time-sensitive
sources against a documented reference time. Offline, pure, no dependency.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

SCHEMA_VERSION = "1.0"
TASK_ID = "P6-03"
MAX_SOURCES = 60
DEFAULT_STALE_DAYS = 365
TIME_SENSITIVE_KINDS = frozenset({"news", "social", "blog", "video", "forum"})
_FIELDS = ("published_at", "publication_date", "published", "date", "retrieved_at", "extracted_at", "year")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, int) and 1900 <= value <= 2200:
        return datetime(value, 1, 1, tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.isdigit() and len(text) == 4 and 1900 <= int(text) <= 2200:
        return datetime(int(text), 1, 1, tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _timestamp(row: Mapping[str, Any]) -> tuple[datetime | None, str | None]:
    for field in _FIELDS:
        parsed = _parse(row.get(field))
        if parsed is not None:
            return parsed, field
    return None, None


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def build_freshness(
    report: Mapping[str, Any],
    *,
    reference_time: Any = None,
    stale_days: int = DEFAULT_STALE_DAYS,
) -> dict[str, Any]:
    """Return an additive ``freshness`` object for the report's cited sources."""
    report = report if isinstance(report, Mapping) else {}
    citations = _rows(report.get("citations"))
    parsed = [(*_timestamp(row), row) for row in citations]
    usable = [item[0] for item in parsed if item[0] is not None]

    # A documented, deterministic reference: explicit caller value, else the
    # newest usable timestamp in the report, else a fixed UTC epoch. Keep the
    # reported basis in sync with the branch actually taken (a report with no
    # timestamps has no "newest report timestamp").
    explicit = _parse(reference_time)
    if explicit is not None:
        reference, basis = explicit, "caller-supplied"
    elif usable:
        reference, basis = max(usable), "newest report timestamp (offline default)"
    else:
        reference, basis = datetime(2000, 1, 1, tzinfo=UTC), "fixed offline epoch (no timestamped sources)"
    window = max(1, int(stale_days))

    sources: list[dict[str, Any]] = []
    for timestamp, field, row in parsed[:MAX_SOURCES]:
        age_days = (reference - timestamp).days if timestamp else None
        kind = _text(row.get("kind"))
        time_sensitive = row.get("time_sensitive") is True or kind in TIME_SENSITIVE_KINDS
        if timestamp is None:
            label = "undated"
        elif age_days is not None and age_days > window:
            label = "stale"
        elif time_sensitive:
            label = "time_sensitive"
        else:
            label = "fresh"
        sources.append(
            {
                "number": row.get("number"),
                "title": _text(row.get("title") or row.get("url"))[:200] or "Unnamed source",
                "timestamp_field": field,
                "timestamp": timestamp.isoformat() if timestamp else None,
                "age_days": age_days,
                "label": label,
                "time_sensitive": time_sensitive,
            }
        )

    counts = {label: sum(1 for s in sources if s["label"] == label) for label in ("fresh", "stale", "undated", "time_sensitive")}
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "reference_time": reference.isoformat(),
        "reference_basis": basis,
        "stale_after_days": window,
        "summary": {"sources_reviewed": len(sources), **counts},
        "sources": sources,
        "flagged": [s["number"] for s in sources if s["label"] in ("stale", "undated")],
    }


def freshness_markdown(result: Mapping[str, Any]) -> str:
    """Render the structured freshness result as one advisory section."""
    summary = result.get("summary")
    summary = summary if isinstance(summary, Mapping) else {}
    lines = [
        "## Data Freshness (Advisory)",
        "",
        (
            f"Reference time {result.get('reference_time')} "
            f"({result.get('reference_basis')}); stale after {result.get('stale_after_days')} days. "
            f"{summary.get('undated', 0)} undated and {summary.get('stale', 0)} stale source(s)."
        ),
        "",
    ]
    rows = result.get("sources")
    for source in rows if isinstance(rows, list) else []:
        if not isinstance(source, Mapping):
            continue
        lines.append(f"- [{source.get('label')}] {_text(source.get('title'))} (timestamp: {source.get('timestamp') or 'unavailable'})")
    return "\n".join(lines)
