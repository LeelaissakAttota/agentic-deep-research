#!/usr/bin/env python
"""Benchmark exact cosine search on PostgreSQL + pgvector.

Measures median and p95 latency for exact ``<=>`` search under representative
workloads. Does NOT add any index or migration; exact-search behavior is
preserved. Requires ADR_TEST_DATABASE_URL (or --url) pointing at a PostgreSQL
instance with the pgvector extension.

Usage:
    python scripts/benchmark_pgvector.py [--rows 1000] [--queries 50] [--dim 64] [--k 10]
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from uuid import uuid4

import psycopg


def make_vector(dim: int) -> list[float]:
    v = [random.gauss(0.0, 1.0) for _ in range(dim)]
    norm = sum(x * x for x in v) ** 0.5 or 1.0
    return [x / norm for x in v]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=None, help="PostgreSQL URL (default: ADR_TEST_DATABASE_URL)")
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--queries", type=int, default=50)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--k", type=int, default=10)
    args = parser.parse_args()

    import os

    url = args.url or os.environ.get("ADR_TEST_DATABASE_URL", "")
    if not url:
        print("ADR_TEST_DATABASE_URL not set and --url not provided", file=__import__("sys").stderr)
        return 2
    url = url.replace("postgresql+psycopg://", "postgresql://", 1)

    schema = f"adr_bench_{uuid4().hex[:8]}"
    conn = psycopg.connect(url, connect_timeout=10)
    conn.autocommit = True
    cur = conn.cursor()
    try:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute(f"CREATE SCHEMA {schema}")
        cur.execute(
            f"CREATE TABLE {schema}.vecs (id serial PRIMARY KEY, embedding vector({args.dim}))"
        )
        rows = [(make_vector(args.dim),) for _ in range(args.rows)]
        cur.executemany(f"INSERT INTO {schema}.vecs (embedding) VALUES (%s)", rows)

        query_vecs = [make_vector(args.dim) for _ in range(args.queries)]
        latencies_ms: list[float] = []
        for qv in query_vecs:
            t0 = time.perf_counter()
            cur.execute(
                f"SELECT id, embedding <=> %s::vector AS dist FROM {schema}.vecs ORDER BY embedding <=> %s::vector LIMIT %s",
                (qv, qv, args.k),
            )
            cur.fetchall()
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        latencies_ms.sort()
        n = len(latencies_ms)
        summary = {
            "rows": args.rows,
            "queries": args.queries,
            "dim": args.dim,
            "k": args.k,
            "search_type": "exact_cosine",
            "median_ms": round(statistics.median(latencies_ms), 3),
            "p95_ms": round(latencies_ms[max(0, int(0.95 * (n - 1)))], 3),
            "min_ms": round(min(latencies_ms), 3),
            "max_ms": round(max(latencies_ms), 3),
        }
        print(json.dumps(summary, indent=2))
        # Recall is 1.0 by construction for exact search (ground truth = same query).
        print("recall@k: 1.0 (exact search is its own ground truth)")
    finally:
        try:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")
        except Exception:
            pass
        cur.close()
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
