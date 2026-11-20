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

**Status: Approved (2026-11-20); P2-01 through P2-04 complete.** `P2` is the roadmap designation of **Phase 8**, the next approved project phase. P2-05 and P2-06 remain NOT STARTED and are outside the current implementation scope. This contract supersedes only the earlier statement that no Phase 8 contract existed; it does not rewrite Phase 0–7 history, acceptance records, or the P1 PostgreSQL decisions.

**Objective:** establish measurable performance/scalability baselines, then improve specific paths only where before/after evidence justifies the change, without altering Phase 0–7 behaviour or P1 persistence guarantees.

**Boundaries:** deterministic offline validation only; no live model or paid API calls, production databases, new mandatory dependencies, SQLite reintroduction, or changes to Decisions 017–022. All mandatory validation remains cost $0.

### Approved tasks (all NOT STARTED; implement strictly one at a time)

- **P2-01 — Performance Benchmark Baseline** (NOT STARTED). *Scope:* deterministic offline harness using stdlib `time.perf_counter` and existing fixtures; measure retrieval paths (local vector store, RAG hybrid with fake embeddings) and one offline orchestrator run with deterministic mocks; record median and p95 locally (gitignored). *Acceptance:* runs with no network, credentials or database; reproducible median/p95; method documented; no performance claim without before/after evidence; no machine-specific timing pass/fail thresholds. *Dependencies:* none. *Tests:* harness tests plus full quality gates. *DoD:* harness implemented, evidence recorded, docs updated, gates green.
- **P2-02 — HTTP Connection Pooling** (NOT STARTED). *Scope:* shared injectable `httpx` client policy for model providers; remove per-call client creation; configurable limits/timeouts with safe lifecycle; no behaviour change. *Acceptance:* injected fake transport proves reuse and configured limits; timeout/retry/budget semantics unchanged; no regressions. *Dependencies:* P2-01 (baseline). *Tests:* provider tests with fake transports plus full gates. *DoD:* code, tests, before/after measurements, docs, gates green.
- **P2-03 — Vector Search Optimization** (NOT STARTED). *Scope:* improve local vector search / RAG index query paths; ANN/index tuning only with measured justification; preserve top-k correctness parity. *Acceptance:* measured before/after with P2-01 harness; top-k IDs/scores parity; pgvector path unaffected. *Dependencies:* P2-01. *Tests:* retrieval parity and vector-store tests plus full gates. *DoD:* code, tests, evidence-backed results, docs, gates green.
- **P2-04 — RAG Reranking Integration** (NOT STARTED). *Scope:* wire the existing `memory/reranker.py` (cross-encoder with lexical fallback) into the RAG query path behind configuration; keep cross-encoder optional. *Acceptance:* default behaviour preserved; deterministic lexical fallback; no new mandatory dependency; offline fixtures only. *Dependencies:* P2-01; **independent of P2-03** (see evidence below). *Tests:* RAG/reranker tests plus full gates. *DoD:* code, tests, documented config, docs, gates green.
- **P2-05 — Parallel Model Execution** (NOT STARTED). *Scope:* bounded deterministic parallel model calls where safe; explicit concurrency cap; harness/budget accounting and result ordering unchanged. *Acceptance:* no duplicate budget charges; identical timeout/retry/failure semantics; mock-only tests. *Dependencies:* P2-02 (shared client), P2-01 (baseline). *Tests:* concurrency and budget tests plus full gates. *DoD:* code, tests, measured evidence, docs, gates green.
- **P2-06 — Prometheus Metrics** (NOT STARTED). *Scope:* opt-in counters/histograms for latency, calls, errors and cache hits; no secrets or user content in labels; optional dependency only. *Acceptance:* disabled by default; in-memory collector tests; security review of emitted fields. *Dependencies:* P2-01 (what to measure), P2-05 (behaviour to instrument). *Tests:* metrics tests plus full gates. *DoD:* code, tests, security review, docs, gates green.

### Order and dependency decision

`P2-01 → {P2-02, P2-03} → P2-04 → P2-05 → P2-06`. Sequential implementation only; parallel task work is not authorised.

**P2-04 does not depend on P2-03.** Evidence (read-only code audit): `src/deep_research/rag/service.py:60–77` builds candidates from BM25 (`bm25_scores`) and `index.vector_search`, then fuses them with RRF; it never imports a reranker. `src/deep_research/memory/reranker.py:14–60` defines `Reranker.score(query, texts) -> list[float]` and `rerank(reranker, query, items: list[tuple[str, str]], top_k)` — an interface over `(id, text)` pairs with no coupling to vector index internals, embeddings, or similarity implementation. Existing `Hit` objects already carry `chunk.text`, so reranking can be applied without changing vector search. P2-01 remains a prerequisite only for measuring any claimed effect.

Post-Phase-7 work (dashboard, live mode, multimodal, GraphRAG, demo-readiness)
shipped before this Phase 8 (P2) contract was approved and remains outside P2 scope.

## Schedule
- August 11: Phase 0 + Phase 1 target
- August 12: Phase 2 target
- August 13: Phase 3 + Phase 4 target
- August 14: Phase 5 target
- August 15: Phase 6 code-complete target
- August 16: Phase 7 testing/stabilization/demo preparation
- August 17: Final testing, stabilization, demo preparation and resume/GitHub release.

*Note: Schedule may be adjusted based on progress; core architectural quality will not be compromised for speed.*
