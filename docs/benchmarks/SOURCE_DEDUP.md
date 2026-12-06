# Source deduplication benchmark — ADR-FV-10

**Fixture:** `tests/fixtures/perf_bench/dedup_sources.json` — 40 sources, 23 labelled
groups, 18 expected duplicate pairs. All prose is original and offline; no confidential
documents, no network, no paid API. Scoring is pairwise (same group = expected duplicate).

**Command:** `python scripts/bench_performance.py --output <file> --requests-per-level 25`
(the connection-pool part needs the test PostgreSQL; the dedup part is pure Python).

## Measured before / after

| Version | Precision | Recall | F1 | TP | FP | FN | ms/source | Evidence |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Before (baseline `2ae6cbd`) | 1.0000 | 0.6667 | 0.8000 | 12 | 0 | 6 | 0.0034 | `docs/benchmarks/results/performance.json:241-278`, `PERFORMANCE_BENCH.md:100-109` |
| After (multi-signal union) | 1.0000 | 0.8333 | 0.9091 | 15 | 0 | 3 | 0.0135 | measured 2026-12-06, this work package |

Recall improved by 0.1667 and F1 by 0.1091 with **no loss of precision** (FP stays 0).
The 3 remaining false negatives are the deliberately hard reworded pairs (groups
`g12`–`g14`); they require near-duplicate similarity, which is intentionally **not**
introduced without a separately evaluated threshold (owner rule: no arbitrary
similarity thresholds).

## What changed

`src/deep_research/verification/source_dedup.py` now computes all **exact** match
signals per source — canonical URL and normalized content hash — and groups sources
by connected components over shared signals (schema version 1.1). Previously only one
primary fingerprint was used, with URL taking precedence, so cross-domain copies of
the same text were missed. Both signals are exposed in each group's `match_signals`
for auditability. Grouping remains advisory (`advisory: true`, `blocking: false`),
non-destructive (member numbers and source IDs retained), and contradiction-aware
(opposing/contradicted sources are reported but never silently merged).

## Distinct-document protections

- Reworded text, revised editions, corrections, retractions and supplementary
  documents are **not** merged: no fuzzy or token-similarity threshold is used.
- Distinct URLs with distinct content remain separate groups even on the same host.
- Contradicting sources are flagged (`contradictory: true`, `merged: false`) while
  overlap is still reported.
- All original source IDs, numbers and relationships are preserved; no citation is
  deleted.

Regression tests: `tests/unit/test_source_dedup.py` (6 tests, including a new
cross-domain-copy case and an explicit assertion that a reworded distinct source is
not merged).
