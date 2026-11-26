# Roadmap

> **FINAL STATE (2026-11-22, v1.2.0):** All 28 P5-P8 task IDs are IMPLEMENTED AND TESTED; PR #19 merged `feature/p4-remaining` into `main`; the repository is PUBLIC. Older status wording below (PROPOSED / NOT STARTED / not merged / earlier test counts) is retained as dated history and is superseded by the final closeout section at the end of this file and by `CHANGELOG.md` [1.2.0]. Authoritative verification: 1732 collected, 1674 passed, 58 skipped.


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

**Boundaries:** deterministic offline validation only; no live model or paid API calls, production databases, new mandatory dependencies, file-database reintroduction, or changes to Decisions 017–022. All mandatory validation remains cost $0.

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

**Boundaries.** Mandatory validation stays deterministic, offline and $0; no live model or paid API call in mandatory tests; no new mandatory dependency; no file-database reintroduction; no change to Decisions 017–024; no scope change to P1 or P2. The approved sequential-only rule (`P2-01 → {P2-02, P2-03} → P2-04 → P2-05 → P2-06`) is inherited: parallel task implementation is not authorised.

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

---

## Post-P4 Planning Proposals — P5–P8 — PROPOSED — NOT APPROVED FOR IMPLEMENTATION

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** Every task in P5, P6, P7 and P8 below is a planning candidate only. None is approved, started or completed. These tasks are not mandatory final architecture. No implementation, dependency change, infrastructure creation or deployment was performed when this roadmap addition was recorded (2026-11-21).

**Phase-numbering note (read before using these labels).** The frozen roadmap already contains "Phase 5 — Research Intelligence" (context/memory), "Phase 6 — Reliability and Product Integration", "Phase 7 — Final Integration" and "Phase 8 (P2) — Performance and Scalability". Under the project's P-designation (P2 = Phase 8, P3 = Phase 9, P4 = Phase 10), the four new proposal sets are the successors to P4 and are mapped as **P5 = Phase 11, P6 = Phase 12, P7 = Phase 13, P8 = Phase 14**. The P5–P8 labels follow the owner's proposal wording; the Phase 11–14 numbers are the project-convention equivalents. They are distinct from, and do not amend, the frozen Phase 5/6/7/8 history.

**P4 status at time of writing (not falsely declared complete).** P4 (Phase 10) remains governed as **PROPOSED — NOT APPROVED**. Its five tasks were implemented locally and verified, but are NOT committed, NOT pushed and NOT merged. No P5–P8 task may begin until P4 governance/delivery is resolved and separate written owner approval exists. P5–P8 are therefore BLOCKED on that approval in addition to being PROPOSED.

**Boundaries inherited from all prior phases.** Mandatory validation stays deterministic, offline and $0; no new mandatory dependency; no live paid API call in mandatory tests; no change to Decisions 017–024; no modification to Phase 0–7 behaviour or P1 PostgreSQL guarantees. All agent loops must be bounded and observable; no agent may bypass existing security, authentication, SSRF protection, execution controls or tool permissions. Autonomy is never unlimited.

**Status legend:** COMPLETE / IN PROGRESS / NOT STARTED / BLOCKED / PROPOSED / APPROVED, as defined in `internal-docs/TASKS.md`. All P5–P8 tasks are PROPOSED / NOT STARTED.

### Phase 11 (P5) — Research Intelligence & Quality — PROPOSED — NOT APPROVED FOR IMPLEMENTATION

**Objective.** Improve research quality by validating claims, sources, evidence, citations, uncertainty and report completeness. The system must distinguish supported, weakly supported, contradicted, unverified and insufficiently evidenced claims.

#### P5-01 — Source Credibility Assessment
- **Scope:** Evaluate sources with transparent, inspectable criteria (source type, publication metadata, author information, primary-source status and other verifiable signals). Never invent a credibility score and never treat a domain name alone as proof of trustworthiness.
- **Acceptance criteria:** every credibility signal is traceable to a retrieved source field; no numeric score is emitted without a documented, inspectable rubric; a domain-only signal is never sufficient by itself; tests cover missing metadata and domain-only inputs.
- **Dependencies / tests:** existing source contracts (`evidence/source.py`) and P4-03 advisory live verification if enabled; credibility unit tests + full quality gates.

#### P5-02 — Citation Verification
- **Scope:** Check that each cited source exists in retrieved evidence and is relevant to the claim it supports.
- **Acceptance criteria:** every verified report claim references an evidence record; a citation with no matching evidence record is reported as unverified, never silently accepted; relevance is checked against claim text; a deterministic offline path exists.
- **Dependencies / tests:** `evidence/citation.py`, `evidence/claim.py`, P4-03 (optional live re-check); citation/claim tests + full gates.

#### P5-03 — Contradiction Detection
- **Scope:** Identify conflicting evidence and preserve both sides instead of forcing false agreement.
- **Acceptance criteria:** a detected conflict records both conflicting evidence records with identifiers; no side is silently dropped to force consensus; contradiction status is visible in the report; deterministic fixture tests cover a two-sided conflict.
- **Dependencies / tests:** `verification/contradictions.py`, `evidence/evidence.py`; contradiction tests + full gates.

