# Tasks

> **SUPERSEDED (2026-11-25):** the dated status sections below are historical snapshots, kept for the record. They are superseded by the latest dated addendum in this file and by CHANGELOG.md; the baseline at that time was 1798 passed / 28 skipped (2026-11-25). **Current verified status (2026-12-01): all 28 P5–P8 task IDs are implemented and merged into `main`; the full suite is 2022 passed / 9 skipped with Ruff and strict MyPy clean.** Do not read an older phase label or test count as current status; see README.md for the live baseline.

> **OWNER DECISION (2026-11-25, superseded):** the owner had decided to keep the repository **PRIVATE** until completion and release; `gh repo view` now reports **PUBLIC**, so "PUBLIC" below is current. Deployment is deferred to the final stage on a free tier (no VPS); live/provider API keys are intentionally unused — offline-first, open-source.

> **FINAL STATE (2026-11-22, v1.2.0):** All 28 P5-P8 task IDs are IMPLEMENTED AND TESTED; PR #19 merged `feature/p4-remaining` into `main`; the repository is PUBLIC. Older status wording below (PROPOSED / NOT STARTED / not merged / earlier test counts) is retained as dated history and is superseded by the final closeout section at the end of this file and by `CHANGELOG.md` [1.2.0]. Authoritative verification: 1732 collected, 1674 passed, 58 skipped.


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
- [x] Implement deterministic transactional local-file persistence initialization and CRUD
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
  - Finalization correction (2026-11-21): `ResearchApplication.build_research_agent()` now lazily creates the per-run limiter, closing the control re-run bypass that previously returned an unbounded gateway. Known limitations remain outside this task's scope: catalog discovery/probe I/O is not governed by the model-call cap, and gateway `aclose()` is not called for process-shared catalogs. *(Dated reconciliation 2026-11-24: the process-global catalog cache is now bounded to `_MAX_CATALOGS = 8` entries in `core/provider_wiring.py`, and per-run provider clients are closed in `ResearchApplication.submit()`'s `finally` block. Catalog discovery/probe I/O is still not counted against the model-call cap.)*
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

## Phase 10 (P4) — Advanced Capabilities and Scale-Out (ALL TASKS IMPLEMENTED LOCALLY — NOT COMMITTED / NOT PUSHED)

No approved P4 definition exists. P4 depends on P3 for four of five tasks. Recommended strictly sequential order: P4-01 → P4-02 → P4-03 → P4-04 → P4-05, after P3 is complete and approved.

- [x] **P4-01 — Performance Regression Evidence Gate** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* no automated comparison of recorded benchmark observations (`docs/DECISIONS.md:131-134`; `docs/TESTING_STRATEGY.md:69-73`). *Scope:* consume P3-02 output; warn-only distributional report; non-blocking in CI. *Dependencies:* P3-02. *Acceptance:* no machine-specific thresholds; CI green on noise; Decision 023 preserved. *Tests:* regression detection, noise/no-false-fail, report format, full gates.
- [x] **P4-02 — Monetary Cost and Usage Accounting (opt-in)** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* no price catalog or monetary estimate (`docs/ARCHITECTURE.md:134`; `docs/policies/COST_POLICY.md:44`). *Scope:* versioned offline catalog; labelled estimates from measured tokens; never used for budget enforcement. *Dependencies:* Phase 6 usage, P3-01, P3-03. *Acceptance:* off by default; estimates labelled with catalog version; missing price → `unknown`; budget unchanged. *Tests:* catalog parsing, cost math, fallbacks, full gates.
- [x] **P4-03 — Live Citation and Source Verification (opt-in)** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* live citation verification explicitly deferred (`docs/policies/CITATION_POLICY.md:60`; `docs/EVIDENCE_VERIFICATION.md:7`). *Scope:* opt-in re-fetch through SSRF guard; advisory results; deterministic fallback. *Dependencies:* P3-06, P2-02, P2-05, P3-01. *Acceptance:* off by default; zero network in mandatory suite; advisory only; SSRF guard enforced. *Tests:* offline fakes, opt-in live skipped by default, SSRF regressions, citation contract tests, full gates.
- [x] **P4-04 — Horizontal Scale-Out and PostgreSQL HA Validation** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* in-process default, manual workers, single PostgreSQL writer (`docs/SCALE.md:4-7, 90-105`; `docs/ARCHITECTURE.md:95, 131`). *Scope:* two-worker test with real PostgreSQL using existing RQ/Redis; document topology, single-writer constraints, replica/failover considerations. *Dependencies:* P3-01, P3-04, P3-05, P1. *Acceptance:* no duplicate runs; documented topology matches tested behaviour; no API change. *Tests:* multi-worker integration, real-PostgreSQL concurrency, queue tests, full gates.
- [x] **P4-05 — Dependency Vulnerability Scanning and Production Operations Hardening** (IMPLEMENTED LOCALLY / NOT COMMITTED). *Problem:* no automated dependency audit; public-service operations unproven (`docs/SECURITY_GUIDELINES.md:44-46, 72`; `PHASE7_ACCEPTANCE_AUDIT.md:54`; `REPORT.md:52`). *Scope:* opt-in non-blocking CI audit job; production secret/admission documentation; no new mandatory local dependency. *Dependencies:* none from P3 (sequenced last). *Acceptance:* mandatory gates offline and $0; audit job non-blocking; limitations documented. *Tests:* workflow syntax check, documentation review, full gates.

**P4 verification (2026-11-21):** P4-01 final audit — 12 focused + 7 benchmark tests passed, full suite 1390 passed / 56 skipped. P4-02 … P4-05 — 30 focused tests passed (2 optional-worker tests skipped), full suite **1408 passed / 58 skipped**; Ruff, MyPy src + win32 (157 files), lock and whitespace checks green. All P4 work is local only: no commit, push or merge.

## Dependency Summary (P2 → P3 → P4)

