# Roadmap

## Phase 0: Project Foundation (Aug 11)
- Project directory inspection
- Master architecture verification
- Repository structure initialization
- Authoritative documentation creation
- Architecture documentation
- Project rules establishment
- Roadmap freeze (Phases 0-7)
- Testing strategy establishment
- Model, cost, evidence/citation, security policies
- Git workflow establishment
- Python project metadata/configuration
- Lint/type/test foundations (if appropriate)
- .gitignore and environment example
- Git initialization (if needed and safe)
- Phase 0 artifact validation

## Phase 1: Core Foundation (Aug 12)
- Configuration system
- Core domain contracts (ResearchRequest, ResearchPlan, etc.)
- Model/tool abstractions
- API foundation (FastAPI)
- Testing foundation (unit tests)

## Phase 2: Master Research Orchestrator (Aug 13)
- Master Research Orchestrator
- Planning capability
- Research capability
- Analysis/Synthesis capability
- Evaluation/Reflection capability
- Report agent contracts
- Core agentic coordination

## Phase 3: Multimodal Research Capabilities (Aug 13-14)
- Tool registry
- Dynamic tool selection
- Web/website research
- Document/PDF research
- Image/video/structured research (where practical)
- Evidence normalization
- Source provenance
- Citation foundation

## Phase 4: Deep Research Workflow (Aug 14-15)
**Status: Complete (2026-08-14)**

- Bounded agentic research loop
- Research state graph
- Evidence gap detection
- Evaluation
- Reflection
- Replanning
- Termination logic

## Phase 5: Research Intelligence (Aug 15)
**Status: Complete (2026-08-13)**

- Context management
- Context selection/compression
- Research memory
- Research history
- Evidence retrieval
- Research-state persistence (where appropriate)

## Phase 6: Reliability and Product Integration (Aug 16)
**Status: Complete (2026-08-14)**

- Runtime harness
- Retries
- Timeouts
- Budgets
- Failure recovery
- Model routing/fallback
- Observability
- Reporting
- UI/API integration

## Phase 7: Final Integration (Aug 16-17)
**Status: Complete (2026-08-14)**

- End-to-end testing
- Adversarial testing
- Stabilization
- Performance review
- Security review
- Demo scenarios
- README/GitHub packaging
- Resume release

Phase 7 completes the frozen Phase 0–7 roadmap. Phase 0–7 history, acceptance records and P1 decisions remain unchanged.

## Phase 8 (P2): Performance and Scalability — APPROVED

**Status: Approved (2026-11-20); all six Phase 8 (P2) tasks complete (2026-11-21).** `P2` is the roadmap designation of **Phase 8**. P2-01 through P2-06 are complete with recorded evidence; no Phase 8 task remains. This contract supersedes only the earlier statement that no Phase 8 contract existed; it does not rewrite Phase 0–7 history, acceptance records, or the P1 PostgreSQL decisions.

**Objective:** establish measurable performance/scalability baselines, then improve specific paths only where before/after evidence justifies the change, without altering Phase 0–7 behaviour or P1 persistence guarantees.

**Boundaries:** deterministic offline validation only; no live model or paid API calls, production databases, new mandatory dependencies, SQLite reintroduction, or changes to Decisions 017–022. All mandatory validation remains cost $0.

### Approved tasks (ALL COMPLETE as of 2026-11-21; original sequential rule retained as history)

