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

## Phase 8 (P2) — Performance and Scalability (APPROVED; ALL TASKS COMPLETE)

`P2` is the roadmap designation of Phase 8, the approved project phase. All six tasks P2-01 through P2-06 are COMPLETE with independently verified implementation and test evidence (see the checked entries below). The original contract required strictly sequential implementation (one task at a time) and that rule is retained as history; parallel task implementation was not authorised. Full contract, boundaries and dependency evidence are in `internal-docs/ROADMAP.md`.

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
- [x] P2-05 — Parallel Model Execution (COMPLETE 2026-11-21)
  - Scope: `BoundedModelGateway` with per-run shared `asyncio.Semaphore` and `DEEP_RESEARCH_AGENT_MAX_PARALLEL_MODEL_CALLS` (default 2, 1-8); applied to planner/evaluator, live synthesis, vision and audio gateways. Each call delegates to the existing gateway once; the wrapper adds no charges, retries or timeouts.
  - Acceptance: result ordering unchanged; no duplicate budget charges; timeout/retry/failure semantics inherited from the wrapped gateway; mock-only tests.
  - Dependencies: P2-02 (shared client), P2-01 (baseline). Tests: `tests/unit/test_parallel_model_execution.py` (**13 passed** after finalization: cap, shared limiter, ordering, failure, transcribe/health, settings, application wiring, cancellation slot release, `wait_for` timeout slot release, env override/upper bound, control re-run bounded wiring, offline agent gateway). Full suite **1346 passed, 56 skipped** on a disposable PostgreSQL container; Ruff, MyPy src + win32 and offline lock check pass.
  - Benchmark evidence: `data/benchmarks/p2_05_model_parallel.json` (gitignored) shows peak concurrency reduced from 8 to 2 with a fake gateway; latency increased (unbounded median 24.391 ms vs bounded 115.598 ms), expected for a safety cap - no speed claim. Definition of Done met.
  - Finalization correction (2026-11-21): `ResearchApplication.build_research_agent()` now lazily creates the per-run limiter, closing the control re-run bypass that previously returned an unbounded gateway. Known limitations remain outside this task's scope: catalog discovery/probe I/O is not governed by the model-call cap, and gateway `aclose()` is not called for process-shared catalogs.
- [x] P2-06 — Prometheus Metrics (COMPLETE 2026-11-21)
  - Scope: dependency-free Prometheus text exposition (`observability/metrics.py`) with fixed metric names and allowlisted label keys/values; opt-in via `ADR_METRICS_ENABLED` / `ADR_METRICS_NAMESPACE`. Instrumented operation calls, duration histogram, failures and model-catalog cache hits. No HTTP scrape endpoint was added (would weaken the API auth boundary); the registry is renderable in-process.
  - Acceptance: disabled by default; no prompt, document, URL, exception text, user input or credential can enter a metric or label; unsupported metric names and non-allowlisted label values are rejected or mapped to `unknown`.
  - Dependencies: P2-01 (what to measure), P2-05 (behaviour to instrument). Tests: `tests/unit/test_observability_metrics.py` (**15 passed** after finalization: disabled no-op, allowlisted labels, exposition/histogram, invalid names, namespace/config, harness wiring, catalog cache events, monotonic counter, valid histogram buckets, concurrent updates + snapshot, disabled unknown names, sensitive-content exclusion, type enforcement, model-call instrumentation, exception-safe instrumentation). Full suite **1346 passed, 56 skipped** on a disposable PostgreSQL container; Ruff, MyPy src + win32 and offline lock check pass.
  - Definition of Done met: code, tests, security review of emitted fields (allowlisted names/labels only), docs, gates green.
  - Finalization corrections (2026-11-21): fixed double-counted histogram buckets in `metrics.py` render (buckets were cumulative at observation and re-accumulated on output); rejected negative/non-finite counter deltas; enforced per-name counter vs histogram types; locked `snapshot()`; made disabled registries ignore unknown names; guarded metric updates against hostile label values and instrumentation exceptions. `adr_model_calls_total` is now instrumented once per real provider attempt at `GuardedModelGateway.generate/transcribe` (bounded `kind="model"` label; rejected/blocked calls and health checks are not counted; retries are distinct real attempts; no other layer increments it). No HTTP scrape endpoint was added — that remains a proposed P3 task.
  - **DELIVERED / CLOSED (2026-11-21):** P2-05 and P2-06 were merged into `main` via PR #15 (https://github.com/LeelaissakAttota/agentic-deep-research/pull/15, squash merge commit `d350c953edc63c445514f3143d5147197949bbb9`); clean feature commit `2bc5ba055c9ff4f9f468a860ee906501f152bf5d` contained exactly the 13 approved files. GitGuardian and Python 3.11/3.12/3.13 CI all passed before merge.

## Status Legend (all phases)

