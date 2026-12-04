"""Offline GraphRAG retrieval benchmark (Step 4). No network, no database, no extra dependency.

Usage: uv run --no-sync -- python scripts/benchmark_graphrag.py [--k 3] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deep_research.rag.benchmark import run_benchmark, to_markdown  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "benchmarks" / "graphrag")
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    result = run_benchmark(args.data, k=args.k)
    print(to_markdown(result))
    if args.json is not None:
        args.json.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