- **P2-01 — Performance Benchmark Baseline** (COMPLETE; original approval state: NOT STARTED). *Scope:* deterministic offline harness using stdlib `time.perf_counter` and existing fixtures; measure retrieval paths (local vector store, RAG hybrid with fake embeddings) and one offline orchestrator run with deterministic mocks; record median and p95 locally (gitignored). *Acceptance:* runs with no network, credentials or database; reproducible median/p95; method documented; no performance claim without before/after evidence; no machine-specific timing pass/fail thresholds. *Dependencies:* none. *Tests:* harness tests plus full quality gates. *DoD:* harness implemented, evidence recorded, docs updated, gates green.
- **P2-02 — HTTP Connection Pooling** (COMPLETE; original approval state: NOT STARTED). *Scope:* shared injectable `httpx` client policy for model providers; remove per-call client creation; configurable limits/timeouts with safe lifecycle; no behaviour change. *Acceptance:* injected fake transport proves reuse and configured limits; timeout/retry/budget semantics unchanged; no regressions. *Dependencies:* P2-01 (baseline). *Tests:* provider tests with fake transports plus full gates. *DoD:* code, tests, before/after measurements, docs, gates green.
- **P2-03 — Vector Search Optimization** (COMPLETE; original approval state: NOT STARTED). *Scope:* improve local vector search / RAG index query paths; ANN/index tuning only with measured justification; preserve top-k correctness parity. *Acceptance:* measured before/after with P2-01 harness; top-k IDs/scores parity; pgvector path unaffected. *Dependencies:* P2-01. *Tests:* retrieval parity and vector-store tests plus full gates. *DoD:* code, tests, evidence-backed results, docs, gates green.
- **P2-04 — RAG Reranking Integration** (COMPLETE; original approval state: NOT STARTED). *Scope:* wire the existing `memory/reranker.py` (cross-encoder with lexical fallback) into the RAG query path behind configuration; keep cross-encoder optional. *Acceptance:* default behaviour preserved; deterministic lexical fallback; no new mandatory dependency; offline fixtures only. *Dependencies:* P2-01; **independent of P2-03** (see evidence below). *Tests:* RAG/reranker tests plus full gates. *DoD:* code, tests, documented config, docs, gates green.
- **P2-05 — Parallel Model Execution** (COMPLETE; original approval state: NOT STARTED). *Scope:* bounded deterministic parallel model calls where safe; explicit concurrency cap; harness/budget accounting and result ordering unchanged. *Acceptance:* no duplicate budget charges; identical timeout/retry/failure semantics; mock-only tests. *Dependencies:* P2-02 (shared client), P2-01 (baseline). *Tests:* `tests/unit/test_parallel_model_execution.py` (13 passed after finalization, including cancellation, `wait_for` timeout, control re-run bounded wiring and offline agent gateway). *Finalization:* control re-run path now creates the per-run limiter lazily, closing a cap bypass. *DoD:* code, tests, measured evidence, docs, gates green.
- **P2-06 — Prometheus Metrics** (COMPLETE; original approval state: NOT STARTED). *Scope:* opt-in counters/histograms for latency, calls, errors and cache hits; no secrets or user content in labels; optional dependency only. *Acceptance:* disabled by default; in-memory collector tests; security review of emitted fields. *Dependencies:* P2-01 (what to measure), P2-05 (behaviour to instrument). *Tests:* `tests/unit/test_observability_metrics.py` (15 passed after finalization, including valid histogram buckets, counter monotonicity, concurrent updates, sensitive-content exclusion and model-call instrumentation). *Finalization:* fixed histogram bucket double-counting; enforced metric types and bounded labels; wired `adr_model_calls_total` once per real provider attempt at `GuardedModelGateway`. *DoD:* code, tests, security review, docs, gates green.
- **Final validation (2026-11-21):** focused P2 tests **28 passed**; related tests **71 passed, 2 skipped** (3 `test_memory_wiring.py` failures observed only without `ADR_DATABASE_URL`); full suite against a freshly started disposable PostgreSQL container **1346 passed, 56 skipped**; Ruff, MyPy `src` and `--platform win32` (154 files) and `uv lock --check --offline` all exit 0.
- **Delivery closed (2026-11-21):** PR #15 merged into `main` (squash commit `d350c953edc63c445514f3143d5147197949bbb9`) from clean feature commit `2bc5ba055c9ff4f9f468a860ee906501f152bf5d`; GitGuardian and Python 3.11/3.12/3.13 CI passed. The synthetic GitGuardian fixture was purged from reachable history, not allowlisted. P3/P4 scope below remains PROPOSED and unchanged.

### Order and dependency decision

`P2-01 → {P2-02, P2-03} → P2-04 → P2-05 → P2-06`. Sequential implementation only; parallel task work is not authorised.

**P2-04 does not depend on P2-03.** Evidence (read-only code audit): `src/deep_research/rag/service.py:60–77` builds candidates from BM25 (`bm25_scores`) and `index.vector_search`, then fuses them with RRF; it never imports a reranker. `src/deep_research/memory/reranker.py:14–60` defines `Reranker.score(query, texts) -> list[float]` and `rerank(reranker, query, items: list[tuple[str, str]], top_k)` — an interface over `(id, text)` pairs with no coupling to vector index internals, embeddings, or similarity implementation. Existing `Hit` objects already carry `chunk.text`, so reranking can be applied without changing vector search. P2-01 remains a prerequisite only for measuring any claimed effect.

Post-Phase-7 work (dashboard, live mode, multimodal, GraphRAG, demo-readiness)
shipped before this Phase 8 (P2) contract was approved and remains outside P2 scope.

## Phase 9 (P3): Reliability and Operational Readiness Closure — PROPOSED — NOT APPROVED

**Status: IMPLEMENTED LOCALLY (2026-11-21) — ALL SIX TASKS P3-01 … P3-06 VERIFIED — NOT COMMITTED, NOT PUSHED, NOT MERGED.** Owner authorization to implement was given in the P3 completion task; the earlier "PROPOSED / NOT APPROVED" status is retained above as the original record. No P3 delivery has been made to GitHub.

