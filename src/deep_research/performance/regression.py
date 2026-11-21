"""Warn-only performance regression evidence gate (P4-01).

Compares two P2-01/P3-02 benchmark artifacts and emits a human-readable report.
This is deliberately **not** a gate: it never fails a build and never uses
machine-specific wall-clock pass/fail thresholds (Decision 023). Relative
tolerance bands only decide whether a delta is called out for investigation.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

# Relative change that triggers a warning note. Not a pass/fail threshold.
DEFAULT_TOLERANCE = 0.25
_METRICS = ("median_ms", "p95_ms")
_ENV_KEYS = ("python", "platform", "machine", "pytest_asyncio", "deep_research_env_file")


def _safe_environment(value: Any) -> dict[str, Any]:
    """Render only known environment fields; never echo arbitrary artifact content."""
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in _ENV_KEYS if key in value}


def _benchmarks(payload: Any) -> dict[str, dict[str, Any]]:
    """Extract named benchmarks from any payload shape; malformed input yields no evidence."""
    if not isinstance(payload, dict):
        return {}
    entries = payload.get("benchmarks", [])
    if not isinstance(entries, list):
        return {}
    return {
        str(item.get("name", "")): item
        for item in entries
        if isinstance(item, dict) and item.get("name")
    }


def compare_benchmarks(current: Any, baseline: Any,
                       *, tolerance: float = DEFAULT_TOLERANCE) -> dict[str, Any]:
    """Return a structured, environment-tagged comparison.

    Missing or insufficient baseline evidence produces an explicit ``inconclusive``
    status with a reason — never a fabricated delta. The result is always
    non-blocking (Decision 023).
    """
    if not 0.0 < tolerance < 1.0:
        raise ValueError("tolerance must be between 0 and 1")
    current_map = _benchmarks(current)
    baseline_map = _benchmarks(baseline)
    findings: list[dict[str, Any]] = []
    for name in sorted(current_map.keys() & baseline_map.keys()):
        new, old = current_map[name], baseline_map[name]
        for metric in _METRICS:
            old_value, new_value = old.get(metric), new.get(metric)
            if not isinstance(old_value, (int, float)) or not isinstance(new_value, (int, float)):
                continue
            if old_value <= 0:
                continue
            delta = (new_value - old_value) / old_value
            findings.append({
                "benchmark": name,
                "metric": metric,
                "baseline_ms": old_value,
                "current_ms": new_value,
                "relative_delta": round(delta, 4),
                "slower": delta > tolerance,
                "faster": delta < -tolerance,
            })
    added = sorted(current_map.keys() - baseline_map.keys())
    removed = sorted(baseline_map.keys() - current_map.keys())
    current_env = current.get("environment", {}) if isinstance(current, dict) else {}
    baseline_env = baseline.get("environment", {}) if isinstance(baseline, dict) else {}
    comparable = bool(findings)
    return {
        "schema_version": 1,
        "task": "P4-01",
        "tolerance": tolerance,
        "status": "comparable" if comparable else "inconclusive",
        "reason": ("" if comparable else
                   "No comparable median/p95 evidence in both artifacts; no regression claim made."),
        "environment": {"current": current_env, "baseline": baseline_env},
        "findings": findings,
        "added_benchmarks": added,
        "removed_benchmarks": removed,
        "blocking": False,
    }


def render_report(comparison: dict[str, Any]) -> str:
    """Render a deterministic, warn-only Markdown report."""
    lines = [
        "# Performance regression evidence (P4-01)",
        "",
        "Warn-only: this report never fails a build and uses no machine-specific timing gates "
        "(Decision 023). Deltas are relative observations, not pass/fail results.",
        "",
        f"- Status: {comparison['status']}",
        f"- Relative warning band: {comparison['tolerance']:.0%}",
        f"- Blocking: {str(comparison['blocking']).lower()}",
        "",
        "## Comparison basis",
        "",
        f"- Baseline environment: `{json.dumps(_safe_environment(comparison['environment']['baseline']), sort_keys=True)}`",
        f"- Current environment: `{json.dumps(_safe_environment(comparison['environment']['current']), sort_keys=True)}`",
        "- Source: locally recorded P2-01/P3-02 benchmark artifacts; relative deltas only.",
        "",
    ]
    if comparison["status"] == "inconclusive":
        lines += [f"**Inconclusive:** {comparison['reason']}", ""]
    lines += [
        "| Benchmark | Metric | Baseline ms | Current ms | Delta | Note |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for finding in comparison["findings"]:
        note = "slower" if finding["slower"] else ("faster" if finding["faster"] else "within band")
        lines.append(
            f"| {finding['benchmark']} | {finding['metric']} | {finding['baseline_ms']:g} | "
            f"{finding['current_ms']:g} | {finding['relative_delta']:+.1%} | {note} |"
        )
    if comparison["added_benchmarks"]:
        lines += ["", "Added benchmarks: " + ", ".join(comparison["added_benchmarks"])]
    if comparison["removed_benchmarks"]:
        lines += ["", "Removed benchmarks: " + ", ".join(comparison["removed_benchmarks"])]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Warn-only benchmark comparison (P4-01)")
    parser.add_argument("--current", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--output", default=str(Path("data") / "benchmarks" / "regression_report.md"))
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    args = parser.parse_args(argv)

    def load(path: str) -> tuple[Any, str]:
        try:
            return json.loads(Path(path).read_text(encoding="utf-8")), ""
        except (OSError, ValueError) as exc:
            return {}, f"Could not read benchmark evidence from {path}: {type(exc).__name__}."

    current, current_error = load(args.current)
    baseline, baseline_error = load(args.baseline)
    comparison = compare_benchmarks(current, baseline, tolerance=args.tolerance)
    if current_error or baseline_error:
        comparison["status"] = "inconclusive"
        comparison["reason"] = " ".join(x for x in (current_error, baseline_error) if x)

    output = Path(args.output)
    inputs = {Path(args.current).resolve(), Path(args.baseline).resolve()}
    if output.resolve() in inputs:
        print("warn: output path matches an input evidence file; skipped to avoid overwriting it")
        return 0  # still never fail the build
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_report(comparison), encoding="utf-8")
    print(f"wrote warn-only regression report to {output}")
    return 0  # never fail the build on a timing observation


if __name__ == "__main__":
    raise SystemExit(main())
