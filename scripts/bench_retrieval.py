#!/usr/bin/env python
"""Map the deterministic offline retrieval evaluation into the shared benchmark schema.

The measurements come from re-running ``scripts/eval_retrieval.py`` in memory. Nothing
here downloads a model, opens a database or makes a network call. The output is the same
``{suite, generated_at, git_sha, env, results[]}`` shape the dashboard reads for every
benchmark suite.

Usage:
    uv run python scripts/bench_retrieval.py
    uv run python scripts/bench_retrieval.py --output /tmp/retrieval.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EVAL_PATH = ROOT / "scripts" / "eval_retrieval.py"
DEFAULT_OUTPUT = ROOT / "docs" / "benchmarks" / "results" / "retrieval.json"


def _load_eval_module() -> Any:
    spec = importlib.util.spec_from_file_location("retrieval_eval_under_test", EVAL_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {EVAL_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build_payload(result: dict[str, Any]) -> dict[str, Any]:
    """Turn eval_retrieval.evaluate() output into one row per mode and metric."""
    skipped: dict[str, str] = {str(k): str(v) for k, v in result.get("skipped", {}).items()}
    fixture = (
        f"{result['documents']} synthetic docs / {result['queries']} queries, "
        f"{result['embedder']}, seed {result['seed']}"
    )
    rows: list[dict[str, Any]] = []
    for mode in ("bm25", "vector", "hybrid", "graphrag"):
        metrics = result["metrics"].get(mode, {})
        for metric in ("recall@5", "recall@10", "mrr@10", "ndcg@10"):
            if mode in skipped:
                rows.append(
                    {
                        "capability": mode,
                        "metric": metric,
                        "value": None,
                        "unit": "ratio",
                        "higher_is_better": True,
                        "fixture": fixture,
                        "status": "skipped",
                        "reason": skipped[mode],
                    }
                )
            else:
                rows.append(
                    {
                        "capability": mode,
                        "metric": metric,
                        "value": float(metrics[metric]),
                        "unit": "ratio",
                        "higher_is_better": True,
                        "fixture": fixture,
                        "status": "measured",
                        "reason": None,
                    }
                )
    return {
        "suite": "retrieval",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_sha": _git_sha(),
        "env": {"os": platform.platform(), "python": platform.python_version()},
        "results": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    module = _load_eval_module()
    payload = build_payload(module.evaluate(module.DEFAULT_FIXTURE))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(payload['results'])} rows to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