**Origin and approval status.** No approved P3 definition exists in this repository. `docs/DECISIONS.md:31-32` records `## Future Phases [TBD]`; the last approved contract in this roadmap is Phase 8 (P2); and no ADR, commit message, task list or status document defines P3. Repo-wide search for `P3`, `P4`, `Phase 9` and `Phase 10` in tracked docs and source returned no definition. Everything in this section is therefore a **proposal derived from concrete repository evidence**, not a previously approved commitment. Under the P-designation (`P2` = Phase 8), P3 is the proposed successor phase = Phase 9.

**Phase objective.** Close the reliability, measurement and security limitations that remain at the end of P2, so that the delivered performance work is observable, reproducible and safe in realistic operation, without changing Phase 0–7 behaviour or P1 persistence guarantees.

**Boundaries.** Mandatory validation stays deterministic, offline and $0; no live model or paid API call in mandatory tests; no new mandatory dependency; no SQLite reintroduction; no change to Decisions 017–024; no scope change to P1 or P2. The approved sequential-only rule (`P2-01 → {P2-02, P2-03} → P2-04 → P2-05 → P2-06`) is inherited: parallel task implementation is not authorised.

**Status legend (used across all planning documents).** COMPLETE = independently verified implemented and tested · IN PROGRESS = authorised and underway · NOT STARTED = approved but not begun · BLOCKED = authorised but impeded · PROPOSED = documented only, not approved · APPROVED = owner-authorised.

### Tasks (all implemented locally and verified 2026-11-21; not committed or pushed)

#### P3-01 — Metrics Scrape Exposure with Preserved Auth Boundary
1. **Task ID:** P3-01
2. **Task name:** Metrics Scrape Exposure with Preserved Auth Boundary
3. **Objective:** make the P2-06 in-process metrics registry scrapeable by an operator without weakening the API authentication boundary.
4. **Problem being addressed:** P2-06 produces valid Prometheus text but only in process; no HTTP route exists, so the measurements cannot actually be collected.
5. **Codebase evidence supporting the need:** `internal-docs/TASKS.md:105` — "No HTTP scrape endpoint was added (would weaken the API auth boundary); the registry is renderable in-process"; `CHANGELOG.md:7`; `src/deep_research/observability/metrics.py:1-6` (text exposition, no transport); `src/deep_research/api/main.py` routes are limited to health/ready/version and research submission/lookup.
6. **Proposed implementation scope:** opt-in `ADR_METRICS_SCRAPE_ENABLED` (default false), loopback-only bind, token/bearer protection following existing secret conventions, render through the existing `MetricsRegistry`; no new label keys or values; no new mandatory dependency; no change to `POST /research` auth.
7. **Dependencies:** P2-06 (COMPLETE), P2-01 (COMPLETE).
8. **Risks:** accidental unauthenticated exposure; label/value leakage; port conflicts; contradicting Decision 024.
9. **Acceptance criteria:** disabled by default; 401/403 without a valid token; body parses as Prometheus exposition; no prompt, document, URL, exception text, user input or credential appears in metrics or labels; existing API auth unchanged; full quality gates green.
10. **Required tests:** scrape route on/off/auth tests; exposition security scan for sensitive fields; allowlist regression; full pytest, Ruff, MyPy `src` + `--platform win32`, lock check.
11. **Expected outcome:** operators can collect the P2-06 metrics safely; Decision 024's secure opt-in design remains intact.

#### P3-02 — Benchmark Coverage for HTTP Pooling and Bounded Model Execution
1. **Task ID:** P3-02
2. **Task name:** Benchmark Coverage for HTTP Pooling and Bounded Model Execution
3. **Objective:** extend the P2-01 harness so every P2 performance task has before/after evidence, not just vector retrieval.
4. **Problem being addressed:** P2-02 and P2-05 were accepted on correctness/lifecycle tests only; the baseline harness has no HTTP or model-concurrency scenario, so no latency evidence exists for those two paths.
5. **Codebase evidence supporting the need:** `src/deep_research/performance/benchmark.py:166-192` defines only three scenarios (`vector_retrieval`, `rag_retrieval`, `orchestrator_offline`), confirmed by `tests/unit/test_performance_benchmark.py:37-39`; `internal-docs/TASKS.md:89` — "No direct HTTP scenario exists in the P2-01 harness, so no latency claim is made"; `internal-docs/TASKS.md:103` records a separate one-off `p2_05_model_parallel.json` outside the main harness.
6. **Proposed implementation scope:** add a deterministic fake-transport HTTP scenario (pooled vs. per-call client) and a fake-gateway bounded-vs-unbounded concurrency scenario to the shared harness; record median/p95 and input metadata; keep all results explicitly labelled synthetic/offline; no live network.
7. **Dependencies:** P2-01 (COMPLETE), P2-02 (COMPLETE), P2-05 (COMPLETE).
8. **Risks:** flaky synthetic timings; misrepresenting fake-gateway numbers as production performance; reintroducing brittle timing gates.
9. **Acceptance criteria:** runs offline at $0; repeated runs are structurally reproducible; no machine-specific pass/fail thresholds (Decision 023); before/after observations written to gitignored evidence files; no performance claim without evidence.
10. **Required tests:** harness scenario tests; determinism/structure tests; no-network assertion; full quality gates.
11. **Expected outcome:** a single authoritative harness covers all measured P2 paths and supports any later regression comparison.

