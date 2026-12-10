"""Write the dashboard test-count JSON from a pytest JUnit XML file.

The dashboard reads this file instead of a hardcoded pass/fail count. The JSON
contains only integers and a timestamp — never test names, logs or secrets.

Example:
    pytest --junitxml=dashboard_runs/junit.xml
    python scripts/write_test_counts.py --junitxml dashboard_runs/junit.xml --output dashboard_runs/test_counts.json
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def counts_from_junit(path: Path) -> dict[str, int]:
    """Sum pytest's JUnit suite attributes into passed, skipped and failed."""

    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"could not read JUnit XML ({type(exc).__name__})") from None
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    if not suites:
        raise ValueError("JUnit XML has no testsuite element")
    tests = failures = errors = skipped = 0
    for suite in suites:
        tests += _attr(suite, "tests")
        failures += _attr(suite, "failures")
        errors += _attr(suite, "errors")
        skipped += _attr(suite, "skipped")
    passed = tests - failures - errors - skipped
    if passed < 0:
        raise ValueError("JUnit counts are inconsistent")
    return {"passed": passed, "skipped": skipped, "failed": failures + errors}


def _attr(node: ET.Element, name: str) -> int:
    raw = node.attrib.get(name, "0")
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"JUnit attribute {name} is not an integer") from None
    if value < 0:
        raise ValueError(f"JUnit attribute {name} is negative")
    return value


def build_payload(counts: dict[str, int], *, generated_at: str | None = None) -> dict[str, Any]:
    return {
        "passed": counts["passed"],
        "skipped": counts["skipped"],
        "failed": counts["failed"],
        "generated_at": generated_at or datetime.now(UTC).isoformat(),
        "source": "pytest-junit",
    }


def write_counts(junit_path: Path, output_path: Path) -> dict[str, Any]:
    payload = build_payload(counts_from_junit(junit_path))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write dashboard test-count JSON from pytest JUnit XML.")
    parser.add_argument("--junitxml", required=True, help="Path to pytest --junitxml output")
    parser.add_argument("--output", required=True, help="Where to write the count JSON")
    args = parser.parse_args(argv)
    try:
        payload = write_counts(Path(args.junitxml), Path(args.output))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"passed={payload['passed']} skipped={payload['skipped']} failed={payload['failed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
