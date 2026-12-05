"""Read-only loader for the benchmark result JSON files shown on the dashboard.

The dashboard never recomputes a benchmark. It reads the committed files in
``docs/benchmarks/results/`` (or a directory supplied by a test), validates them
against the shared schema and returns rows. A missing folder or a malformed file is
reported as a message: it never raises into the Streamlit page, reads ``.env``,
connects to a database or makes a network call.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

SUITE_LABELS: dict[str, str] = {
    "retrieval": "Retrieval",
    "load": "Load",
    "performance": "Performance",
    "multimodal": "Multimodal",
}
SUITE_ORDER: dict[str, int] = {name: index for index, name in enumerate(SUITE_LABELS)}
TOP_LEVEL_KEYS = frozenset({"suite", "generated_at", "git_sha", "env", "results"})
ROW_KEYS = frozenset(
    {"capability", "metric", "value", "unit", "higher_is_better", "fixture", "status", "reason"}
)
VALID_STATUSES = frozenset({"measured", "skipped"})
DEFAULT_RESULTS_DIR = Path(__file__).resolve().parents[3] / "docs" / "benchmarks" / "results"


@dataclass(frozen=True)
class BenchmarkRow:
    """One validated benchmark result row."""

    capability: str
    metric: str
    value: float | int | None
    unit: str
    higher_is_better: bool
    fixture: str
    status: str
    reason: str | None


@dataclass(frozen=True)
class BenchmarkSuite:
    """One validated result file."""

    suite: str
    generated_at: str
    git_sha: str
    env: dict[str, str]
    results: list[BenchmarkRow]
    source: str


@dataclass(frozen=True)
class BenchmarkData:
    """Everything the page needs, including human-readable load errors."""

    directory: Path
    suites: list[BenchmarkSuite]
    errors: list[str]


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _parse_row(raw: Any, field: str) -> BenchmarkRow:
    if not isinstance(raw, dict):
        raise ValueError(f"{field} must be an object")
    missing = ROW_KEYS - raw.keys()
    extra = raw.keys() - ROW_KEYS
    if missing:
        raise ValueError(f"{field} missing keys: {', '.join(sorted(missing))}")
    if extra:
        raise ValueError(f"{field} has unexpected keys: {', '.join(sorted(extra))}")
    status = _text(raw["status"], f"{field}.status")
    if status not in VALID_STATUSES:
        raise ValueError(f"{field}.status must be one of {sorted(VALID_STATUSES)}")
    if not isinstance(raw["higher_is_better"], bool):
        raise ValueError(f"{field}.higher_is_better must be a boolean")
    value = raw["value"]
    reason = raw["reason"]
    if status == "measured":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{field}.value must be a number when status is measured")
        if reason is not None:
            raise ValueError(f"{field}.reason must be null when status is measured")
    else:
        if value is not None:
            raise ValueError(f"{field}.value must be null when status is skipped")
        _text(reason, f"{field}.reason")
    return BenchmarkRow(
        capability=_text(raw["capability"], f"{field}.capability"),
        metric=_text(raw["metric"], f"{field}.metric"),
        value=value,
        unit=_text(raw["unit"], f"{field}.unit"),
        higher_is_better=raw["higher_is_better"],
        fixture=_text(raw["fixture"], f"{field}.fixture"),
        status=status,
        reason=reason,
    )


def _parse_payload(payload: Any, source: str) -> BenchmarkSuite:
    if not isinstance(payload, dict):
        raise ValueError("top-level JSON must be an object")
    missing = TOP_LEVEL_KEYS - payload.keys()
    extra = payload.keys() - TOP_LEVEL_KEYS
    if missing:
        raise ValueError(f"missing top-level keys: {', '.join(sorted(missing))}")
    if extra:
        raise ValueError(f"unexpected top-level keys: {', '.join(sorted(extra))}")
    suite = _text(payload["suite"], "suite")
    generated_at = _text(payload["generated_at"], "generated_at")
    try:
        datetime.fromisoformat(generated_at)
    except ValueError as exc:
        raise ValueError("generated_at must be ISO-8601") from exc
    git_sha = _text(payload["git_sha"], "git_sha")
    env = payload["env"]
    if not isinstance(env, dict) or not env:
        raise ValueError("env must be a non-empty object")
    clean_env = {str(key): _text(value, f"env.{key}") for key, value in env.items()}
    raw_results = payload["results"]
    if not isinstance(raw_results, list) or not raw_results:
        raise ValueError("results must be a non-empty list")
    rows = [_parse_row(raw, f"results[{index}]") for index, raw in enumerate(raw_results)]
    return BenchmarkSuite(
        suite=suite,
        generated_at=generated_at,
        git_sha=git_sha,
        env=clean_env,
        results=rows,
        source=source,
    )


def load_benchmarks(directory: Path | None = None) -> BenchmarkData:
    """Load and validate every ``*.json`` result file without raising for bad input."""
    target = Path(directory) if directory is not None else DEFAULT_RESULTS_DIR
    if not target.is_dir():
        return BenchmarkData(target, [], [f"Benchmark results folder not found: {target}"])
    files = sorted(target.glob("*.json"))
    if not files:
        return BenchmarkData(target, [], [f"No benchmark result JSON files found in: {target}"])
    suites: list[BenchmarkSuite] = []
    errors: list[str] = []
    seen: set[str] = set()
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            suite = _parse_payload(payload, path.name)
        except (OSError, ValueError) as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        if suite.suite in seen:
            errors.append(f"{path.name}: duplicate suite {suite.suite!r}")
            continue
        seen.add(suite.suite)
        suites.append(suite)
    suites.sort(key=lambda item: (SUITE_ORDER.get(item.suite, len(SUITE_ORDER)), item.suite))
    return BenchmarkData(target, suites, errors)
