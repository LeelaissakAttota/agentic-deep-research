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
The 3 remaining false negatives are deliberately hard short reworded pairs (groups
`g12`–`g14`, 7–9 tokens). They remain below the short-text guard and are **not** tuned
for. Precision stays 1.0 on both the bench and the held-out fixture.

## Guarded near-duplicate layer

`src/deep_research/verification/source_dedup.py` now adds an optional stdlib-only
similarity pass on top of the exact URL/content signals: token bigrams of the
normalized excerpt/title, Jaccard similarity, and deterministic union-find. A source
needs at least 20 tokens; any source linked to opposing/contradicted evidence is
excluded from near merges. Merges made this way report `basis: "near"` and the
`near:shingle-jaccard` signal; the return schema, `MAX_SOURCES`, contradiction
handling, `advisory: true` and `blocking: false` are unchanged.

The threshold key is `ADR_DEDUP_NEAR_THRESHOLD` (validated `0 < t <= 1`; absent,
non-numeric, non-finite or out-of-range values use the documented safe default of
0.85). The default was chosen from the held-out syndicated-article fixture, not from
the bench's short rewordings. The key is listed by name only in `.env.example`.

Held-out fixture: `tests/fixtures/dedup_near_holdout.json` (8 sources, 6 labelled
groups). Positives: `hold-001`/`hold-002` and `hold-003`/`hold-004` (long syndicated
articles with a one-token edit, Jaccard 0.8571). Hard negatives: `hold-005` and
`hold-006` (same event, different articles) and `hold-007`/`hold-008` (short same-topic
snippets). Measured pairwise P/R/F1 = 1.0000 / 1.0000 / 1.0000 (TP 2, FP 0, FN 0).
The bench numbers above remain TP 15, FP 0, FN 3 (P 1.0000, R 0.8333, F1 0.9091).

## What changed

`src/deep_research/verification/source_dedup.py` computes all **exact** match
signals per source — canonical URL and normalized content hash — and groups sources
by connected components over shared signals (schema version 1.1). Previously only one
primary fingerprint was used, with URL taking precedence, so cross-domain copies of
the same text were missed. Both signals are exposed in each group's `match_signals`
for auditability; the guarded near layer above adds `near:shingle-jaccard` only when
it actually joins two components. Grouping remains advisory (`advisory: true`,
`blocking: false`), non-destructive (member numbers and source IDs retained), and
contradiction-aware (opposing/contradicted sources are reported but never silently
merged).

## Distinct-document protections

- Short rewordings, revised editions, corrections, retractions and supplementary
  documents are **not** merged: similarity is allowed only for texts of at least 20
  tokens above a validated threshold, and never for contradicted sources.
- Distinct URLs with distinct content remain separate groups even on the same host.
- Contradicting sources are flagged (`contradictory: true`, `merged: false`) while
  overlap is still reported.
- All original source IDs, numbers and relationships are preserved; no citation is
  deleted.

Regression tests: `tests/unit/test_source_dedup.py` (6 tests, including the
cross-domain-copy case and the explicit short-rewording non-merge assertion) and
`tests/unit/test_source_dedup_near.py` (17 tests covering the held-out positives and
hard negatives, the contradiction guard, threshold parsing and determinism).