#### P5-04 — Claim-to-Evidence Mapping
- **Scope:** Map key report claims to supporting or opposing evidence.
- **Acceptance criteria:** every key claim has an explicit supporting, opposing or "insufficient evidence" mapping; mappings reference stable evidence/source identifiers; unmapped key claims are reported explicitly; output is machine-readable and testable.
- **Dependencies / tests:** `evidence/claim.py`, `evidence/evidence.py`, `evidence/source.py`; mapping tests + full gates.

#### P5-05 — Research Quality Evaluation
- **Scope:** Evaluate report completeness, evidence strength, source diversity, unsupported claims and reasoning quality.
- **Acceptance criteria:** evaluation emits separate, individually assertable dimensions; unsupported claims are counted and listed; the rubric is documented and deterministic for offline fixtures; no vague "quality score" without defined inputs.
- **Dependencies / tests:** `evaluation/offline_eval.py`, `evidence/scoring.py`; evaluation tests + full gates.

#### P5-06 — Evidence Coverage Report
- **Scope:** Identify research questions left unanswered, missing evidence and coverage limitations.
- **Acceptance criteria:** each original research question is marked answered / partially answered / unanswered; missing evidence is explicitly identified; the report is generated offline from existing state; no gap is silently omitted.
- **Dependencies / tests:** research state/plan contracts (`domain/research/`), `evidence/` contracts; coverage tests + full gates.

### Phase 12 (P6) — Real-World Intelligence & Integration — PROPOSED — NOT APPROVED FOR IMPLEMENTATION

**Objective.** Improve access to real-world information and the reliability of external research providers.

#### P6-01 — Live Search Reliability
- **Scope:** Improve reliability, error handling and validation of existing live-search capabilities.
- **Acceptance criteria:** provider errors are normalized and surfaced, never returned as fabricated evidence; retries are bounded; malformed responses are validated before use; offline default remains unchanged; network tests are opt-in and skipped by default.
- **Dependencies / tests:** live research agents, `tools/web_tools.py`, existing SSRF guard; fake-provider error tests + full gates.

#### P6-02 — External Research Connectors
- **Scope:** Assess and selectively integrate relevant external APIs, research databases, news sources and data services. Do not add connectors merely to increase the integration count.
- **Acceptance criteria:** each connector has a documented, question-driven justification; reuses an existing tool/registry contract; is opt-in where it requires network or credentials; no mandatory dependency added; SSRF/auth boundaries respected.
- **Dependencies / tests:** `tools/registry.py`, `tools/definition.py`; integration tests for each added connector + full gates.

#### P6-03 — Data Freshness & Timestamp Validation
- **Scope:** Identify stale, outdated, undated or time-sensitive evidence.
- **Acceptance criteria:** evidence without a usable timestamp is flagged explicitly; age is computed against a documented reference time; stale/time-sensitive evidence is labelled, not silently trusted; deterministic offline fixtures cover undated and stale cases.
- **Dependencies / tests:** `evidence/evidence.py`, `evidence/source.py`; freshness tests + full gates.

#### P6-04 — Provider Fallback & Recovery
- **Scope:** Support controlled fallback when an external provider is unavailable.
- **Acceptance criteria:** fallback order is explicit and deterministic; a failed provider yields a recorded reason, not invented evidence; fallback respects existing model/provider routing contracts; bounded retries and budget semantics are unchanged.
- **Dependencies / tests:** `models/routed_gateway.py`, runtime harness; fake-provider fallback tests + full gates.

#### P6-05 — Source Deduplication
- **Scope:** Detect repeated articles, duplicate content and overlapping evidence.
- **Acceptance criteria:** duplicate evidence is detected deterministically where possible (stable URL/content fingerprint); duplicates are grouped with representative retained; overlap is reported, not silently merged across contradicting sources; identical inputs yield identical grouping.
- **Dependencies / tests:** `evidence/evidence.py`, `tools/source_common.py`; dedup fixture tests + full gates.

#### P6-06 — Provider Failure Isolation
- **Scope:** Prevent a failure in one external provider from unnecessarily terminating the entire research process.
- **Acceptance criteria:** a single provider failure is contained and recorded; remaining providers/sources continue; partial results are marked as partial; no failure produces fabricated evidence; the run's terminal state reflects the degradation honestly.
- **Dependencies / tests:** orchestrator, runtime harness, provider gateways; fault-injection tests + full gates.

### Phase 13 (P7) — Production Readiness & Deployment — PROPOSED — NOT APPROVED FOR IMPLEMENTATION

**Objective.** Make the system reproducible, deployable, secure, maintainable and operationally observable. Avoid introducing Kubernetes or other heavy infrastructure unless the existing architecture and actual requirements justify it.

#### P7-01 — Deployment Architecture & Reproducibility
- **Scope:** Document and validate a reproducible application deployment process.
- **Acceptance criteria:** a deployment can be reproduced using documented instructions; the documented topology matches existing Docker/compose files; steps are validated in a clean environment; no new mandatory infrastructure is required.
- **Dependencies / tests:** `Dockerfile`, `docker-compose.yml`, `deploy/`; documentation review + clean-environment validation + full gates.