#### P3-03 — Provider-Aware Bounded Context Accounting
1. **Task ID:** P3-03
2. **Task name:** Provider-Aware Bounded Context Accounting
3. **Objective:** make context budgeting reflect actual provider token usage where available while preserving deterministic, dependency-free fallback.
4. **Problem being addressed:** context limits are enforced through a fixed ~4-characters-per-token estimate; provider-reported `total_tokens` is not used to size context, so budgets can overflow or underfill for code-heavy or non-English content.
5. **Codebase evidence supporting the need:** `src/deep_research/context/context_builder.py:22-25` (`estimate_tokens`, "~4 characters per token") and `:83-88` (`character_budget` = `max_tokens * CHARS_PER_TOKEN`); `docs/ARCHITECTURE.md:97` and `:133` ("context character limit is deterministic text sizing, not tokenizer-specific Phase 6 token accounting"; "Token enforcement is exact only when a provider reports `total_tokens`"); `internal-docs/PHASE7_ACCEPTANCE_AUDIT.md:63` ("context uses character bounds rather than provider tokenization").
6. **Proposed implementation scope:** optional pluggable token-counter interface; use validated provider `total_tokens` where available; deterministic heuristic fallback; character bounds remain authoritative; selection trace and provenance identifiers unchanged; no new mandatory dependency.
7. **Dependencies:** P2-01 (COMPLETE, for any performance evidence); Phase 5 context contracts and Phase 6 usage accounting (COMPLETE); P2-06 (COMPLETE, optional metrics).
8. **Risks:** changing selected context and therefore report output; dependency creep; provider usage data missing or untrusted.
9. **Acceptance criteria:** default configuration produces byte-identical context selection to today; exact counts only when a provider supplies validated usage; no new mandatory dependency; provenance/trace tests unchanged; full quality gates green.
10. **Required tests:** selection parity tests; missing/malformed usage fallback tests; budget boundary tests; existing 300-character bounded-context integration test; full quality gates.
11. **Expected outcome:** bounded context remains deterministic while token accounting becomes measurable and provider-aware.

#### P3-04 — Automatic Continuation of Partially Recovered Iterations
1. **Task ID:** P3-04
2. **Task name:** Automatic Continuation of Partially Recovered Iterations
3. **Objective:** allow an opted-in run to resume a partially completed recovered iteration instead of discarding it.
4. **Problem being addressed:** PostgreSQL recovery reconstructs saved state but never continues a mid-iteration run, so interrupted work is re-planned from scratch.
5. **Codebase evidence supporting the need:** `docs/ARCHITECTURE.md:98` and `:135` ("Recovery reconstructs saved state but does not automatically resume a partially completed iteration"); `internal-docs/PHASE7_ACCEPTANCE_AUDIT.md:65`; `internal-docs/RESUME.md:11` ("automatic continuation of partially completed recovered iterations are not claimed"); `src/deep_research/persistence/contracts.py:166` (atomic aggregate create/update contract already exists).
6. **Proposed implementation scope:** opt-in resume from the last consistent checkpoint; deterministic per-step completion markers; no re-execution of completed steps; remaining runtime budget enforced; fail-closed on inconsistent or unknown schema versions; default path unchanged.
7. **Dependencies:** P1 PostgreSQL persistence (COMPLETE, ADRs 020–022); Phase 4 state graph and Phase 6 harness (COMPLETE); P2-05 (COMPLETE, bounded concurrency); P2-01 (COMPLETE).
8. **Risks:** duplicate model/tool budget charges; resuming from inconsistent state; bypassing iteration bounds.
9. **Acceptance criteria:** resumed run reaches the same terminal state as an uninterrupted fixture run; zero duplicate charges; budget and emergency-stop limits still enforced; corrupt snapshots fail closed with a credential-free error; real-PostgreSQL integration tests pass.
10. **Required tests:** real-PostgreSQL recovery/resume integration tests; duplicate-charge assertions; budget-exhaustion and corrupt-snapshot tests; Phase 0–7 regression suite.
11. **Expected outcome:** interruption recovery becomes resumable and accountable without changing default behaviour.