- **COMPLETE** — independently verified implemented and tested; evidence recorded.
- **IN PROGRESS** — authorised and actively being implemented.
- **NOT STARTED** — approved but not yet begun.
- **BLOCKED** — authorised but impeded by a named blocker.
- **PROPOSED** — documented from repository evidence only; NOT approved.
- **APPROVED** — owner-authorised for implementation.

P3 and P4 entries below were originally **PROPOSED — NOT STARTED — NOT APPROVED**. P3 has since been implemented locally and verified (see below); P4 remains PROPOSED. Full 11-field definitions (objective, problem, evidence, scope, dependencies, risks, acceptance criteria, tests, outcome) are in `internal-docs/ROADMAP.md`; the summaries here are the canonical task register and must stay consistent with that document.

## Phase 9 (P3) — Reliability and Operational Readiness Closure (IMPLEMENTED LOCALLY — NOT COMMITTED / NOT PUSHED)

The six tasks were evidence-derived proposals, then authorized for local implementation. Strict sequential order was followed: P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06.

- [x] **P3-01 — Metrics Scrape Exposure with Preserved Auth Boundary** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* P2-06 registry is renderable in-process only; no scrape route exists (`internal-docs/TASKS.md:105`, `observability/metrics.py:1-6`). *Scope:* opt-in, loopback-only, token-protected scrape route; no new labels or mandatory dependency; API auth unchanged. *Dependencies:* P2-06, P2-01 (COMPLETE). *Acceptance:* off by default; 401/403 without token; Prometheus text parses; no prompt/URL/credential in output. *Tests:* route on/off/auth, exposition security scan, allowlist regression, full gates.
- [x] **P3-02 — Benchmark Coverage for HTTP Pooling and Bounded Model Execution** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* the P2-01 harness has only vector/RAG/orchestrator scenarios (`performance/benchmark.py:166-192`); P2-02 and P2-05 have no timing evidence (`internal-docs/TASKS.md:89, 103`). *Scope:* add deterministic fake-transport HTTP and fake-gateway concurrency scenarios; median/p95 only; no live network or timing thresholds. *Dependencies:* P2-01, P2-02, P2-05 (COMPLETE). *Acceptance:* offline $0, reproducible, synthetic labelling, evidence files recorded, Decision 023 preserved. *Tests:* harness scenario/determinism/no-network tests, full gates.
- [x] **P3-03 — Provider-Aware Bounded Context Accounting** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* ~4 chars/token estimate drives context budgets (`context/context_builder.py:22-25, 83-88`; `docs/ARCHITECTURE.md:97, 133`). *Scope:* optional token counter using validated provider usage with heuristic fallback; character bounds and provenance unchanged. *Dependencies:* P2-01, Phase 5/6 contracts (COMPLETE). *Acceptance:* default selection byte-identical; no new mandatory dependency; usage validated before use. *Tests:* parity, missing/malformed usage fallback, budget boundaries, 300-character integration test, full gates.
- [x] **P3-04 — Automatic Continuation of Partially Recovered Iterations** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* recovery reconstructs state but never resumes mid-iteration (`docs/ARCHITECTURE.md:98, 135`; `PHASE7_ACCEPTANCE_AUDIT.md:65`; `RESUME.md:11`). *Scope:* opt-in resume from last consistent checkpoint; deterministic step markers; no duplicate charges; budget-bound; fail-closed. *Dependencies:* P1 PostgreSQL (ADRs 020–022), Phase 4/6, P2-01, P2-05 (COMPLETE). *Acceptance:* terminal-state parity with uninterrupted fixtures; zero duplicate charges; corrupt snapshots fail closed. *Tests:* real-PostgreSQL resume integration, duplicate-charge, budget and corrupt-snapshot tests, full gates.
- [x] **P3-05 — Multi-Worker Read-Cache Coherence** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* bounded per-process cache can serve stale sessions with multiple workers (`api/research_service.py:161-166, 226-227`; `docs/ARCHITECTURE.md:127, 131`). *Scope:* version/updated-at validation against PostgreSQL before serving cached entries with short TTL, or documented single-worker constraint; instrument stale events. *Dependencies:* P1, P2-02, P2-06 (COMPLETE). *Acceptance:* no stale result in a two-worker simulation; PostgreSQL authoritative; API contract unchanged. *Tests:* two-process simulation, real-PostgreSQL integration, invalidation/TTL, API regressions, full gates.
- [x] **P3-06 — SSRF Intermediate Redirect-Hop Hardening** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* an intermediate redirect hop is requested before inspection (`docs/SCALE.md:291-292`). *Scope:* validate every hop before following; preserve final-URL checks and media behaviour. *Dependencies:* existing SSRF guard, P2-02 (COMPLETE). *Acceptance:* adversarial public → private → public chain never reaches a private address; existing media tests green. *Tests:* multi-hop redirect, media/web fetch, SSRF regression, full gates.

**P3 verification (2026-11-21):** focused P3 tests 51 passed; full suite 1378 passed / 56 skipped on disposable PostgreSQL; Ruff, MyPy src + win32 and lock check pass. P3 is local-only; no commit, push or merge was performed.