- P2 is COMPLETE. Every P3 task depends only on completed P1/P2 work; no P3 task depends on another P3 task (logically independent, but parallel implementation remains unauthorised).
- P4-01 ← P3-02; P4-02 ← P3-01 + P3-03; P4-03 ← P3-01 + P3-06; P4-04 ← P3-01 + P3-04 + P3-05; P4-05 ← none.
- Critical path: P2-05 → P3-04, P2-06 → P3-01 and P2-02 → P3-05 converge on P4-04; secondary chain P2-01 → P3-02 → P4-01.
- Blockers: (1) no owner approval for P3/P4; (2) P2-05/P2-06 remain uncommitted/untracked and must be delivered via PR before a stable P3 baseline; (3) no local CI artifacts available.
- Suggested milestones: M1 P2 closeout delivered; M2 P3-01+P3-02; M3 P3-03+P3-04; M4 P3-05+P3-06; M5 P4-01+P4-02+P4-03; M6 P4-04+P4-05.

---

## Post-P4 Proposals (P5–P8) — PROPOSED — NOT APPROVED FOR IMPLEMENTATION

**All entries below are PROPOSED / NOT STARTED / NOT APPROVED.** They are planning candidates only and are BLOCKED pending P4 governance/delivery and separate written owner approval. Full 11-field definitions and measurable acceptance criteria are in `internal-docs/ROADMAP.md`.

**Phase-numbering note.** P2 = Phase 8, P3 = Phase 9, P4 = Phase 10. The new proposals are P5 = Phase 11, P6 = Phase 12, P7 = Phase 13, P8 = Phase 14 — distinct from the frozen Phase 5/6/7/8 history. P4 itself is still governed as PROPOSED (implemented locally, not committed/pushed/merged).

### Phase 11 (P5) — Research Intelligence & Quality (PROPOSED)

- [ ] P5-01 — Source Credibility Assessment: transparent, traceable criteria; no invented scores; domain-alone never sufficient.
- [ ] P5-02 — Citation Verification: every verified claim references evidence records; uncited claims flagged; offline-deterministic path.
- [ ] P5-03 — Contradiction Detection: conflicting evidence preserves both sides with identifiers; no forced consensus.
- [ ] P5-04 — Claim-to-Evidence Mapping: every key claim mapped to supporting/opposing/insufficient evidence with stable IDs.
- [ ] P5-05 — Research Quality Evaluation: separately assertable completeness/evidence-strength/source-diversity/unsupported-claim dimensions.
- [ ] P5-06 — Evidence Coverage Report: each research question marked answered/partial/unanswered; gaps explicitly listed.

### Phase 12 (P6) — Real-World Intelligence & Integration (PROPOSED)

- [ ] P6-01 — Live Search Reliability: normalized errors, bounded retries, validated responses; never fabricate evidence; offline default unchanged.
- [ ] P6-02 — External Research Connectors: question-driven justification; reuse existing tool/registry contracts; opt-in and no mandatory dependency.
- [ ] P6-03 — Data Freshness & Timestamp Validation: undated/stale evidence explicitly flagged against a documented reference time.
- [ ] P6-04 — Provider Fallback & Recovery: explicit deterministic fallback; recorded failure reasons; no invented evidence.
- [ ] P6-05 — Source Deduplication: deterministic URL/content fingerprints; duplicates grouped; no silent cross-source merge.
- [ ] P6-06 — Provider Failure Isolation: single-provider failure contained and recorded; run continues with partial results marked.

### Phase 13 (P7) — Production Readiness & Deployment (PROPOSED)

- [ ] P7-01 — Deployment Architecture & Reproducibility: reproducible documented deployment validated in a clean environment.
- [ ] P7-02 — Container & Runtime Hardening: evidenced, minimal container changes; non-root/minimal surface; local dev unbroken.
- [ ] P7-03 — Environment & Secret Management: no committed/logged secrets; documented `.env.example`; fail-closed secret loading.
- [ ] P7-04 — Database Backup & Recovery: backup/restore executed on a disposable PostgreSQL; restored state verified; no production DB touched.
- [ ] P7-05 — API Security & Access Controls: protected endpoints reject unauthenticated requests; validation and rate limits tested; API contract unchanged.
- [ ] P7-06 — Health Monitoring & Operational Readiness: accurate health/readiness; credential/content-free metrics; auth boundary preserved.

### Phase 14 (P8) — Advanced Autonomous Research & Multi-Agent Intelligence (PROPOSED)

- [ ] P8-01 — Autonomous Research Planner: bounded, contract-conforming sub-tasks; deterministic offline planning.
- [ ] P8-02 — Specialist Agent Coordination: bounded scope and tool budget per delegation; no privilege escalation; traceable.
- [ ] P8-03 — Parallel Research Orchestration: explicit concurrency cap; shared evidence integrity; reuses bounded parallel gateway.
- [ ] P8-04 — Critic & Counter-Argument Engine: evidence-cited critiques; opposing evidence preserved; advisory only.
- [ ] P8-05 — Adaptive Research Loop: gap-triggered extra iterations only; iteration/cost/time bounds enforced; observable.
- [ ] P8-06 — Supervisor, Budget & Safety Control: iteration/cost/time/tool/permission/cancellation limits asserted; no auth/SSRF bypass.

---

## P5–P8 Capability Audit Register (2026-11-21)

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** This register complements the `P5-01`…`P8-06` task list above. It records the capability-level audit from `internal-docs/ROADMAP.md` ("P5–P8 Capability Audit & Detailed Task Register"). Classifications: COMPLETE / PARTIAL / MISSING / BLOCKED / NOT APPLICABLE. Task statuses: NOT_STARTED / AUDIT_COMPLETE / READY_FOR_IMPLEMENTATION / BLOCKED / COMPLETED.

### Already-implemented capabilities — NOT new tasks (23 of 40)