#### P7-02 — Container & Runtime Hardening
- **Scope:** Evaluate existing container configuration and improve security only where necessary.
- **Acceptance criteria:** changes are limited to identified, evidenced gaps; non-root runtime and minimal surface are preserved/improved; no breaking change to local development; container build/tests pass.
- **Dependencies / tests:** `Dockerfile`, `docker-compose.yml`; container build/scan review + full gates.

#### P7-03 — Environment & Secret Management
- **Scope:** Ensure credentials, API keys and environment configuration are managed safely.
- **Acceptance criteria:** no secret is committed or logged; `.env.example` documents all required keys without real values; secret loading is fail-closed where required; existing secret conventions are reused; tracked-secret scan passes.
- **Dependencies / tests:** `core/config.py`, `scale/config.py`, `.env.example`, `SECURITY.md`; secret-scan and config tests + full gates.

#### P7-04 — Database Backup & Recovery
- **Scope:** Verify backup, restore and recovery procedures for PostgreSQL.
- **Acceptance criteria:** a documented backup/restore procedure is executed successfully against a disposable database; restored state matches the pre-backup state; recovery is fail-closed on schema mismatch; no production database is touched.
- **Dependencies / tests:** `persistence/` migrations and store; disposable-PostgreSQL integration test + full gates.

#### P7-05 — API Security & Access Controls
- **Scope:** Evaluate authentication, permissions, rate limits, request validation and protected endpoints.
- **Acceptance criteria:** protected endpoints reject unauthenticated requests (401/403); request validation is enforced; rate-limit/permission behaviour is documented and tested; security changes do not break the public API contract; auth tests pass.
- **Dependencies / tests:** `api/main.py`, control API, security modules; auth/validation tests + full gates.

#### P7-06 — Health Monitoring & Operational Readiness
- **Scope:** Verify health checks, readiness, logging, metrics, failure visibility and recovery procedures.
- **Acceptance criteria:** health/readiness endpoints report accurate state; metrics are credential/content-free; failures are visible in logs/metrics without leaking secrets; opt-in exposure preserves the API auth boundary; operational runbook matches tested behaviour.
- **Dependencies / tests:** `api/main.py`, `observability/`, P2-06/P3-01 metrics work; health/metrics/security tests + full gates.

### Phase 14 (P8) — Advanced Autonomous Research & Multi-Agent Intelligence — PROPOSED — NOT APPROVED FOR IMPLEMENTATION

**Objective.** Build a controlled research orchestration capability where specialized agents collaborate, critique evidence and adapt the research plan within defined limits. Autonomy must never be unlimited; all loops bounded and observable; no agent may bypass existing security, authentication, SSRF protection, execution controls or tool permissions.

#### P8-01 — Autonomous Research Planner
- **Scope:** Convert research questions into structured sub-tasks and research objectives.
- **Acceptance criteria:** output conforms to existing plan/task contracts; sub-tasks are bounded in count; planning is deterministic for offline fixtures; no unbounded decomposition; tests cover empty and oversized questions.
- **Dependencies / tests:** `domain/research/`, planning agent; planner tests + full gates.

#### P8-02 — Specialist Agent Coordination
- **Scope:** Delegate bounded tasks to specialist agents based on research requirements.
- **Acceptance criteria:** each delegation has an explicit scope and tool budget; agents reuse existing agent contracts; no agent gains privileges beyond the caller; delegation is traceable; coordinator tests + full gates.
- **Dependencies / tests:** `core/agents/`, orchestrator; coordination tests + full gates.

#### P8-03 — Parallel Research Orchestration
- **Scope:** Coordinate independent research tasks with bounded concurrency and shared evidence.
- **Acceptance criteria:** concurrency respects an explicit cap; shared evidence has no duplicate or lost writes; bounded execution preserves ordering/accountability semantics; reuses existing bounded parallel gateway; tests cover cap and result integrity.
- **Dependencies / tests:** `models/parallel.py`, orchestrator, P2-05 bounded gateway; concurrency tests + full gates.

#### P8-04 — Critic & Counter-Argument Engine
- **Scope:** Challenge conclusions, identify weaknesses and explore opposing evidence.
- **Acceptance criteria:** critiques cite specific evidence records; opposing evidence is preserved, not overwritten; output is advisory and does not silently rewrite the report; deterministic fixture tests cover a challenged conclusion.
- **Dependencies / tests:** `verification/contradictions.py`, evaluation agent; critic tests + full gates.

#### P8-05 — Adaptive Research Loop
- **Scope:** Allow additional research only when critical evidence gaps remain.
- **Acceptance criteria:** additional iterations are triggered only by explicitly identified gaps; iteration, tool, cost and wall-clock bounds are enforced; every extra loop is observable; no unbounded self-iteration; tests cover gap-triggered and no-gap cases.
- **Dependencies / tests:** orchestrator, runtime harness/budget; loop-bound tests + full gates.

#### P8-06 — Supervisor, Budget & Safety Control
- **Scope:** Control iteration count, cost, execution time, tool permissions, cancellation and research completion.
- **Acceptance criteria:** configured iteration/cost/time limits are never exceeded; tool permissions are enforced per agent; cancellation is honoured; completion is explicit; no agent bypasses auth, SSRF or execution controls; tests assert every limit and a cancellation path.
- **Dependencies / tests:** runtime harness/budget, control API, security modules; supervisor/safety tests + full gates.