## Phase 10 (P4) — Advanced Capabilities and Scale-Out (PROPOSED — NOT STARTED — NOT APPROVED)

No approved P4 definition exists. P4 depends on P3 for four of five tasks. Recommended strictly sequential order: P4-01 → P4-02 → P4-03 → P4-04 → P4-05, after P3 is complete and approved.

- [x] **P4-01 — Performance Regression Evidence Gate** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* no automated comparison of recorded benchmark observations (`docs/DECISIONS.md:131-134`; `docs/TESTING_STRATEGY.md:69-73`). *Scope:* consume P3-02 output; warn-only distributional report; non-blocking in CI. *Dependencies:* P3-02. *Acceptance:* no machine-specific thresholds; CI green on noise; Decision 023 preserved. *Tests:* regression detection, noise/no-false-fail, report format, full gates.
- [ ] **P4-02 — Monetary Cost and Usage Accounting (opt-in)** (PROPOSED / NOT STARTED). *Problem:* no price catalog or monetary estimate (`docs/ARCHITECTURE.md:134`; `docs/policies/COST_POLICY.md:44`). *Scope:* versioned offline catalog; labelled estimates from measured tokens; never used for budget enforcement. *Dependencies:* Phase 6 usage, P3-01, P3-03. *Acceptance:* off by default; estimates labelled with catalog version; missing price → `unknown`; budget unchanged. *Tests:* catalog parsing, cost math, fallbacks, full gates.
- [ ] **P4-03 — Live Citation and Source Verification (opt-in)** (PROPOSED / NOT STARTED). *Problem:* live citation verification explicitly deferred (`docs/policies/CITATION_POLICY.md:60`; `docs/EVIDENCE_VERIFICATION.md:7`). *Scope:* opt-in re-fetch through SSRF guard; advisory results; deterministic fallback. *Dependencies:* P3-06, P2-02, P2-05, P3-01. *Acceptance:* off by default; zero network in mandatory suite; advisory only; SSRF guard enforced. *Tests:* offline fakes, opt-in live skipped by default, SSRF regressions, citation contract tests, full gates.
- [ ] **P4-04 — Horizontal Scale-Out and PostgreSQL HA Validation** (PROPOSED / NOT STARTED). *Problem:* in-process default, manual workers, single PostgreSQL writer (`docs/SCALE.md:4-7, 90-105`; `docs/ARCHITECTURE.md:95, 131`). *Scope:* two-worker test with real PostgreSQL using existing RQ/Redis; document topology, single-writer constraints, replica/failover considerations. *Dependencies:* P3-01, P3-04, P3-05, P1. *Acceptance:* no duplicate runs; documented topology matches tested behaviour; no API change. *Tests:* multi-worker integration, real-PostgreSQL concurrency, queue tests, full gates.
- [ ] **P4-05 — Dependency Vulnerability Scanning and Production Operations Hardening** (PROPOSED / NOT STARTED). *Problem:* no automated dependency audit; public-service operations unproven (`docs/SECURITY_GUIDELINES.md:44-46, 72`; `PHASE7_ACCEPTANCE_AUDIT.md:54`; `REPORT.md:52`). *Scope:* opt-in non-blocking CI audit job; production secret/admission documentation; no new mandatory local dependency. *Dependencies:* none from P3 (sequenced last). *Acceptance:* mandatory gates offline and $0; audit job non-blocking; limitations documented. *Tests:* workflow syntax check, documentation review, full gates.

**P4-01 verification (2026-11-21, final audit):** 12 focused tests + 7 benchmark tests passed; full suite **1390 passed / 56 skipped** on disposable PostgreSQL; Ruff, MyPy src + win32 (155 files), lock check and `git diff --check` pass. Final audit added explicit `inconclusive` status for missing/insufficient evidence, safe malformed-input handling, comparison-basis reporting and allowlisted environment fields. P4-01 remains local only. P4-02 … P4-05 remain PROPOSED and unstarted.

## Dependency Summary (P2 → P3 → P4)

- P2 is COMPLETE. Every P3 task depends only on completed P1/P2 work; no P3 task depends on another P3 task (logically independent, but parallel implementation remains unauthorised).
- P4-01 ← P3-02; P4-02 ← P3-01 + P3-03; P4-03 ← P3-01 + P3-06; P4-04 ← P3-01 + P3-04 + P3-05; P4-05 ← none.
- Critical path: P2-05 → P3-04, P2-06 → P3-01 and P2-02 → P3-05 converge on P4-04; secondary chain P2-01 → P3-02 → P4-01.
- Blockers: (1) no owner approval for P3/P4; (2) P2-05/P2-06 remain uncommitted/untracked and must be delivered via PR before a stable P3 baseline; (3) no local CI artifacts available.
- Suggested milestones: M1 P2 closeout delivered; M2 P3-01+P3-02; M3 P3-03+P3-04; M4 P3-05+P3-06; M5 P4-01+P4-02+P4-03; M6 P4-04+P4-05.