#### P3-05 — Multi-Worker Read-Cache Coherence
1. **Task ID:** P3-05
2. **Task name:** Multi-Worker Read-Cache Coherence
3. **Objective:** prevent stale results when the product API runs in more than one process.
4. **Problem being addressed:** `GET /research/{session_id}` is served from a bounded per-process cache; with multiple uvicorn workers or queue workers, a process can serve a superseded session.
5. **Codebase evidence supporting the need:** `src/deep_research/api/research_service.py:161-166, 218, 226-227` (bounded in-process read cache, PostgreSQL authoritative); `docs/ARCHITECTURE.md:127` and `:131` ("bounded process-local cache ... PostgreSQL remains authoritative and is not a distributed job queue"); `docs/SCALE.md:16, 90-105` (Redis is used only for the RQ job queue, not caching).
6. **Proposed implementation scope:** define a coherence contract that validates cache entries against PostgreSQL version/updated-at before serving, with a short TTL; instrument stale/invalidation events through P2-06 metrics; alternatively document and enforce a single-worker constraint if the owner prefers no new read path. No new mandatory dependency.
7. **Dependencies:** P1 PostgreSQL (COMPLETE); P2-02 (COMPLETE, shared client); P2-06 (COMPLETE, metrics).
8. **Risks:** extra database read per lookup; API latency change; semantics change if validation is too strict.
9. **Acceptance criteria:** no stale result served after an update in a simulated two-worker test; PostgreSQL remains authoritative; public API contract unchanged; no new mandatory dependency; full quality gates green.
10. **Required tests:** two-process cache simulation; real-PostgreSQL integration test; invalidation/TTL tests; API regression tests.
11. **Expected outcome:** documented, testable read-coherence behaviour for multi-process deployments.

#### P3-06 — SSRF Intermediate Redirect-Hop Hardening
1. **Task ID:** P3-06
2. **Task name:** SSRF Intermediate Redirect-Hop Hardening
3. **Objective:** validate every redirect hop before issuing the next request in the media/link fetch path.
4. **Problem being addressed:** an intermediate redirect hop is requested before it can be inspected, leaving a documented SSRF gap even though the final URL and known hops are checked.
5. **Codebase evidence supporting the need:** `docs/SCALE.md:291-292` — "Known gap: an intermediate redirect hop is requested before it can be inspected; its response body is never used." The existing public-address guard is documented at `docs/SCALE.md:288-290` and `README.md:194`.
6. **Proposed implementation scope:** inspect and validate each hop before following it; preserve the final-URL and known-hop checks; keep the existing media feature behaviour and error messages; no new dependency.
7. **Dependencies:** existing SSRF guard (Phase 6 + media, COMPLETE); P2-02 (COMPLETE) if the shared HTTP client is touched. No other P3 dependency.
8. **Risks:** breaking legitimate redirect chains; added latency; regressing YouTube/media flows.
9. **Acceptance criteria:** adversarial chain public → private → public never issues a request to a private/loopback address; all existing media and SSRF tests remain green; no new mandatory dependency.
10. **Required tests:** multi-hop redirect tests (including redirect to loopback/link-local); existing media tool and web fetch tests; full quality gates.
11. **Expected outcome:** the documented SSRF gap is closed without changing user-facing media behaviour.

### P3 dependency and sequencing decision (proposed)

All six P3 tasks depend only on already-complete P1/P2 work; **there are no inter-P3 dependencies**. They are therefore logically independent and *could* be parallelised, but the inherited project rule forbids parallel task implementation. **Recommended order: P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06.** No P3 task should be authorised before P2-05/P2-06 are committed and delivered (see Blockers in `internal-docs/PROJECT_STATUS.md`).

**Local verification (2026-11-21):** all six tasks implemented in dependency order and verified — focused P3 tests 51 passed; full suite **1378 passed, 56 skipped** on a disposable PostgreSQL container; Ruff, MyPy `src` + `--platform win32` (154 files), offline lock check and `git diff --check` all pass. P3 remains uncommitted and unpushed; P4 remains PROPOSED and unstarted.

---

## Phase 10 (P4): Advanced Capabilities and Scale-Out — PROPOSED — NOT APPROVED

**Status: ALL FIVE P4 TASKS IMPLEMENTED LOCALLY AND VERIFIED (2026-11-21) — NOT COMMITTED / NOT PUSHED.** P4-01 audited (12 focused tests, full suite 1390 passed / 56 skipped). P4-02 opt-in labelled cost estimates; P4-03 advisory live citation verification; P4-04 two-worker/HA validation and documentation; P4-05 opt-in non-blocking CI dependency audit. Combined verification: 30 focused tests passed (2 optional-worker tests skipped), full suite **1408 passed / 58 skipped** on disposable PostgreSQL; Ruff, MyPy src + win32 (157 files), lock and whitespace checks green. Owner authorization covered completing P4; no P4-02 … P4-05 delivery has been made to GitHub.