### P5–P8 Dependency and Sequencing Note (proposed)

All P5–P8 tasks are BLOCKED on: (1) resolution of P4 governance/delivery, and (2) separate written owner approval. No inter-phase implementation order is authorised; the dependency relationships above are for planning only. Parallel task implementation remains unauthorised unless the owner explicitly changes that rule. When approval is granted, a recommended dependency-aware order will be recorded here from evidence, not assumed now.

## Schedule
- August 11: Phase 0 + Phase 1 target
- August 12: Phase 2 target
- August 13: Phase 3 + Phase 4 target
- August 14: Phase 5 target
- August 15: Phase 6 code-complete target
- August 16: Phase 7 testing/stabilization/demo preparation
- August 17: Final testing, stabilization, demo preparation and resume/GitHub release.

*Note: Schedule may be adjusted based on progress; core architectural quality will not be compromised for speed.*

---

## P5–P8 Capability Audit & Detailed Task Register (2026-11-21)

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION.** This section is a capability-level refinement of the earlier "Post-P4 Planning Proposals — P5–P8" block in this file. It does **not** duplicate or replace that register: task IDs `P5-01`…`P8-06` remain the canonical identifiers. This section (a) audits every requested capability against source code, (b) records which capabilities are **already implemented** and are therefore *not* new tasks, and (c) defines only the genuinely new tasks using the current task standard. All work remains BLOCKED on P4 governance/delivery and separate written owner approval. No application code was changed by this audit.

**Classification legend (capabilities):** COMPLETE = implemented, wired into the application workflow and covered by tests · PARTIAL = some functionality exists but required behaviour is missing · MISSING = not implemented · BLOCKED = cannot proceed until a named dependency/decision is resolved · NOT APPLICABLE = not applicable to this architecture.
**Status legend (tasks):** NOT_STARTED · AUDIT_COMPLETE · READY_FOR_IMPLEMENTATION · BLOCKED · COMPLETED.

### P5 — Research Intelligence & Quality — capability audit (9 capabilities)

| # | Capability | Classification | Linked task / source evidence |
| --- | --- | --- | --- |
| P5-C1 | Advanced research planning | COMPLETE | Existing `P8-01`; `core/agents/planning_agent.py::DeterministicPlanningAgent` (L42–180), `LlmPlanningAgent` (`llm_agents.py:79`), `test_plan_task_cap.py` (5 tests). Bounded, contract-conforming, deterministic. |
| P5-C2 | Multi-source information retrieval | COMPLETE | `tools/registry.py:134-173` (7 keyless source tools), `core/agents/live_research_agent.py`, `test_source_tools_integration.py`. |
| P5-C3 | Evidence collection and traceability | COMPLETE | `evidence/{evidence,claim,citation,source}.py`, `persistence/contracts.py:131`, `test_research_intelligence.py` (14 tests). Stable UUID/uuid5 IDs, immutable history. |
| P5-C4 | Source credibility evaluation | PARTIAL | `P5-01`; `evidence/scoring.py:68-104 credibility()` — domain-tier heuristic with invented scores; no content/cross-reference signals. |
| P5-C5 | Fact verification and cross-validation | COMPLETE | `P5-02`/`P5-03`; `verification/fact_check.py:70-172`, `verification/contradictions.py:51-101`; `test_fact_verification.py` (8), `test_contradictions.py` (4). |
| P5-C6 | Citation accuracy | PARTIAL | `P5-02`; `report_agent.py:112-136`, `verification/live.py:30-73`. Existence/relevance checked via excerpt numbers; no validated citation↔evidence-ID join; live re-check opt-in. |
| P5-C7 | Research quality scoring | PARTIAL | `P5-05`; `llm_agents.py:210-306`, `evaluation/offline_eval.py:40-184`, `learning/reflection.py:69-79`. Three separate systems, no unified report artifact. |
| P5-C8 | Hallucination detection and mitigation | PARTIAL | No dedicated task. Grounding safeguards exist (`LiveResearchAgent` never-fabricate fallback, `ClaimVerifier` verdicts, free-model guard) but no named detector/metric. → **new task P5-07**. |
| P5-C9 | Structured research reports | COMPLETE | `core/agents/report_agent.py`, `export/`, advisory verification/contradiction sections, `test_report_charts.py`. |

**P5 totals:** 9 capabilities — COMPLETE 5, PARTIAL 4, MISSING 0, BLOCKED 0, N/A 0.

#### New P5 task