| Capability | Phase | Evidence |
| --- | --- | --- |
| Advanced research planning | P5 | `planning_agent.py::DeterministicPlanningAgent`, `test_plan_task_cap.py` |
| Multi-source information retrieval | P5 | `tools/registry.py:134-173`, `test_source_tools_integration.py` |
| Evidence collection and traceability | P5 | `evidence/*`, `persistence/contracts.py:131`, `test_research_intelligence.py` |
| Fact verification and cross-validation | P5 | `verification/fact_check.py`, `verification/contradictions.py` |
| Structured research reports | P5 | `core/agents/report_agent.py`, `export/`, `test_report_charts.py` |
| Search provider integrations | P6 | `tools/web_tools.py:309-388`, `test_live_research.py` |
| Web content extraction | P6 | `tools/web_tools.py:566-614 WebFetchTool`, `test_web_page_tool.py` |
| Document and PDF ingestion | P6 | `tools/pdf_tool.py`, `tools/document_tool.py`, `tools/ocr.py` |
| Retry and timeout handling | P6 | `runtime/harness.py:243-360`, `tools/source_common.py:94-109` |
| Caching | P6 | `api/research_service.py:161-166`, `test_cache_coherence.py` |
| Integration failure recovery | P6 | `models/routed_gateway.py`, `master_research_orchestrator.py:358-392` |
| Configuration management | P7 | `core/config.py`, `scale/config.py`, `test_config.py` |
| Error handling | P7 | `api/error_handlers.py`, `runtime/harness.py` |
| Persistent task state | P7 | `persistence/*`, `test_postgres_persistence.py` |
| Checkpoint and recovery mechanisms | P7 | `recover_session`/`resume_research`, `test_resume_checkpoint.py` |
| Security and input validation | P7 | `api/main.py`, `test_research_api_auth.py` |
| Performance optimization | P7 | `performance/benchmark.py`, P4-01 regression gate |
| CI/CD and automated testing | P7 | `.github/workflows/quality.yml`, `uv.lock` |
| Dynamic task decomposition | P8 | `planning_agent.py`, `test_plan_task_cap.py` |
| Iterative refinement | P8 | `master_research_orchestrator.py:161-199,540-553` |
| Human approval checkpoints | P8 | `step_gate.py`, `control/service.py`, `test_step_approval.py` |
| Agent failure recovery | P8 | `master_research_orchestrator.py` per-task isolation |
| Final report synthesis | P8 | `core/agents/report_agent.py`, `export/` |

### PARTIAL / MISSING capabilities and their tasks

| Capability | Phase | Classification | Task(s) |
| --- | --- | --- | --- |
| Source credibility evaluation | P5 | PARTIAL | P5-01 |
| Citation accuracy | P5 | PARTIAL | P5-02 |
| Research quality scoring | P5 | PARTIAL | P5-05 |
| Hallucination detection and mitigation | P5 | PARTIAL | P5-07 (new) |
| External API integrations | P6 | PARTIAL | P6-02 |
| MCP-compatible tool integrations | P6 | MISSING | P6-07 (new) |
| Data normalization | P6 | PARTIAL | covered by existing normalization modules |
| Rate limiting | P6 | PARTIAL | P6-08 (new) |
| Secrets management | P7 | PARTIAL | P7-03 |
| Logging and observability | P7 | PARTIAL | P7-06 |
| Execution monitoring | P7 | PARTIAL | P7-06 |
| Deployment readiness | P7 | PARTIAL | P7-01 |
| Supervisor and worker architecture | P8 | PARTIAL | P8-06 |
| Agent-to-agent communication | P8 | PARTIAL | P8-07 (new) |
| Parallel research execution | P8 | PARTIAL | P8-03 |
| Agent coordination | P8 | PARTIAL | P8-02 |
| Research review and critique | P8 | PARTIAL | P8-04 |

### New tasks added by this audit (full 11-field definitions in ROADMAP.md)

| Task ID | Name | Priority | Initial status | Capability |
| --- | --- | --- | --- | --- |
| P5-07 | Hallucination Detection & Mitigation | High | AUDIT_COMPLETE | P5-C8 |
| P6-07 | MCP-Compatible Tool Integration (evaluate then implement) | Medium | BLOCKED | P6-C5 |
| P6-08 | Per-Client Request Rate Limiting | Low | AUDIT_COMPLETE | P6-C8 |
| P8-07 | Explicit Agent-to-Agent Communication Contract | Medium | BLOCKED | P8-C3 |

### Task progress by phase

| Phase | Total tasks | Completed | Pending | Blocked | Implementation-ready |
| --- | ---: | ---: | ---: | ---: | ---: |
| P5 | 7 | 0 | 6 | 0 | 1 |
| P6 | 8 | 0 | 6 | 1 | 1 |
| P7 | 6 | 0 | 6 | 0 | 0 |
| P8 | 7 | 0 | 5 | 1 | 1 |
| **Total** | **28** | **0** | **23** | **2** | **3** |

**Delivery-adjusted task counts (2026-11-22 — derived from the 28 master-tracker task IDs and the four verified delivery commits; "Delivered" means committed and pushed to `feature/p4-remaining`, not merged into `main`):**

| Phase | Total tasks | Delivered (pushed) | Pending or partial | Blocked | Merged into main |
| --- | ---: | ---: | ---: | ---: | ---: |
| P5 | 7 | 3 (P5-06, P5-04, P5-07) | 4 | 0 | 0 |
| P6 | 8 | 1 (P6-08) | 6 | 1 (P6-07) | 0 |
| P7 | 6 | 0 | 6 | 0 | 0 |
| P8 | 7 | 1 (P8-04) | 5 | 1 (P8-07) | 0 |
| **Total** | **28** | **5 (17.9%)** | **21 (75.0%)** | **2 (7.1%)** | **0 (0%)** |

**Status interpretation.** All 24 previously registered tasks (`P5-01`…`P8-06`) carry initial status **AUDIT_COMPLETE** — each has source-level evidence, acceptance criteria and required tests recorded in `ROADMAP.md`. The three tasks counted as "implementation-ready" are the highest-value, lowest-risk candidates (`P5-06` Evidence Coverage Report, `P5-04` Claim-to-Evidence Mapping, `P8-04` Critic & Counter-Argument) and become READY_FOR_IMPLEMENTATION only after owner approval and P4 delivery. `P6-07` and `P8-07` are BLOCKED on a design decision and on `P8-04` respectively. No task is COMPLETED because no P5–P8 implementation has been authorised or performed. *(2026-11-22 supersession: five tasks are now COMPLETE_AND_PUSHED per the delivery reconciliation entry below; this 2026-11-21 statement is retained as history. `P8-07` remains BLOCKED pending an owner design decision, not merely on `P8-04`, which is now delivered.)*

---

## P4 Delivery & Governance Audit — 2026-11-21 (addendum; historical records above unchanged)

Independent verification of P4-01…P4-05. Evidence: local Git history, commit contents, remote-tracking refs, source spot-checks, and a focused test run executed on 2026-11-21.