**Origin and approval status.** No approved P4 definition exists. Same evidence as P3 (`docs/DECISIONS.md:31-32`; no ADR/commit/task/status definition). This section is a separate **PROPOSED — NOT APPROVED** roadmap contract, not an amendment to any approved scope. P4 is the proposed successor to P3 (Phase 10 under the P-designation).

**Phase objective.** Add advanced, opt-in capabilities and validate scale-out only after the P3 reliability foundation exists; keep mandatory validation offline and $0, and reuse existing optional backends rather than introducing new mandatory infrastructure.

**Boundaries.** As P3, plus: no new mandatory backend, no multi-tenant credential model in the mandatory path, no paid API call in mandatory tests, and no performance threshold that violates Decision 023. P4-02, P4-03 and P4-05 are opt-in by default.

**Non-duplication check.** P4-01 consumes the P3-02 harness rather than rebuilding benchmarks; P4-02 adds a monetary dimension to existing Phase 6 usage accounting rather than replacing it; P4-03 extends the existing heuristic judge (`docs/EVIDENCE_VERIFICATION.md:7`) rather than replacing citation contracts; P4-04 uses existing RQ/Redis/PostgreSQL/MinIO backends (`docs/SCALE.md:14-24`) rather than reimplementing P1 persistence; P4-05 adds CI/docs only. No P4 task duplicates P1, P2 or P3 work.

### Proposed tasks (all PROPOSED — NOT STARTED — NOT APPROVED)

#### P4-01 — Performance Regression Evidence Gate (IMPLEMENTED LOCALLY — NOT COMMITTED)
1. **Task ID:** P4-01
2. **Task name:** Performance Regression Evidence Gate
3. **Objective:** detect sustained performance regressions from recorded benchmark observations without introducing brittle timing gates.
4. **Problem being addressed:** P2 records median/p95 observations but has no automated comparison step, so a regression can ship unnoticed.
5. **Codebase evidence supporting the need:** `docs/DECISIONS.md:131-134` (Decision 023 forbids machine-specific wall-clock pass/fail thresholds); `docs/TESTING_STRATEGY.md:69-73` (observations recorded, not asserted as gates); `src/deep_research/performance/benchmark.py:166-192` (structured JSON suitable for comparison).
6. **Proposed implementation scope:** consume P3-02 harness output; compare medians/p95 to stored baselines with documented tolerance bands; emit a warn-only human-readable report artifact; non-blocking in CI; no new dependency.
7. **Dependencies:** P3-02 (PROPOSED); P2-01 (COMPLETE).
8. **Risks:** noisy false positives; accidental promotion to a hard gate; misleading cross-machine comparisons.
9. **Acceptance criteria:** no machine-specific pass/fail threshold; CI remains green on timing noise; report explains deltas and environment; Decision 023 explicitly preserved.
10. **Required tests:** synthetic-regression detection tests; noise/no-false-fail tests; report-format tests; full quality gates.
11. **Expected outcome:** regressions become visible as evidence without destabilising CI.

#### P4-02 — Monetary Cost and Usage Accounting (opt-in) — IMPLEMENTED LOCALLY
1. **Task ID:** P4-02
2. **Task name:** Monetary Cost and Usage Accounting (opt-in)
3. **Objective:** add an optional, labelled monetary estimate alongside existing call/token usage accounting.
4. **Problem being addressed:** runtime reports count calls and measurable tokens but cannot express currency cost because no pricing source is defined.
5. **Codebase evidence supporting the need:** `docs/ARCHITECTURE.md:134` ("Provider price catalogs and monetary cost estimation are not implemented because no authoritative pricing source is defined"); `docs/policies/COST_POLICY.md:44` ("Monetary estimation remains unavailable because the repository defines no authoritative provider pricing catalog"); `docs/ARCHITECTURE.md:123` (existing measurable `total_tokens` validation).
6. **Proposed implementation scope:** versioned, offline, opt-in price catalog keyed by model id; compute labelled estimates from measured token usage; never used for budget enforcement; no network and no new mandatory dependency.
7. **Dependencies:** Phase 6 usage accounting (COMPLETE); P3-03 (PROPOSED, accurate token accounting); P2-06 / P3-01 (COMPLETE / PROPOSED, optional metrics).
8. **Risks:** stale prices; misleading estimates presented as facts; catalog maintenance burden.
9. **Acceptance criteria:** off by default; every estimate labelled as an estimate with catalog version and date; missing price yields explicit `unknown`, never a guess; budget behaviour unchanged; full quality gates green.
10. **Required tests:** catalog parsing/validation; cost math; missing-price and malformed-catalog fallbacks; full quality gates.
11. **Expected outcome:** optional, honest cost visibility without changing the free-model-only cost boundary.