**P5-07 — Hallucination Detection & Mitigation**
1. **Task ID:** P5-07
2. **Task name:** Hallucination Detection & Mitigation
3. **Description:** Add an explicit, deterministic grounding check that flags report claims whose supporting evidence is absent, weakly overlapping, or contradicted, and records the mitigation applied (hedge, flag, or drop). Reuse existing verification verdicts; do not build a separate judge.
4. **Expected outcome:** every report claim carries a machine-readable grounding status; unsupported claims are explicitly flagged in the report; no claim is silently invented; default path stays offline and $0.
5. **Relevant files/modules:** `src/deep_research/verification/fact_check.py`, `src/deep_research/verification/text.py`, `src/deep_research/core/agents/report_agent.py`, `tests/unit/test_hallucination_guard.py`.
6. **Dependencies:** P5-02 (citation verification) and existing `ClaimVerifier`; no new dependency.
7. **Acceptance criteria:** 100% of report claims carry one of {supported, weakly_supported, contradicted, unverified, insufficient_evidence}; unsupported fixtures are flagged in deterministic tests; no network or paid call in the mandatory path; no existing report field is removed.
8. **Required tests:** grounded / unsupported / contradicted fixture tests; report-section test; no-fabrication regression; full pytest + Ruff + MyPy gates.
9. **Priority:** High.
10. **Initial status:** AUDIT_COMPLETE (approval/P4 governance outstanding).
11. **Capability link:** P5-C8.

### P6 — Real-World Integrations — capability audit (10 capabilities)

| # | Capability | Classification | Linked task / source evidence |
| --- | --- | --- | --- |
| P6-C1 | Search provider integrations | COMPLETE | `P6-01`; `tools/web_tools.py:309-388` fallback chain (Tavily → DDG → Wikipedia), `test_live_research.py:91-201`. |
| P6-C2 | Web content extraction | COMPLETE | `tools/web_tools.py:566-614 WebFetchTool`, SSRF + redirect-hop validation, `test_web_page_tool.py`. |
| P6-C3 | Document and PDF ingestion | COMPLETE | `tools/pdf_tool.py`, `tools/document_tool.py`, `tools/ocr.py`, `test_pdf_tool` coverage in `test_multimodal_tools.py`. |
| P6-C4 | External API integrations | PARTIAL | `P6-02`; 7 keyless connectors + Tavily + opt-in model providers; no dedicated DB/news/structured-data service connector. |
| P6-C5 | MCP-compatible tool integrations | MISSING | No MCP server or protocol implementation found in `src/` (verified by source search). `ToolRegistry`/`Tool` contracts are MCP-*shaped* only. → **new task P6-07**. |
| P6-C6 | Data normalization | PARTIAL | `evidence/evidence.py`, `tools/source_common.py`, `tools/selector.py::Modality`; normalization is per-tool, no unified stage. |
| P6-C7 | Retry and timeout handling | COMPLETE | `P6-01`; `runtime/harness.py:243-360`, `tools/source_common.py:94-109`, bounded deterministic retry. |
| P6-C8 | Rate limiting | PARTIAL | `api/main.py:81-108 ResearchRunSemaphore` (429) + body cap (413) + `source_common` backoff; no per-client/per-token RPS limit. → **new task P6-08**. |
| P6-C9 | Caching | COMPLETE | `api/research_service.py:161-166` bounded read cache, P3-05 coherence, P2-06 catalog cache, `test_cache_coherence.py`. |
| P6-C10 | Integration failure recovery | COMPLETE | `P6-04`/`P6-06`; `models/routed_gateway.py:39-98`, orchestrator per-task isolation (`master_research_orchestrator.py:358-392`). |

**P6 totals:** 10 capabilities — COMPLETE 6, PARTIAL 3, MISSING 1, BLOCKED 0, N/A 0.

#### New P6 tasks

**P6-07 — MCP-Compatible Tool Integration (evaluate then, if justified, implement)**
1. **Task ID:** P6-07
2. **Task name:** MCP-Compatible Tool Integration
3. **Description:** Evaluate whether an MCP-compatible adapter adds interview/portfolio value; if justified, expose the existing typed `Tool` contracts through a thin, opt-in tool-descriptor adapter. Do **not** create a new tool ecosystem or add a mandatory MCP dependency.
4. **Expected outcome:** a documented decision plus, if approved, an opt-in adapter; default offline path unchanged; no external calls in mandatory tests.
5. **Relevant files/modules:** `src/deep_research/tools/definition.py`, `src/deep_research/tools/registry.py`, `src/deep_research/tools/selector.py`, `docs/ARCHITECTURE.md`, `tests/unit/test_mcp_compatibility.py`.
6. **Dependencies:** existing tool registry; owner decision on MCP scope.
7. **Acceptance criteria:** opt-in and default-off; no new mandatory dependency; descriptors derived deterministically from registered tools; all existing tool/registry tests remain green; zero live MCP calls in mandatory suite.
8. **Required tests:** descriptor parity tests, opt-in/default-off tests, full gates.
9. **Priority:** Medium.
10. **Initial status:** BLOCKED (design decision + owner approval).
11. **Capability link:** P6-C5.

**P6-08 — Per-Client Request Rate Limiting**
1. **Task ID:** P6-08
2. **Task name:** Per-Client Request Rate Limiting
3. **Description:** Add optional per-token/per-client request-rate limiting alongside the existing global concurrency semaphore and request-body cap.
4. **Expected outcome:** authenticated clients are limited independently; excess requests receive 429; default behaviour unchanged.
5. **Relevant files/modules:** `src/deep_research/api/main.py`, `src/deep_research/core/config.py`, `tests/unit/test_api_rate_limit.py`.
6. **Dependencies:** P7-05 auth boundary; existing `ResearchRunSemaphore`.
7. **Acceptance criteria:** configured rate enforced in tests; distinct clients tracked; no new dependency; public OpenAPI contract unchanged; existing auth tests green.
8. **Required tests:** rate-limit threshold, per-client isolation, disabled-default, full gates.
9. **Priority:** Low.
10. **Initial status:** AUDIT_COMPLETE.
11. **Capability link:** P6-C8.