| Task | Implementation | Tests | Delivery | Governance | Blockers |
|---|---|---|---|---|---|
| P4-01 | VERIFIED — `performance/regression.py` (`compare_benchmarks`, `render_report`, `main`), wired as warn-only CLI/report | VERIFIED — `test_performance_regression.py` | MERGED — commit `c6b9d95` "(#17)", ancestor of `origin/main` | UNDER_REVIEW — no formal APPROVED artifact; owner review in progress | No formal acceptance record; live GitHub/PR/CI status unverifiable (HTTP 404); trackers still say "not merged" |
| P4-02 | VERIFIED — `runtime/cost.py` (`PriceCatalog`, `load_catalog`, `estimate`), `config/price_catalog.json`, wired via `research_service.py:314-323` → `harness.py:229-240`, `CostEstimate` in `contracts.py:112-133`, opt-in `core/config.py:109-111` | VERIFIED — `test_cost_estimation.py` | MERGED — squashed into `origin/main` commit `7fd4746` "(#18)"; local commits `ec26d3a` + `e40c101` have byte-identical content (two-dot diff empty) | UNDER_REVIEW — same as P4-01 | Same as P4-01; stale doc claim "not committed/pushed/merged" |
| P4-03 | VERIFIED — `verification/live.py::live_verify` (`checked`/`unavailable`/`inconclusive`), advisory only; wired `report_agent.py:122-129` under `report["live_verification"]`, never rewrites evidence | VERIFIED — `test_live_citation_verification.py` | MERGED — as P4-02 (PR #18 / `7fd4746`) | UNDER_REVIEW — same as P4-01 | Same as P4-01 |
| P4-04 | VERIFIED — `docs/SCALE.md:107-122` two-worker/HA topology; `tests/unit/test_scale_multiworker.py` | VERIFIED — `test_scale_multiworker.py` (2 optional-worker tests skipped in focused run) | MERGED — as P4-02 (PR #18 / `7fd4746`) | UNDER_REVIEW — same as P4-01 | Same as P4-01; single-writer/no-failover constraints documented, not resolved |
| P4-05 | VERIFIED — `.github/workflows/quality.yml:66-85` opt-in `dependency-audit` job (`vars.ADR_DEPENDENCY_AUDIT_ENABLED` or `workflow_dispatch`, `continue-on-error`, advisory `pip-audit`) | VERIFIED — `test_quality_workflow.py` | MERGED — as P4-02 (PR #18 / `7fd4746`) | UNDER_REVIEW — same as P4-01 | Same as P4-01; no local CI artifacts |

**Focused test execution (actually run 2026-11-21):** `.venv\Scripts\python.exe -m pytest -q tests/unit/test_performance_regression.py tests/unit/test_cost_estimation.py tests/unit/test_live_citation_verification.py tests/unit/test_scale_multiworker.py tests/unit/test_quality_workflow.py` → **30 passed, 2 skipped in 1.14s**. The full suite was **not** re-run in this audit.

**Separate completion dimensions (no blended percentage):**
- Implementation completion: **5 / 5 VERIFIED**.
- Test verification completion: **5 / 5 VERIFIED** by focused run (full-suite/CI re-verification not performed).
- Git delivery completion: **5 / 5 MERGED** to `origin/main` (P4-01 via `c6b9d95`/PR #17; P4-02…05 via `7fd4746`/PR #18).
- Governance approval completion: **0 / 5 APPROVED** — all UNDER_REVIEW; no formal approval artifact exists *(status at time of audit)*.

**Owner acceptance (2026-11-21, dated entry — historical audit above preserved):** P4-01 through P4-05 are now **APPROVED** by explicit owner acceptance. This is a governance record only; it does not claim a new full-suite run or live GitHub PR verification. See `internal-docs/PROJECT_STATUS.md` → "P4 Formal Owner Acceptance".
- Remaining tasks: **0 implementation tasks**; **5 acceptance/governance actions**.
- Outstanding blockers: stale tracker claims, absent formal acceptance record, unverifiable live PR/CI state (HTTP 404 on the repository), no local CI artifacts.

**Delivery evidence detail (do not confuse dimensions):** `origin/main` = `7fd4746`; `git diff origin/main HEAD` is empty (identical trees). `c6b9d95` is an ancestor of `origin/main`; `ec26d3a`/`e40c101` are not (they are the local, un-squashed feature commits whose content was squashed into `7fd4746`). Both `feature/p4-remaining` and `origin/feature/p4-remaining` point at `e40c101`. Live GitHub verification was attempted and failed with HTTP 404 for the repository and PR pages #17/#18; therefore "MERGED" is established from local Git remote-tracking refs and commit messages, not from a live GitHub API response.

---

## P5–P8 Master Implementation Tracker (AUTHORITATIVE — canonical table)

**This is the single canonical tracker.** Other documents reference it; do not duplicate this table elsewhere. Statuses may only use the vocabularies defined below. Update this table whenever a task moves through a workflow stage.

### Approved implementation order (owner-specified; do not reorder without approval)

1. P5-06 — Evidence Coverage Report
2. P5-04 — Claim–Evidence Mapping with Opposing Evidence
3. P8-04 — Research Critic & Counter-Arguments
4. P5-07 — Hallucination Detection
5. P6-08 — Per-client Rate Limiting

### Master tracking table

| Order | Task ID | Task Name | Prompt Status | Audit Status | Implementation Status | Test Status | Review Status | GitHub Status |
|---|---|---|---|---|---|---|---|---|
| 1 | P5-06 | Evidence Coverage Report | APPROVED | COMPLETE | COMPLETED | FOCUSED_PASSED_FULL_SUITE_BLOCKED | ACCEPTED | PUSHED |
| 2 | P5-04 | Claim–Evidence Mapping | APPROVED | COMPLETE | COMPLETED | FOCUSED_PASSED_FULL_SUITE_BLOCKED | NOT_REVIEWED | PUSHED |
| 3 | P8-04 | Research Critic & Counter-Arguments | APPROVED | COMPLETE | COMPLETED | FOCUSED_PASSED_FULL_SUITE_BLOCKED | NOT_REVIEWED | PUSHED |
| 4 | P5-07 | Hallucination Detection | APPROVED | COMPLETE | COMPLETED | FOCUSED_PASSED_FULL_SUITE_BLOCKED | NOT_REVIEWED | PUSHED |
| 5 | P6-08 | Per-client Rate Limiting | APPROVED | COMPLETE | COMPLETED | FOCUSED_PASSED_FULL_SUITE_BLOCKED | NOT_REVIEWED | PUSHED |

**Status update (2026-11-21):** P5-06 moved to PROMPT=APPROVED (owner authorized implementation), AUDIT=COMPLETE, IMPLEMENTATION=COMPLETED, TEST=PASSED (focused P5-06 and regression evidence above), REVIEW=NOT_REVIEWED, GITHUB=NOT_COMMITTED. Implementation and test evidence are recorded per task below. This does **not** mark P5-06 accepted: owner review and GitHub delivery are outstanding. Tasks 2–5 remain untouched, pending and NOT_STARTED.

**P5-06 correction update (2026-11-21 — dated; record above preserved):** findings F-01…F-05, F-07 and F-08 from the final read-only review were corrected inside P5-06 scope: advisory failures now emit a sanitized structured warning plus a bounded `coverage_error` diagnostic; objectives are aggregated across the full plan history with evidence-corroborated classification; duplicate Markdown sections were removed; gap de-duplication uses full normalized text before display truncation; zero-score reports explain why the reused score is not meaningful. Evidence: 24 P5-06 unit tests + 2 offline integration tests passed; broader regression set 153 passed / 22 skipped / 9 failed (all `ADR_DATABASE_URL` configuration errors); Ruff clean; MyPy clean (158 source files); `git diff --check` clean. P5-06 REVIEW remains **NOT_REVIEWED** and GITHUB remains **NOT_COMMITTED** pending owner acceptance and separate delivery authorization. Tasks 2–5 and P4 acceptance records are untouched.

**Owner formal acceptance and delivery authorization (2026-11-21, dated entry — supersedes the pending wording above without rewriting it):** the owner formally accepted P5-06 — Evidence Coverage Report. Canonical status is now REVIEW=ACCEPTED, IMPLEMENTATION=COMPLETED, TEST=FOCUSED_PASSED_FULL_SUITE_BLOCKED, GITHUB=DELIVERY_AUTHORIZED. The disclosed limitation is preserved: 26 focused tests pass, but the DB-backed full suite remains blocked because `ADR_DATABASE_URL` is not configured; no claim of a full-suite pass is made. Staging/commit/push authorization is limited to P5-06 files. Tasks 2–5 (P5-04, P8-04, P5-07, P6-08) remain PENDING and untouched; P4-01…P4-05 remain APPROVED.

**Delivery reconciliation (2026-11-22 — dated entry; supersedes the stale "PENDING / untouched / NOT_COMMITTED" status wording above for all five tasks without rewriting history):** Git evidence confirms all five tasks are **COMPLETE_AND_PUSHED** to `feature/p4-remaining`. Phase distinctions are explicit: implemented (source + wiring present), tested locally (focused suites green), committed (exact hashes below), pushed to the feature branch (local HEAD, remote-tracking ref and live remote all equal `f53273cab0005ef1549ca56e94d5515df9850a1c`, 0 ahead / 0 behind), **not merged into `main`**, and **no PR created or merged** (no PR refs found; none of the four commits is an ancestor of `origin/main`).

- P5-06 — Evidence Coverage Report — commit `ded49d40cc7565c373ebf018d277380d26b19d0` — 29 focused tests passed, 1 skipped, 1 DB-dependent integration test BLOCKED (`ADR_DATABASE_URL` unset).
- P5-04 — Claim–Evidence Mapping — commit `29873ce395b2634fa66ae7d9c7c9f345f58450eb` — 15 focused tests passed.
- P6-08 — Per-client Rate Limiting — commit `099006dff322519a53b2dda0a7e87ed1909116d7` — 22 dedicated tests and 3 config tests passed; Ruff, MyPy `src` + `--platform win32`, `git diff --check` green.
- P8-04 — Research Critic & Counter-Arguments — commit `f53273cab0005ef1549ca56e94d5515df9850a1c` — 16 focused tests passed.
- P5-07 — Hallucination Detection — commit `f53273cab0005ef1549ca56e94d5515df9850a1c` — 16 focused tests passed; 32 dedicated and 75 combined regression tests passed, Ruff/MyPy (161 files, both platforms) green.

All five remain **PUSHED-only**; the GITHUB=DELIVERY_AUTHORIZED value above is retained as history and superseded by GITHUB=PUSHED in the master table. Review status is unchanged except P5-06 (ACCEPTED); no other task has a recorded formal acceptance. Full-suite verification stays BLOCKED where it depends on PostgreSQL configuration.

### Allowed status vocabularies

- **PROMPT:** PENDING · PREPARED · APPROVED
- **AUDIT:** PENDING · IN_PROGRESS · COMPLETE · BLOCKED
- **IMPLEMENTATION:** NOT_STARTED · IN_PROGRESS · COMPLETED · BLOCKED
- **TEST:** NOT_STARTED · IN_PROGRESS · PASSED · FAILED · BLOCKED
- **REVIEW:** NOT_REVIEWED · IN_REVIEW · APPROVED · CHANGES_REQUIRED
- **GITHUB:** NOT_COMMITTED · COMMITTED_LOCAL · PUSHED · PR_OPEN · MERGED

### Per-task tracking records

**1. P5-06 — Evidence Coverage Report**
- Objective: surface answered/unanswered research questions, evidence coverage, missing evidence, gaps and limitations in the delivered report; reuse existing evaluation results; no new scoring system.
- Dependencies: `EvaluationResult.gaps`, `ResearchState.evaluation_history`, `offline_eval._coverage()`; owner approval; P4 acceptance.
- Relevant source files: `src/deep_research/core/agents/report_agent.py`, `src/deep_research/verification/coverage.py` (proposed new), `tests/unit/test_evidence_coverage.py` (proposed new).
- Acceptance criteria: full set in `internal-docs/ROADMAP.md` → "Post-P4 Planning Proposals — P5-06"; additive report fields; deterministic offline path.
- Required tests: gap/no-gap/partial-coverage fixtures, report-section test, no-fabrication regression, full quality gates.
- Implementation prompt reference: P5-06 readiness report (`internal-docs/PROJECT_STATUS.md`, "P5-06 Readiness Report").
- Implementation evidence (2026-11-21): `src/deep_research/verification/coverage.py` (new) builds an additive `report["coverage"]` from `EvaluationResult.gaps`, `ResearchState.evaluation_history`, `offline_eval._coverage()` and `ClaimVerifier` verdicts; `report_agent.py` adds an optional `plan` argument and inserts one advisory section; `master_research_orchestrator.py` passes the active plan; `fact_check.py`/`charts.py` skip the new advisory section when extracting claims/charts.
- Test evidence (2026-11-21, after corrections): `tests/unit/test_evidence_coverage.py` — **24 passed**; both P5-06 offline integration tests — **2 passed**; combined focused run — **26 passed**; broader regression set (incl. auth tests) — **153 passed, 22 skipped, 9 failed** (all 9 fail with `DatabaseConfigurationError: ADR_DATABASE_URL is required`). Earlier full unit suite (pre-correction) — 1274 passed / 73 skipped / 79 failed / 27 errors, all environmental DB-configuration failures verified by traceback. Ruff: all checks passed. MyPy strict: 158 source files, no issues. `git diff --check`: clean.
- Code review result: ACCEPTED by owner (2026-11-21 formal acceptance recorded above).
- Git commit SHA: `ded49d40cc7565c373ebf018d277380d26b19d0`. GitHub PR URL: none. Delivery status: COMPLETE_AND_PUSHED to `feature/p4-remaining` (2026-11-22); NOT merged into `main`.
- Remaining blockers: GitHub PR review/merge into `main`; full-suite verification remains BLOCKED until a PostgreSQL instance is configured via `ADR_DATABASE_URL` (one DB-dependent integration test cannot pass locally).

**2. P5-04 — Claim–Evidence Mapping with Opposing Evidence**
- Objective: attach supporting and opposing evidence to claims with stable identifiers in the delivered report.
- Dependencies: `Claim.supported_by`, `find_contradictions`, `_CitationBuilder` stable IDs; P5-06 first.
- Relevant source files: `src/deep_research/evidence/claim.py`, `src/deep_research/core/agents/report_agent.py`, `src/deep_research/verification/contradictions.py`.
- Acceptance criteria: see ROADMAP P5-04. Required tests: `tests/unit/test_claim_evidence_map.py` (proposed).
- Implementation/test/review/Git evidence (updated 2026-11-22): IMPLEMENTED (source + report/analysis/orchestrator wiring in commit `29873ce395b2634fa66ae7d9c7c9f345f58450eb`); TESTED (15 focused tests passed); COMMITTED and PUSHED to `feature/p4-remaining`; NOT merged into `main`; no PR created. Review: NOT_REVIEWED (no formal acceptance recorded).
- Remaining blockers: GitHub PR review/merge into `main`; formal owner acceptance; DB-backed full-suite verification BLOCKED without `ADR_DATABASE_URL`.

**3. P8-04 — Research Critic & Counter-Arguments**
- Objective: bounded advisory critic that challenges conclusions with preserved opposing evidence; never silently rewrites claims.
- Dependencies: `find_contradictions`, `ClaimVerifier` verdicts, P5-04.
- Relevant source files: `src/deep_research/verification/critic.py` (proposed new), `src/deep_research/core/agents/report_agent.py`.
- Acceptance criteria: see ROADMAP P8-04. Required tests: `tests/unit/test_critic.py` (proposed).
- Implementation/test/review/Git evidence (updated 2026-11-22): IMPLEMENTED (`verification/critic.py` + `report_agent.py` advisory wiring); TESTED (16 focused tests passed; 32 dedicated and 75 combined regression tests passed with P5-07); COMMITTED and PUSHED to `feature/p4-remaining` in commit `f53273cab0005ef1549ca56e94d5515df9850a1c`; NOT merged into `main`; no PR created. Review: NOT_REVIEWED.
- Remaining blockers: GitHub PR review/merge into `main`; formal owner acceptance. P5-04 dependency is satisfied (delivered).

**4. P5-07 — Hallucination Detection**
- Objective: grounding status per report claim; flag unsupported/contradicted claims without fabrication.
- Dependencies: P5-02 verification, existing `ClaimVerifier`.
- Relevant source files: `src/deep_research/verification/fact_check.py`, `src/deep_research/verification/text.py`, `src/deep_research/core/agents/report_agent.py`.
- Acceptance criteria: see ROADMAP P5-07 (11-field definition). Required tests: `tests/unit/test_hallucination_guard.py` (proposed).
- Implementation/test/review/Git evidence (updated 2026-11-22): IMPLEMENTED (`verification/grounding_guard.py` + `report_agent.py` advisory wiring); TESTED (16 focused tests passed; 32 dedicated and 75 combined regression tests passed with P8-04); COMMITTED and PUSHED to `feature/p4-remaining` in commit `f53273cab0005ef1549ca56e94d5515df9850a1c`; NOT merged into `main`; no PR created. Review: NOT_REVIEWED.
- Remaining blockers: GitHub PR review/merge into `main`; formal owner acceptance. P8-04 dependency is satisfied (delivered).

**5. P6-08 — Per-client Rate Limiting**
- Objective: opt-in per-client/per-token request-rate limiting alongside the existing global concurrency semaphore.
- Dependencies: P7-05 auth boundary; existing `ResearchRunSemaphore`.
- Relevant source files: `src/deep_research/api/main.py`, `src/deep_research/core/config.py`, `tests/unit/test_api_rate_limit.py` (proposed).
- Acceptance criteria: see ROADMAP P6-08 (11-field definition). Required tests: threshold/per-client/disabled-default.
- Implementation/test/review/Git evidence (updated 2026-11-22): IMPLEMENTED (`api/main.py` keyed limiter + middleware hook, `core/config.py` opt-in settings); TESTED (22 dedicated + 3 config tests passed; Ruff, MyPy `src` + `--platform win32`, `git diff --check` green; 4 non-blocking review findings recorded); COMMITTED and PUSHED to `feature/p4-remaining` in commit `099006dff322519a53b2dda0a7e87ed1909116d7`; NOT merged into `main`; no PR created. Review: NOT_REVIEWED.
- Remaining blockers: GitHub PR review/merge into `main`; formal owner acceptance. P5-07 dependency is satisfied (delivered). Non-blocking review findings are explicitly deferred, not defects blocking delivery.

**Tracking rules (enforcement):** never mark a task COMPLETED without implementation and test evidence; never mark GitHub delivery complete merely because local tests passed; record commit SHA and PR URL only when they actually exist; update this table at every workflow transition.

---

## 2026-11-22 — Nine-Task Batch Assessment and Local Implementation (addendum; history above unchanged)

**Owner authorization.** The 2026-11-22 implementation request explicitly assigned P7-01, P7-02, P8-02, P8-03, P8-06, P6-02, P6-07, P7-04 and P8-07, supplied the P8-07 design direction (typed, validated envelopes), and made P6-07 conditional on genuine interview value. That supersedes the blanket "PROPOSED / BLOCKED pending approval" wording **for these nine tasks only**. No commit, push, PR, merge, tag or release was performed. Baseline branch `feature/p4-remaining`, HEAD `f53273cab0005ef1549ca56e94d5515df9850a1c`.

| Task | Status | Implementation evidence | Test evidence | Delivery / limitation |
| --- | --- | --- | --- | --- |
| P7-01 Deployment Architecture & Reproducibility | **PARTIAL** | `docs/DEPLOYMENT.md`; topology matches `Dockerfile` / `docker-compose.yml`; runbook + limitations | `tests/unit/test_deployment_architecture.py`; `docker compose config` exit 0 with locally generated placeholder passwords | Full image build needs PyPI, so clean-environment build is not validated offline |
| P7-02 Container & Runtime Hardening | **PARTIAL** | Evidenced gaps fixed: `cap_drop: [ALL]`, `no-new-privileges`, `pids_limit: 256` on `api`; README loopback publish; Dockerfile already non-root | Deployment static tests + compose config | No offline `docker build` (dependency resolution requires network); no vulnerability scan DB |
| P7-04 Database Backup & Recovery | **COMPLETE_AND_TESTED_LOCALLY** | `persistence/backup.py`; `docs/DATABASE_BACKUP_RECOVERY.md`; production guard, credential-free argv, fail-closed schema check | `tests/unit/test_backup_recovery.py` (5); **live** disposable PG16 round-trip: seeded 2, exported 2, restored 2, state match, schema mismatch rejected; container removed | Full-cluster physical dump/restore remains an operator procedure; logical layer covers `research_sessions` only |
| P8-07 Agent-to-Agent Communication Contract | **COMPLETE_AND_TESTED_LOCALLY** | `domain/research/agent_message.py`; additive bounded `ResearchState.messages`; orchestrator gap/evidence/report handoffs | `tests/unit/test_agent_communication.py` (6); full suite green | Opt-in additive field; default report output unchanged |
| P8-02 Specialist Agent Coordination | **COMPLETE_AND_TESTED_LOCALLY** | `core/agents/coordination.py`: registry, explicit scope, per-delegation tool budget, no-escalation intersection, trace record | `tests/unit/test_specialist_coordination.py` (5) | Additive opt-in contract; orchestrator adoption is a follow-up |
| P8-03 Parallel Research Orchestration | **COMPLETE_AND_TESTED_LOCALLY** | `core/orchestration/parallel.py` task semaphore (configured via `agent_max_parallel_research_tasks`) + deterministic `TaskEvidence` aggregation; wired into orchestrator | `tests/unit/test_bounded_parallel_orchestration.py` (5); existing parallel tests preserved | Complements (does not replace) the P2-05 model-call cap |
| P8-06 Supervisor, Budget & Safety Control | **PARTIAL** | `core/orchestration/supervisor.py`: CancellationToken, per-agent permission matrix, harness limit assertions; opt-in wiring | `tests/unit/test_safety_supervisor.py` (6) | No main-API cancellation endpoint; cost remains advisory (not enforced) |
| P6-02 External Research Connectors | **PARTIAL** | `docs/EXTERNAL_CONNECTOR_ASSESSMENT.md`: question-driven justification for the existing 7 keyless tools + Tavily; explicit "no new connector justified" decision | Existing offline provider tests remain green; no new connector code | Structured-data/news connector deferred until a concrete question and owner direction exist |
| P6-07 MCP-Compatible Tool Integration | **COMPLETE_AND_TESTED_LOCALLY** | `tools/mcp_adapter.py`: deterministic descriptor-only adapter over `ToolRegistry`; opt-in `mcp_descriptors_enabled`; documented value decision | `tests/unit/test_mcp_compatibility.py` (4) | No MCP server/transport by design; zero network in mandatory suite |

**Counts after this batch (28 authoritative IDs).** COMPLETE_AND_PUSHED: 5 (unchanged). COMPLETE_AND_TESTED_LOCALLY: **12** = the 5 new tasks above plus the 7 pre-existing working-tree implementations present at baseline (P5-01 source credibility, P5-02 citation verification, P5-05 quality evaluation, P6-03 freshness, P6-05 source dedup — Group A; P7-03 environment configuration, P7-06 readiness snapshot — Group B). PARTIAL: 4 (P7-01, P7-02, P8-06, P6-02). BLOCKED: **0** (P6-07 and P8-07 design decisions resolved by this batch's explicit scope). NOT_STARTED: 7 (P5-03, P6-01, P6-04, P6-06, P7-05, P8-01, P8-05). Local completion = 17/28 = **60.7%**; pushed-only delivery remains 5/28 = 17.9%; merged into `main` = 0/28.

**Verification (actually executed 2026-11-22):** focused new/regression batch 54 passed; full suite against a disposable PostgreSQL 16.15 container **1580 passed, 58 skipped** (0 failures); Ruff clean; MyPy strict `src` clean (173 files); `git diff --check` clean; `docker compose config` exit 0. The pre-existing Group A/B tests are included in that full-suite result. No live model, paid API or external credential was used.

---

## 2026-11-22 — Final delivery reconciliation (supersedes all "PUSHED-only / not merged" wording above)

**Authoritative Git evidence:** `85041af765920dcf07fde48d99bb8b380485c08d` is the merge commit "Merge pull request #19 from LeelaissakAttota/feature/p4-remaining"; `f3fa547f4ea683776aac034c09b767797e0e3023` (`main`, `origin/main`, `origin/HEAD`) is the subsequent synchronization commit and is identical to the remote. The feature branch `feature/p4-remaining` (`8b12fd7`) was merged into `main` via that PR.

**Supersession:** the five tasks previously recorded as `COMPLETE_AND_PUSHED` / `GITHUB=PUSHED` in the master tracking table above are now **COMPLETE_AND_MERGED into `main`**. The master table's `GITHUB` column value `PUSHED` is retained as history; the current value for all five rows is `MERGED` (PR #19, merge commit `85041af`).

| Task | Delivery commit | Current GitHub status |
| --- | --- | --- |
| P5-06 Evidence Coverage Report | `ded49d4` | MERGED into `main` (PR #19) |
| P5-04 Claim–Evidence Mapping | `29873ce` | MERGED into `main` (PR #19) |
| P6-08 Per-Client Rate Limiting | `099006d` | MERGED into `main` (PR #19) |
| P8-04 Research Critic & Counter-Arguments | `f53273c` | MERGED into `main` (PR #19) |
| P5-07 Hallucination Detection | `f53273c` | MERGED into `main` (PR #19) |

**Test-count supersession:** the authoritative full-suite result is now **1732 collected, 1674 passed, 58 skipped** (Windows 11, Python 3.12, 2026-11-22, commit `f3fa547`, disposable PostgreSQL 16.15). Earlier 1638/1580/58 (`85041af`) and 1580/58 (earlier batch) counts are retained as labelled history, not corrections.

**Still genuinely open (do not mark complete):** the 4 PARTIAL tasks (P7-01, P7-02, P8-06, P6-02) and the 7 NOT_STARTED tasks (P5-03, P6-01, P6-04, P6-06, P7-05, P8-01, P8-05) from the 2026-11-22 addendum above. Local completion remains 17/28 = 60.7%; merged into `main` is now 5/28 = 17.9% for the P5–P8 register (the Phase 0–10 baseline remains fully delivered). Production readiness, image CVE remediation, public visibility and deployment manifests are tracked in `internal-docs/FINAL_PROJECT_AND_DEPLOYMENT_AUDIT.md` and addressed by `render.yaml`, `docs/SECURITY_SCAN_SUMMARY.md` and `docs/BACKUP_RESTORE_EVIDENCE.md`.

---

## 2026-11-22 — Final implementation closeout (supersedes the open-task note immediately above)

Owner authorised the remaining 11 tasks; all are now implemented with offline/mock-only test evidence and integrated into one commit. The master tracker's PARTIAL / NOT_STARTED values are retained as history; current status for every one of the 28 authoritative IDs is **IMPLEMENTED AND TESTED**.

| Task | Implementation | Test evidence |
| --- | --- | --- |
| P8-06 | `POST /control/runs/{id}/cancel` wired to `CancellationToken`; `CostBudget` hard pre-reservation (opt-in `cost_hard_cap_usd`) in `runtime/cost.py` + `api/research_service.py` | `test_control_api.py`, `test_safety_supervisor.py`, `test_cost_estimation.py` |
| P7-05 | Multiple scoped tokens (`DEEP_RESEARCH_API_TOKENS`) in `security/api_tokens.py`; scopes `research:submit`, `research:read`, `control:admin`; legacy single-token path unchanged | `test_api_scoped_tokens.py` (new), full API auth/rate-limit regressions |
| P6-01 | `tools/reliability.py`: normalized error taxonomy, bounded deterministic backoff, response validation, never fabricates evidence | `test_live_search_reliability.py` (14 new) |
| P6-04 / P6-06 | `models/provider_recovery.py`: ordered fallback chain, recorded redacted reasons, per-provider isolation; additive wiring in `routed_gateway.py` | `test_provider_fallback.py` (10), `test_provider_isolation.py` (12) |
| P5-03 | `build_contradictions()` / `contradictions_report_markdown()` preserve both sides with IDs; advisory section in `report_agent.py` | `test_contradiction_report.py` (4) |
| P8-01 | `SubTaskContract` with stable ID, explicit scope and tool budget in `planning_agent.py` | `test_autonomous_planner.py` (4) |
| P8-05 | Opt-in gap-triggered adaptive iterations with budget blockers and `adaptive_iteration`/`adaptive_stop` events | `test_adaptive_loop.py` (8) |
| P6-02 | Keyless opt-in `sec_filings` connector with a concrete question-driven justification in `docs/EXTERNAL_CONNECTOR_ASSESSMENT.md` | `test_sec_connector.py` (9) |
| P7-01 | Clean-environment rebuild evidence recorded in `docs/DEPLOYMENT.md` | recorded image digest re-verified |
| P7-02 | Optional `Dockerfile.distroless` evaluated; NOT adopted (2 Critical / 119 High vs 0 Critical / 56 High on default slim). Risk acceptance with compensating controls recorded | distroless build + smoke + scan evidence; `docker compose config -q` |
| PITR | Opt-in WAL/PITR helper `persistence/pitr.py` with credential-free argv; live WAL replay remains an operator step | `test_pitr_backup.py` (9), `test_backup_recovery.py` (6) |

**Authoritative integrated verification (executed after merging all four implementation streams):** full suite on a disposable PostgreSQL 16.15 container — **1732 collected, 1674 passed, 58 skipped, 0 failed**; Ruff clean; MyPy strict `src` clean (178 files) for both default and `--platform win32`; `git diff --check` clean. All 28 P5–P8 task IDs are now IMPLEMENTED AND TESTED; the capability register moves from 26/40 to 40/40 addressed, with the residual container-CVE risk and operator-only PITR validation explicitly documented rather than claimed as closed.

**Residual, explicitly documented (not implementation gaps):** 56 High image findings have no upstream fix on the pinned current base (distroless experiment was worse); WAL replay/PITR is code-and-test ready but live replay is an operator step; adaptive iterations and the cost cap are opt-in; cancellation is cooperative at gate/queue boundaries; the SEC connector and reliability/recovery layers are opt-in and off in mandatory tests.

## 2026-11-25 — Engineering follow-up to the independent audit (addendum)

`internal-docs/AUDIT_2026-11-25.md` records the evidence. Nine engineering findings were fixed with regression tests (forwarded-header trust, untrusted-content framing, external-API budget for live web tools, adaptive-iteration wiring, search deadline, conservative token charge, LRU cache, two strengthened assertions, bounded decision log); `uv.lock` was regenerated for `defusedxml`, and Ruff/MyPy/lock gates are green. This does not change the 28-task P5–P8 status, and no commit or deployment was performed.