#### P4-03 — Live Citation and Source Verification (opt-in) — IMPLEMENTED LOCALLY
1. **Task ID:** P4-03
2. **Task name:** Live Citation and Source Verification (opt-in)
3. **Objective:** optionally re-check cited sources against live content while keeping the deterministic heuristic judge authoritative by default.
4. **Problem being addressed:** citations are structurally valid and heuristically scored, but no live verification exists.
5. **Codebase evidence supporting the need:** `docs/policies/CITATION_POLICY.md:60` ("Live citation/source verification remains deferred with live provider integrations"); `docs/EVIDENCE_VERIFICATION.md:7` (heuristic judge with fallback on rate limit/timeout); `internal-docs/PROJECT_STATUS.md:52` lists live-mode integration/eval runs as an earlier deferred objective (now partially implemented in live mode, but verification is still open).
6. **Proposed implementation scope:** opt-in verifier that re-fetches cited URLs through the existing SSRF guard, checks quote/claim support, and records advisory results; deterministic fallback; no new mandatory dependency; network only when explicitly enabled.
7. **Dependencies:** P3-06 (PROPOSED, SSRF redirect hardening); P2-02 (COMPLETE, pooled client); P2-05 (COMPLETE, bounded concurrency); P3-01 (PROPOSED, metrics).
8. **Risks:** opt-in network/cost use; rate limiting; false negatives treated as facts.
9. **Acceptance criteria:** off by default; zero network in the mandatory suite; results advisory and never silently rewrite evidence; all fetches pass the SSRF guard; full quality gates green.
10. **Required tests:** offline fake-fetch tests; opt-in live tests skipped by default; SSRF regression tests; citation contract regressions.
11. **Expected outcome:** a safe, opt-in verification signal for cited claims.

#### P4-04 — Horizontal Scale-Out and PostgreSQL HA Validation — IMPLEMENTED LOCALLY
1. **Task ID:** P4-04
2. **Task name:** Horizontal Scale-Out and PostgreSQL HA Validation
3. **Objective:** validate a multi-worker deployment topology and document database high-availability considerations using existing optional backends.
4. **Problem being addressed:** research runs execute in the control-API process by default; RQ workers are started manually, approval-mode runs stay in-process, and the PostgreSQL architecture is single-writer with no documented replica or failover path.
5. **Codebase evidence supporting the need:** `docs/SCALE.md:4-7` (default in-process runs), `:16, 90-105` (opt-in RQ queue, manual workers, approval-mode in-process); `docs/ARCHITECTURE.md:95` (concurrent writes serialized by row locks and a bounded pool) and `:131` ("not a distributed job queue"); `docs/DECISIONS.md:114-127` (ADRs 020–022 mandate PostgreSQL but say nothing about replicas/failover).
6. **Proposed implementation scope:** two-worker integration test with real PostgreSQL using existing RQ/Redis configuration; document supported topology, single-writer constraints, read-replica considerations and failover responsibilities; no new mandatory dependency; no new database product.
7. **Dependencies:** P3-05 (PROPOSED, cache coherence); P3-04 (PROPOSED, resumability); P3-01 (PROPOSED, metrics); P1 PostgreSQL (COMPLETE).
8. **Risks:** infrastructure complexity; duplicated work across workers; approval-mode runs cannot be distributed (documented constraint).
9. **Acceptance criteria:** two-worker test with real PostgreSQL shows no duplicate runs and correct state; documented topology matches tested behaviour; no API contract change; no new mandatory dependency.
10. **Required tests:** multi-worker integration test; real-PostgreSQL persistence/concurrency tests; queue tests; full quality gates.
11. **Expected outcome:** a tested, honestly documented scale-out path instead of aspirational claims.

#### P4-05 — Dependency Vulnerability Scanning and Production Operations Hardening — IMPLEMENTED LOCALLY
1. **Task ID:** P4-05
2. **Task name:** Dependency Vulnerability Scanning and Production Operations Hardening
3. **Objective:** add non-blocking dependency vulnerability scanning and document production secret/admission controls.
4. **Problem being addressed:** no automated dependency-vulnerability gate exists, and public-service operations were flagged as unproven historically.
5. **Codebase evidence supporting the need:** `docs/SECURITY_GUIDELINES.md:44-46, 72` (pip-audit/safety recommended; scanning remains an operator activity because no offline vulnerability database exists); `internal-docs/PHASE7_ACCEPTANCE_AUDIT.md:54` (pip-audit not installed); `.github/workflows/quality.yml:52-61` (lock check, tests, Ruff, MyPy only); `internal-docs/REPORT.md:52` (historical "unproven public-service auth/concurrency/operations").
6. **Proposed implementation scope:** explicitly opt-in, non-blocking CI job for dependency audit (network allowed only in that job, never in mandatory gates); document production secret management and public-service admission controls; no new mandatory local dependency.
7. **Dependencies:** none from P3 (logically independent); sequenced last to respect the one-task-at-a-time rule.
8. **Risks:** CI network-policy conflicts; alert fatigue from false positives; implying a security guarantee the scan cannot provide.
9. **Acceptance criteria:** mandatory gates remain offline and $0; audit job is non-blocking and clearly labelled; documentation states limitations; full quality gates green.
10. **Required tests:** workflow syntax check; documentation review; full quality gates.
11. **Expected outcome:** dependency risk is surfaced without weakening the offline, $0 mandatory validation boundary.

