# Tasks

## Phase 0 — Project Foundation

- [x] Establish repository structure and authoritative documentation
- [x] Establish architecture, engineering, testing, cost, evidence, citation, security, and Git policies

## Phase 1 — Core Foundation

- [x] Implement configuration and core domain contracts
- [x] Implement model/tool abstractions and FastAPI foundation
- [x] Establish unit-test, Ruff, and MyPy validation

## Phase 2 — Master Research Orchestrator

- [x] Implement planning, research, analysis, evaluation, and report agent contracts
- [x] Implement dependency-injected orchestration and deterministic agents
- [x] Implement bounded iteration control and terminal decision handling

## Phase 3 — Multimodal Research Capabilities

- [x] Implement the tool registry and deterministic selection
- [x] Implement web and document research tools
- [x] Preserve typed tool results and evidence/provenance foundations

## Phase 4 — Deep Research Workflow

- [x] Enforce the research state graph
- [x] Preserve evaluation/reflection records per iteration
- [x] Detect and normalize evidence gaps
- [x] Replan deterministically from unresolved gaps
- [x] Terminate on COMPLETE, BLOCKED, FAILED, or the configured iteration bound
- [x] Mark successful workflows completed only after report generation
- [x] Validate state mutation, async orchestration, mocks, and Phase 3 output compatibility
- [x] Pass pytest, Ruff, MyPy, security, and release audits

## Phase 5 — Research Intelligence

- [x] Define versioned, provider-independent research-session persistence contracts
- [x] Implement deterministic transactional SQLite initialization and CRUD
- [x] Preserve requests, state, plans/tasks, sources, evidence, claims, reflections, and report metadata
- [x] Enforce persisted provenance links and immutable historical evidence/source/claim records
- [x] Implement bounded, deduplicated, deterministic research-memory retrieval
- [x] Implement traceable context selection with character and item limits
- [x] Inject optional bounded working context without breaking Phase 0–4 callers
- [x] Add orchestrator checkpoints, session reconstruction, and fail-closed persistence handling
- [x] Pass pytest, Ruff, MyPy, security, cost/network, and release audits

## Phase 6 — Reliability and Product Integration

- [x] Define validated runtime limits, retry policies, normalized failures, events, usage, and report contracts
- [x] Enforce iteration, tool, model, token, external-API, wall-clock, per-call timeout, retry, and emergency-stop limits
- [x] Keep physical retries independent from bounded research-loop iterations
- [x] Implement deterministic exponential backoff and bounded transient retry/exhaustion behavior
- [x] Implement provider-neutral ordered model routing and eligible transient fallback
- [x] Integrate the harness optionally into planning, research, analysis, evaluation, and reporting calls
- [x] Preserve bounded context construction, persistence checkpoints, recovery, and evidence/source identifiers
- [x] Emit sanitized observable events and attach persistence-safe runtime/failure reports
- [x] Add bounded FastAPI research submission and result lookup
- [x] Validate success, failures, exhaustion, timeouts, budgets, configuration, recovery, context, provenance, API, and regressions
- [x] Pass pytest, Ruff, MyPy, security, cost/network, and release audits

## Phase 7 — Final Integration

- [x] Validate the complete offline product path from request through terminal report
- [x] Validate persistence recovery, bounded context, runtime accounting, and provenance compatibility together
- [x] Add adversarial input, sensitive-data, sanitized-failure, and finite-batch coverage
- [x] Stabilize Pydantic V2 serialization and timezone-aware timestamp defaults
- [x] Review bounded performance characteristics and session/event/demo caps
- [x] Perform tracked-secret, generated-artifact, dependency-boundary, and security review
- [x] Add deterministic offline demo scenarios and installable demo command
- [x] Add GitHub Actions, license, contribution, security-reporting, and resume-ready release artifacts
- [x] Synchronize authoritative documentation and explicit acceptance audit
- [x] Pass complete pytest, Ruff, MyPy, security, cost/network, and release audits

## Phase 8 (P2) — Performance and Scalability (APPROVED; NOT STARTED)

`P2` is the roadmap designation of Phase 8, the next approved project phase. Implementation has not started. All six tasks are unchecked / NOT STARTED and must be implemented strictly sequentially (one task at a time); parallel task implementation is not authorised. Full contract, boundaries and dependency evidence are in `internal-docs/ROADMAP.md`.

- [x] P2-01 — Performance Benchmark Baseline (COMPLETE 2026-11-20)
  - Scope: deterministic offline harness with stdlib `time.perf_counter`; measure retrieval paths (local vector store, RAG hybrid with deterministic hashing embeddings) and one offline orchestrator run with deterministic agents and no database; record median and p95 locally in a gitignored report.
  - Acceptance: no network, credentials or database; reproducible median/p95; method documented; no performance claim without before/after evidence; no machine-specific timing pass/fail thresholds.
  - Dependencies: none. Tests: `tests/unit/test_performance_benchmark.py` (5 passed). Definition of Done: harness implemented (`src/deep_research/performance/benchmark.py`), baseline evidence recorded (`data/benchmarks/baseline.json`, gitignored), docs updated, quality gates green.
  - Baseline evidence: 25 repetitions + 3 warm-ups, 1000 vectors, dimension 64; vector retrieval median 26.8175 ms / p95 35.3954 ms; RAG retrieval median 29.0865 ms / p95 33.8479 ms; offline orchestrator median 48.2271 ms / p95 73.8586 ms. No improvement claim; these numbers are a before-state baseline only.