### P7 — Production Deployment & Reliability — capability audit (11 capabilities)

| # | Capability | Classification | Linked task / source evidence |
| --- | --- | --- | --- |
| P7-C1 | Configuration management | COMPLETE | `core/config.py`, `scale/config.py`, `test_config.py`, `test_settings_shared_env.py`. |
| P7-C2 | Secrets management | PARTIAL | `P7-03`; `control/secrets_store.py`, `observability/redaction.py`, `security/data_safety.py`; `.env.example` missing one flag, no tracked-secret scan job. |
| P7-C3 | Logging and observability | PARTIAL | `P7-06`; `observability/{logging,redaction,metrics}.py`, opt-in `/metrics`; no SLO/alerting/runbook. |
| P7-C4 | Error handling | COMPLETE | `api/error_handlers.py`, `errors/base.py`, `runtime/harness.py` normalized failures; `test_api.py`. |
| P7-C5 | Execution monitoring | PARTIAL | `P7-06`; audit log (`control/runtime.py:190`), metrics, `backend_status(probe=True)`; `/ready` is a stub with no dependency check. |
| P7-C6 | Persistent task state | COMPLETE | `persistence/*`, PostgreSQL-only `ResearchSessionSnapshot`, `test_postgres_persistence.py`. |
| P7-C7 | Checkpoint and recovery mechanisms | COMPLETE | `master_research_orchestrator.py` `recover_session`/`resume_research`/`_persist_checkpoint`, P3-04, `test_resume_checkpoint.py`. |
| P7-C8 | Security and input validation | COMPLETE | `P7-05`; bearer auth, 413/429, `extra="forbid"`, secret rejection, SSRF, `test_research_api_auth.py`. |
| P7-C9 | Performance optimization | COMPLETE | P2 vector/RAG tuning, bounded parallelism, `performance/benchmark.py`, P4-01 regression gate. |
| P7-C10 | Deployment readiness | PARTIAL | `P7-01`; `Dockerfile`, `docker-compose.yml`, `quality.yml`; no clean-environment runbook; compose is loopback/local-dev. |
| P7-C11 | CI/CD and automated testing | COMPLETE | `.github/workflows/quality.yml`, Python 3.11–3.13 matrix, `uv.lock`, opt-in P4-05 dependency audit. |

**P7 totals:** 11 capabilities — COMPLETE 7, PARTIAL 4, MISSING 0, BLOCKED 0, N/A 0. *(No new P7 task: all gaps are already represented by P7-01/03/04/06.)*

### P8 — Autonomous Multi-Agent Research — capability audit (10 capabilities)

| # | Capability | Classification | Linked task / source evidence |
| --- | --- | --- | --- |
| P8-C1 | Supervisor and worker agent architecture | PARTIAL | `P8-06`; orchestrator acts as supervisor with five injected role agents; no named supervisor component or per-agent permission matrix. |
| P8-C2 | Dynamic task decomposition | COMPLETE | `P8-01`; `planning_agent.py` bounded `create_plan` + gap-driven replan, `test_plan_task_cap.py`. |
| P8-C3 | Agent-to-agent communication | PARTIAL | Implicit only: shared `ResearchState`, `EvaluationResult.gaps`, decision log. No typed message/recipient contract. → **new task P8-07**. |
| P8-C4 | Parallel research execution | PARTIAL | `P8-03`; `master_research_orchestrator.py:333-392` `asyncio.gather` + bounded model gateway; no explicit task-concurrency semaphore. |
| P8-C5 | Agent coordination | PARTIAL | `P8-02`; orchestrator delegation + `step_gate.py`/`ControlGate`; no named specialist registry or per-delegation tool budget. |
| P8-C6 | Research review and critique | PARTIAL | `P8-04`; advisory contradictions/verdicts, no dedicated critic or critique-driven replan. |
| P8-C7 | Iterative refinement | COMPLETE | `P8-05`; bounded CONTINUE→planning loop, `test_orchestrator.py:206-271`. |
| P8-C8 | Human approval checkpoints | COMPLETE | `step_gate.py`, `control/service.py:39-78`, `control/api.py`, `test_step_approval.py`. |
| P8-C9 | Agent failure recovery | COMPLETE | `master_research_orchestrator.py` per-task isolation + partial reports, `test_parallel_research_tasks.py`. |
| P8-C10 | Final report synthesis | COMPLETE | `core/agents/report_agent.py`, `export/`, `test_report_charts.py`. |

**P8 totals:** 10 capabilities — COMPLETE 5, PARTIAL 5, MISSING 0, BLOCKED 0, N/A 0.

#### New P8 task