### P4 dependency and sequencing decision (proposed)

P4-01 depends on P3-02; P4-02 on P3-01 + P3-03; P4-03 on P3-01 + P3-06; P4-04 on P3-01 + P3-04 + P3-05; P4-05 is independent. **Recommended order: P4-01 → P4-02 → P4-03 → P4-04 → P4-05**, strictly sequential, only after all P3 tasks are complete and approved.

---

## Cross-Phase Dependency Analysis (P2 → P3 → P4) — PROPOSED for P3/P4

| Task | Depends on completed P2/P1 | Depends on P3 | Logical independence | Status |
| --- | --- | --- | --- | --- |
| P2-01 … P2-06 | — | — | sequential contract | COMPLETE |
| P3-01 | P2-06, P2-01 | — | independent of other P3 tasks | PROPOSED / NOT STARTED |
| P3-02 | P2-01, P2-02, P2-05 | — | independent of other P3 tasks | PROPOSED / NOT STARTED |
| P3-03 | P2-01; Phase 5/6 contracts | — | independent of other P3 tasks | PROPOSED / NOT STARTED |
| P3-04 | P1, P2-01, P2-05; Phase 4/6 | — | independent of other P3 tasks | PROPOSED / NOT STARTED |
| P3-05 | P1, P2-02, P2-06 | — | independent of other P3 tasks | PROPOSED / NOT STARTED |
| P3-06 | P2-02; existing SSRF guard | — | independent of other P3 tasks | PROPOSED / NOT STARTED |
| P4-01 | P2-01 | P3-02 | blocked until P3-02 | PROPOSED / NOT STARTED |
| P4-02 | P2-06; Phase 6 | P3-01, P3-03 | blocked until P3-01 + P3-03 | PROPOSED / NOT STARTED |
| P4-03 | P2-02, P2-05 | P3-01, P3-06 | blocked until P3-01 + P3-06 | PROPOSED / NOT STARTED |
| P4-04 | P1 | P3-01, P3-04, P3-05 | blocked until P3-01 + P3-04 + P3-05 | PROPOSED / NOT STARTED |
| P4-05 | none | none | logically independent; sequenced last | PROPOSED / NOT STARTED |

**Recommended execution order:** (P2 already complete) → P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06 → P4-01 → P4-02 → P4-03 → P4-04 → P4-05. Parallel implementation remains unauthorised even where tasks are logically independent.

**Critical path:** the longest dependency chain is `P2-05 → P3-04`, `P2-06 → P3-01`, `P2-02 → P3-05`, converging on **P4-04**; the secondary chain is `P2-01 → P3-02 → P4-01`. Because no P3 task depends on another P3 task, the critical path is governed by the slowest prerequisite task in each chain, not by a long intra-P3 sequence.

**Blockers:** (1) no owner approval for P3/P4 — every P3/P4 task remains PROPOSED; (2) P2-05 and P2-06 implementation exists only as uncommitted/untracked working-tree changes and must be delivered through the repository PR workflow before P3 evidence can be treated as a stable baseline; (3) no local CI artifacts are available — CI runs on GitHub for pushes/PRs to `main` only.

**Milestones (proposed):** M1 = P2 closeout committed and PR-delivered; M2 = P3-01 + P3-02 (observability and evidence complete); M3 = P3-03 + P3-04 (bounded and resumable); M4 = P3-05 + P3-06 (multi-worker coherent and SSRF-hardened); M5 = P4-01 + P4-02 + P4-03 (advanced capabilities); M6 = P4-04 + P4-05 (scale-out and operations validated).

**Risks:** auth-boundary regression (P3-01); dependency creep (P3-03); duplicate charges (P3-04); cache semantics change (P3-05); media regression (P3-06); noisy performance comparisons (P4-01); stale pricing data (P4-02); opt-in network cost and unverified claims (P4-03); infrastructure complexity (P4-04); false security assurance (P4-05).

## Schedule
- August 11: Phase 0 + Phase 1 target
- August 12: Phase 2 target
- August 13: Phase 3 + Phase 4 target
- August 14: Phase 5 target
- August 15: Phase 6 code-complete target
- August 16: Phase 7 testing/stabilization/demo preparation
- August 17: Final testing, stabilization, demo preparation and resume/GitHub release.

*Note: Schedule may be adjusted based on progress; core architectural quality will not be compromised for speed.*