- [x] P2-02 — HTTP Connection Pooling (COMPLETE 2026-11-20)
  - Scope: shared injectable `httpx` client policy for model providers; removed per-call client creation; bounded `httpx.Limits` (20 connections / 10 keep-alive) with safe lazy lifecycle; injected clients are never closed by the manager; no behavior change.
  - Acceptance: injected fake transport proves reuse and configured limits; timeout/retry/budget semantics unchanged; no regressions.
  - Dependencies: P2-01 (baseline). Tests: `tests/unit/test_http_client_pooling.py` (6 passed), `tests/unit/test_free_stt_router.py` (24 passed in combined run). Full suite: **1299 passed, 57 skipped** (real disposable PostgreSQL). Ruff pass, MyPy src + win32 pass (151 files), lock check pass.
  - Evidence: OpenRouter gateway and catalog now share one `ManagedAsyncClient` with explicit limits; owned clients close via `aclose()`, injected clients remain owned by caller. No direct HTTP scenario exists in the P2-01 harness, so no latency claim is made; lifecycle/reuse is verified by tests. Definition of Done met: code, tests, docs, quality gates green.
- [x] P2-03 — Vector Search Optimization (COMPLETE 2026-11-20)
  - Scope: improved local vector search: cached item norms, one query norm per search, heap-based top-k (no full hit sort), and heap-based top-k for the pure-Python RAG index path. ANN/pgvector paths unchanged; no new dependency.
  - Acceptance: measured before/after with P2-01 harness (25 reps, 1000 vectors, dimension 64); exact ranking/top-k/tie/empty/single/large/metadata/dimension-mismatch parity preserved; pgvector path unaffected.
  - Dependencies: P2-01. Tests: `tests/unit/test_vector_search_optimization.py` (10 passed) plus existing vector-store/RAG tests (50 passed, 1 skipped in focused run). Full suite **1309 passed, 57 skipped** on disposable PostgreSQL; Ruff/MyPy src+win32/lock check pass.
  - Benchmark evidence (same harness/config): vector retrieval median **26.8175 → 4.5923 ms**, p95 **35.3954 → 12.9214 ms**; RAG retrieval median **29.0865 → 18.084 ms**, p95 **33.8479 → 25.1014 ms**; orchestrator median 48.2271 → 50.443 ms (noise, unchanged path). Raw runs: `data/benchmarks/baseline.json` and `data/benchmarks/after_p2_03.json` (gitignored). No relevance/recall regression: exact-score parity tests pass; no ANN approximation introduced.
- [x] P2-04 — RAG Reranking Integration (COMPLETE 2026-11-20)
  - Scope: optional reranking in `RagService.search` via `ADR_RAG_RERANK=off|lexical|cross_encoder` (default `off`); injected `Reranker` support; stable candidate IDs and chunk text; lexical fallback when cross-encoder unavailable; safe failure handling (invalid scores/length/exceptions keep original ranking); no document content in logs.
  - Acceptance: default ranking unchanged; deterministic tie order; empty/duplicate/single candidates handled; offline fixtures only; no new mandatory dependency. Tests: `tests/unit/test_rag_reranking.py` (8 passed, including controlled Precision@K/Recall@K/MRR evaluation on a labelled dataset and a no-content-in-logs check). Full suite **1317 passed, 57 skipped**; Ruff, MyPy src+win32 and lock check pass.
  - Dependencies: P2-01 only; P2-03 independence confirmed by code evidence and preserved. Definition of Done met: code, tests, offline quality metrics recorded, docs, gates green.
- [ ] P2-05 — Parallel Model Execution (NOT STARTED)
  - Scope: bounded deterministic parallel model calls where safe; explicit concurrency cap; harness/budget accounting and result ordering unchanged.
  - Acceptance: no duplicate budget charges; identical timeout/retry/failure semantics; mock-only tests.
  - Dependencies: P2-02 (shared client), P2-01 (baseline). Tests: concurrency and budget tests + full gates. Definition of Done: code, tests, measured evidence, docs, gates green.
- [ ] P2-06 — Prometheus Metrics (NOT STARTED)
  - Scope: opt-in counters/histograms for latency, calls, errors and cache hits; no secrets or user content in labels; optional dependency only.
  - Acceptance: disabled by default; in-memory collector tests; security review of emitted fields.
  - Dependencies: P2-01 (what to measure), P2-05 (behaviour to instrument). Tests: metrics tests + full gates. Definition of Done: code, tests, security review, docs, gates green.