**P8-07 — Explicit Agent-to-Agent Communication Contract**
1. **Task ID:** P8-07
2. **Task name:** Explicit Agent-to-Agent Communication Contract
3. **Description:** Introduce a typed inter-agent message envelope (sender, recipient, scope, payload) carried on `ResearchState`, so critique/gaps from evaluation and critic are explicitly addressed to planner/research agents instead of being read from loose state fields.
4. **Expected outcome:** critique and gap handoffs are typed, bounded and traceable; default run output is unchanged.
5. **Relevant files/modules:** `src/deep_research/domain/research/research_state.py`, `src/deep_research/core/orchestration/master_research_orchestrator.py`, `src/deep_research/core/agents/*`, `tests/unit/test_agent_communication.py`.
6. **Dependencies:** P8-04 (critic), P8-05 (adaptive loop), P5-04 (evidence mapping).
7. **Acceptance criteria:** messages carry sender/recipient/scope; message count bounded; additive fields only; default-path report is unchanged; full gates green.
8. **Required tests:** typed handoff, bound enforcement, trace test, regression against existing orchestrator tests.
9. **Priority:** Medium.
10. **Initial status:** BLOCKED (depends on P8-04 and owner approval).
11. **Capability link:** P8-C3.

### Consolidated capability counts

| Phase | Total | COMPLETE | PARTIAL | MISSING | BLOCKED | N/A |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P5 | 9 | 5 | 4 | 0 | 0 | 0 |
| P6 | 10 | 6 | 3 | 1 | 0 | 0 |
| P7 | 11 | 7 | 4 | 0 | 0 | 0 |
| P8 | 10 | 5 | 5 | 0 | 0 | 0 |
| **Total** | **40** | **23** | **16** | **1** | **0** | **0** |

Registered tasks: 24 prior (`P5-01`…`P8-06`) + 4 new (`P5-07`, `P6-07`, `P6-08`, `P8-07`) = **28**. All are PROPOSED / NOT APPROVED; 23 capabilities are already implemented and are explicitly **not** re-planned as tasks. *(2026-11-22: five of these 28 are COMPLETE_AND_PUSHED per the delivery reconciliation section below; this 2026-11-21 status is retained as history.)*

---

## Delivery Audit Addendum and Implementation Roadmap (2026-11-21)

**P4 delivery correction (historical P4 text above is preserved unchanged).** An independent Git audit found that all five P4 tasks are already **MERGED** to `origin/main`: P4-01 via commit `c6b9d95` (PR #17), and P4-02…P4-05 via squash commit `7fd4746` (PR #18). The local feature commits `ec26d3a` + `e40c101` produce a tree byte-identical to `origin/main` (`git diff origin/main HEAD` is empty). Earlier statements that P4 was "not committed / not pushed / not merged" are therefore stale and are superseded by this dated addendum. Implementation and focused tests are VERIFIED (30 passed, 2 skipped). Governance remains **UNDER_REVIEW**, not APPROVED: no formal approval artifact or acceptance record exists, and live GitHub PR/CI verification was unavailable (HTTP 404 for the repository). See `internal-docs/TASKS.md` → "P4 Delivery & Governance Audit".

**Implementation roadmap.** The owner-approved implementation order for the next five tasks is fixed and must not be reordered without approval: **P5-06 → P5-04 → P8-04 → P5-07 → P6-08**. The canonical master tracking table — with prompt, audit, implementation, test, review and GitHub status columns — is maintained in `internal-docs/TASKS.md` → "P5–P8 Master Implementation Tracker". This roadmap document defines task scope and acceptance criteria; it does **not** duplicate the tracker. No P5–P8 implementation has begun; the next action is owner review and authorization of P5-06 only. *(2026-11-22 supersession: five tasks are now COMPLETE_AND_PUSHED; see the delivery reconciliation section below. This 2026-11-21 statement is retained as history.)*

**P5-06 implementation status update (2026-11-21 — dated, historical statement above preserved):** owner authorization was given and P5-06 was implemented and focused-tested. The additive `report["coverage"]` structure contains `questions`, `question_counts`, `evidence_coverage` (reusing `offline_eval._coverage()`), `missing_evidence`, `gaps`, `limitations` and `unverified_claims` (reusing `ClaimVerifier` verdicts). The Markdown section is inserted with the existing `insert_section` helper before `## Sources`. No existing report field was removed or renamed; no new scoring system or dependency was added. Status is recorded in `internal-docs/TASKS.md`; P5-06 remains NOT_REVIEWED and NOT_COMMITTED pending owner review and separate GitHub-delivery authorization. Tasks P5-04, P8-04, P5-07 and P6-08 remain pending and untouched. *(2026-11-22 supersession: all five tasks have since been implemented, tested, committed and pushed to `feature/p4-remaining`; see the delivery reconciliation section below. Retained as history.)*

**Post-review correction note (2026-11-21, dated addition to the paragraph above):** the final source review's findings were corrected within P5-06 scope; questions are now aggregated across all plans with evidence-corroborated status, advisory failures emit a sanitized diagnostic, Markdown sections are non-redundant, gaps are de-duplicated on full normalized text, and zero-score reports are explained. P5-06 remains pending owner acceptance and uncommitted.

## P5–P8 Delivery Reconciliation (2026-11-22 — dated; historical statements above preserved)

The 2026-11-21 statements "No P5–P8 implementation has begun", "Tasks P5-04, P8-04, P5-07 and P6-08 remain pending and untouched" and "All are PROPOSED / NOT APPROVED" are superseded by verified Git evidence for the five tasks below. Task scope, acceptance criteria, dependencies and the owner-fixed order **P5-06 → P5-04 → P8-04 → P5-07 → P6-08** are unchanged; only delivery status is reconciled.

| Task | Status | Commit | Test evidence | DISTINCTION |
| --- | --- | --- | --- | --- |
| P5-06 Evidence Coverage Report | COMPLETE_AND_PUSHED | `ded49d40cc7565c373ebf018d277380d26b19d0` | 29 focused passed, 1 skipped, 1 DB-dependent BLOCKED | Implemented, tested, committed, pushed to `feature/p4-remaining`; **NOT** merged into `main`; no PR |
| P5-04 Claim–Evidence Mapping | COMPLETE_AND_PUSHED | `29873ce395b2634fa66ae7d9c7c9f345f58450eb` | 15 focused passed | Same distinction |
| P6-08 Per-Client Request Rate Limiting | COMPLETE_AND_PUSHED | `099006dff322519a53b2dda0a7e87ed1909116d7` | 22 dedicated + 3 config passed; gates green | Same distinction |
| P8-04 Critic & Counter-Arguments | COMPLETE_AND_PUSHED | `f53273cab0005ef1549ca56e94d5515df9850a1c` | 16 focused passed | Same distinction |
| P5-07 Hallucination Detection | COMPLETE_AND_PUSHED | `f53273cab0005ef1549ca56e94d5515df9850a1c` | 16 focused passed; 32 dedicated + 75 combined regression passed | Same distinction |

Local HEAD, `origin/feature/p4-remaining` and the live remote all equal `f53273cab0005ef1549ca56e94d5515df9850a1c` (0 ahead / 0 behind). None of the four commits is an ancestor of `origin/main` (`7fd4746`), and no PR refs exist for them. Database-dependent tests remain **BLOCKED** because `ADR_DATABASE_URL` / `ADR_TEST_DATABASE_URL` are not configured; no claim of a full-suite pass is made. `P6-07` and `P8-07` remain **BLOCKED** pending owner design decisions. Canonical per-task status is in `internal-docs/TASKS.md` → "P5–P8 Master Implementation Tracker". *(2026-11-22 supersession: the two design decisions were supplied by the owner's explicit nine-task implementation request, and the full suite was executed against a disposable PostgreSQL; see the addendum below. This 2026-11-22 morning statement is retained as history.)*

---

## 2026-11-22 Addendum — Nine-Task Implementation and Capability Reconciliation (local only)

The owner's 2026-11-22 request authorized and scoped the remaining tasks below. Scope, dependencies and acceptance criteria in this roadmap are unchanged; only implementation/verification status moves. No commit, push, PR or merge occurred.

| Task | Status now | Capability effect | Limitation retained |
| --- | --- | --- | --- |
| P7-01 | PARTIAL | P7-C10 PARTIAL → documented runbook + validated topology (`docs/DEPLOYMENT.md`) | Clean-environment image build not validated offline (PyPI resolution) |
| P7-02 | PARTIAL | P7-C10 hardening evidenced: non-root image + `no-new-privileges`, `cap_drop: ALL`, `pids_limit` on `api`; loopback README | No offline `docker build`; no vulnerability-DB scan |
| P7-04 | COMPLETE_AND_TESTED_LOCALLY | New P7 backup/recovery capability; fail-closed schema guard | Physical dump/restore operator procedure not executed here; logical scope is sessions |
| P8-07 | COMPLETE_AND_TESTED_LOCALLY | P8-C3 PARTIAL → COMPLETE (typed, bounded envelopes) | Additive opt-in field; default report unchanged |
| P8-02 | COMPLETE_AND_TESTED_LOCALLY | P8-C5 PARTIAL → COMPLETE (registry, scope, tool budget, no escalation) | Registry is additive; orchestrator adoption is a follow-up |
| P8-03 | COMPLETE_AND_TESTED_LOCALLY | P8-C4 PARTIAL → COMPLETE (task cap + isolated deterministic aggregation) | Model-call cap (P2-05) remains a separate layer |
| P8-06 | PARTIAL | P8-C1 PARTIAL → named supervisor with permission matrix + cancellation token + limit assertions | No main-API cancel endpoint; cost is advisory only |
| P6-02 | PARTIAL | P6-C4 remains PARTIAL with a recorded "no new connector justified" decision | Structured-data/news connector deferred |
| P6-07 | COMPLETE_AND_TESTED_LOCALLY | P6-C5 MISSING → COMPLETE (descriptor-only, default-off adapter) | No MCP server/transport by design; no new dependency |

Capability effect: the previous reconciliation recorded 26/40 COMPLETE, 13 PARTIAL and 1 MISSING. This batch clears the only MISSING capability (P6-C5 via P6-07) and moves P8-C3, P8-C4 and P8-C5 to COMPLETE, so at least 30/40 are COMPLETE with 0 MISSING; counting the seven pre-existing Group A/B local implementations (P5-C4, P5-C6, P5-C7 and the P7 secrets/observability gaps) raises the floor to at least 33/40. Exact per-capability renumbering is deliberately left to owner review rather than asserted here. Canonical task statuses and counts are in `internal-docs/TASKS.md` → "2026-11-22 — Nine-Task Batch Assessment and Local Implementation".
