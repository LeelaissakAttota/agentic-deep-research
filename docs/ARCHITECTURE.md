# Architecture Overview

> **FINAL STATE (2026-11-22, v1.2.0):** All P5-P8 capabilities are addressed (40/40). The limitation statements below are preserved as acceptance-time history; see `internal-docs/TASKS.md` final closeout and `CHANGELOG.md` [1.2.0] for the delivered state.


Based on the approved master architecture (see `docs/architecture/master_architecture.png`), this document describes the software architecture of the Agentic Deep Research.

## Major Components

### 1. Master Research Orchestrator
- **Responsibility**: Coordinating the entire research workflow, delegating to specialized agents, and managing research state.
- **Boundaries**: Interfaces with Planning Agent, Research Agents, Analysis Agent, Evaluation Agent, and Report Agent.
- **Data Flow**: Receives user research question, outputs research plan, manages task delegation, synthesizes final report.

### 2. Planning Agent
- **Responsibility**: Decomposing research questions into actionable research tasks and creating research plans.
- **Boundaries**: Receives research question from Orchestrator, outputs structured research plan.

### 3. Research Agents (Specialized)
- **Responsibility**: Executing individual research tasks using appropriate tools (web search, document analysis, etc.).
- **Boundaries**: Interacts with Tool Registry, executes tool calls, returns raw findings and evidence.

### 4. Analysis/Synthesis Agent
- **Responsibility**: Extracting evidence from raw findings, analyzing information, and synthesizing insights.
- **Boundaries**: Receives raw research outputs, outputs analyzed evidence and claims.

### 5. Evaluation/Reflection Agent
- **Responsibility**: Evaluating research quality, checking for evidence gaps, and determining if replanning is needed.
- **Boundaries**: Receives synthesized analysis, outputs evaluation score and gap report; can trigger replanning.

### 6. Report Agent
- **Responsibility**: Generating final traceable report with citations from validated evidence and claims.
- **Boundaries**: Receives evaluated analysis, outputs final report in multiple formats.

### 7. Tool Registry
- **Responsibility**: Managing available research tools and enabling dynamic tool selection.
- **Boundaries**: Provides tool interfaces to Research Agents; tools include web search, document parsers, image/video analyzers, API clients.

### 8. Evidence Pipeline
- **Responsibility**: Normalizing evidence from diverse sources, establishing provenance, and supporting citation generation.
- **Boundaries**: Connects Research Agents to Analysis Agent; ensures evidence is traceable to source.

### 9. Context & Memory System
- **Responsibility**: Separating durable research memory, active `ResearchState`, and bounded per-agent working context.
- **Boundaries**: `ResearchSessionRepository` owns persistence; `BoundedResearchMemory` performs deterministic retrieval; `ResearchContextBuilder` selects a small traceable context that can be supplied to agents.

### 10. Model Gateway
- **Responsibility**: Abstracting interactions with various LLM providers (development and runtime).
- **Boundaries**: Used by all agents for LLM calls; provider-agnostic interface.

### 11. Observability & Logging
- **Responsibility**: Tracking agent actions, tool usage, token consumption, and system performance.
- **Boundaries**: Cross-cutting concern; integrated into all major components.

## Data Flow Summary
1. User submits research question to Orchestrator.
2. Orchestrator delegates to Planning Agent to create research plan.
3. Orchestrator delegates research tasks to specialized Research Agents.
4. Research Agents use tools to collect multimodal information, returning raw findings.
5. Analysis/Synthesis Agent processes findings to extract evidence and form claims.
6. Evaluation/Reflection Agent assesses quality and identifies gaps.
7. If gaps found, Orchestrator may replan; otherwise, proceeds to Report Agent.
8. Report Agent generates final report with citations from validated evidence.

## Phase 4 Research State Graph

The orchestrator enforces these legal transitions:

`initialized → planning → researching → analyzing → evaluating`

Evaluation then selects one of four bounded paths:

- `CONTINUE`: return to `planning` with normalized evidence gaps and retained reflection context.
- `COMPLETE`: transition through `reporting` to `completed` after the report is stored.
- `BLOCKED`: terminate as `blocked`.
- `FAILED`: terminate as `failed`.

If `CONTINUE` consumes the configured iteration limit, the orchestrator terminates as `failed` with an explicit bound-exhaustion error. `ResearchState` retains plan IDs, visited statuses, and evaluation records; Phase 5 can now checkpoint and reconstruct that state.

## Phase 5 Research Intelligence

Phase 5 preserves this dependency direction:

`domain models ← persistence protocol ← PostgreSQL adapter`

`persistence protocol ← bounded research memory ← context builder ← agent workflow`

`ResearchSessionSnapshot` is the versioned recovery aggregate. It stores the request, active state, plans and tasks, sources, evidence, claims, task/evidence links, evaluation history, and report metadata. PostgreSQL stores each aggregate atomically as canonical JSON in `research_sessions` and checks schema version `1` during initialization and reads. The schema is managed by version-controlled, forward-only migrations; there is no SQLite or other database, and no in-memory fallback, and startup fails closed when `ADR_DATABASE_URL` is missing or invalid: the FastAPI lifespan raises a typed `DatabaseConfigurationError` before any directory is created, and `/ready` pings PostgreSQL and returns 503 when the database is unreachable (`/health` stays liveness-only).

Durable memory queries use deterministic lexical overlap. Results are relevance ordered with stable timestamp/UUID tie-breakers, capped by explicit query limits, and return evidence together with its source, supporting claims, task IDs, request ID, and session ID. Existing evidence, source, and claim objects cannot be removed or rewritten by a later snapshot.

The context builder does not invoke a model. It applies configured character, evidence, reflection, gap, task-ID, and candidate-session limits; excludes zero-relevance evidence for non-empty queries; truncates only the working excerpt; and retains the original evidence/source/claim identifiers plus a selection trace. Historical evidence is never changed by context compression.

The orchestrator accepts persistence and context dependencies optionally. When configured, it checkpoints bounded workflow state, supplies working context through backward-compatible optional agent parameters, and can reconstruct a saved session without starting a new loop. A normalized persistence failure terminates the run once as `failed`; Phase 5 adds no retry loop.

### Phase 5 Limitations

- PostgreSQL is the sole persistence backend; concurrent writes are serialized by row locks and a bounded connection pool.
- Retrieval is lexical rather than embedding- or model-based, so semantic matches without shared terms are not selected.
- The context character limit is deterministic text sizing, not tokenizer-specific Phase 6 token accounting.
- Recovery reconstructs saved state but does not automatically resume a partially completed iteration.
- Legacy tool outputs containing only evidence/source IDs preserve those IDs, but content retrieval requires the corresponding domain objects to be stored in the session snapshot.

## Failure Boundaries
- Tool and model execution enter the Phase 6 harness before external work begins.
- Transient connection and timeout failures use bounded deterministic retry; permanent and unknown failures fail closed without retry.
- Ordered model fallback is provider neutral and occurs only after a route exhausts eligible transient retries.
- Evidence validation prevents propagation of unverified claims.
- Persistence failures are normalized and terminate the active run without retry recursion.
- Context selection and deterministic excerpt truncation prevent unbounded working context.

## Configuration
- Environment-based configuration for API keys, model endpoints, and system limits.
- Separate configuration for development vs. production.

## Phase 6 Reliability and Product Integration

Phase 6 adds this optional application-layer boundary without changing the Phase 4 state graph or Phase 5 context flow:

`orchestrator → execution harness → agent abstraction → provider/tool abstraction`

`settings → RuntimeLimits → RuntimeBudgetManager → RuntimeReport`

The harness owns a session-scoped `RuntimeBudgetManager`, retry policies, `asyncio` timeouts, sanitized `RuntimeEvent` emission, and normalized `RuntimeControlError` failures. Each physical retry is charged as a call. `begin_iteration()` is called exactly once per research iteration, so retry exhaustion cannot advance or recursively re-enter the research loop. The smaller of the operation timeout and remaining session time bounds every asynchronous call.

Planning, analysis, evaluation, and reporting calls are metered as model operations. Research-task calls are metered as tool operations; paid/network API accounting is activated explicitly in task metadata. Measurable provider `total_tokens` values are validated after responses. Budget, emergency-stop, timeout, transient, and permanent failures terminate once as `failed`, retain sanitized failure metadata, attach a runtime usage report, and remain compatible with PostgreSQL checkpoints and recovery.

`RoutedModelGateway` depends only on `ModelGateway` routes and the harness. It retries a route according to the model policy, then advances in declared order only for transient or timeout exhaustion. It never imports provider SDKs.

The product boundary is FastAPI: `POST /research` starts a bounded deterministic run and `GET /research/{session_id}` reads from a bounded process-local cache, falling back to PostgreSQL (the authoritative store) on a cache miss. No graphical UI was defined by the repository contract. Durable product deployments configure `ADR_DATABASE_URL`; the default API makes no network or paid call.

### Phase 6 Limitations

- The process-local read cache retains at most 100 insertion-ordered sessions; PostgreSQL remains authoritative and is not a distributed job queue.
- `asyncio` timeouts require asynchronous providers to honor cancellation; blocking SDKs need an adapter-level thread/process boundary.
- Token enforcement is exact only when a provider reports `total_tokens`; agent calls without usage data remain request-count and time bounded.
- Provider price catalogs and monetary cost estimation are not implemented because no authoritative pricing source is defined.
  - *Dated reconciliation (2026-11-24): this is acceptance-time history. Monetary estimation is now opt-in via `DEEP_RESEARCH_COST_ESTIMATION_ENABLED` and `runtime/cost.py`; with no labelled catalog prices the estimate stays `unknown` rather than fabricated.*
- Automatic continuation of a partially completed recovered iteration remains unsupported.

## Phase 7 Final Integration

Phase 7 does not change the frozen state graph or introduce a new provider boundary. It validates the composed path:

`validated request → orchestrator → bounded context → execution harness → deterministic agents/tools → report/runtime metadata → PostgreSQL checkpoint/recovery`

API metadata has independent item/key/value bounds and rejects secret-like fields before orchestration. A shared data-safety helper reports only the offending structural path; the PostgreSQL repository uses the same helper before serialization. Tool exceptions are normalized to a stable public message plus exception type and failure category, never the raw exception message.

The offline demo composes `ResearchApplication` and existing deterministic agents. Its ten-scenario maximum is separate from research-iteration, retry, fallback, and recovery bounds. GitHub Actions reproduces the repository's pytest, Ruff, and strict MyPy gates on Python 3.11, 3.12 and 3.13.

### Phase 7 Limitations

- The demo is synthetic/offline; its web and document tool implementations are deterministic fakes, not live retrieval.
- The default full-stack deterministic run persists stable evidence/source identifiers but not full evidence/source objects because Phase 3 legacy tool output supplies identifiers only.
- Live research mode is implemented (`DEEP_RESEARCH_RESEARCH_MODE=live`): web search/fetch plus optional free OpenRouter synthesis. The default remains offline.
- Audio/video analysis (`media_analyzer`) is implemented but off by default. Enable it with `ADR_MEDIA_ENABLED=true` and `pip install -e ".[media]"`.
- Paid APIs are not used. Model calls go through the free-only guard.
- The frozen roadmap defines no Phase 8 scope. Post-Phase-7 work (dashboard, live mode, multimodal, GraphRAG, demo-readiness) shipped without a Phase 8 contract. No Phase 8 planned at this time.
  - *Dated reconciliation (2026-11-24): this is acceptance-time history. All 28 P5–P8 task IDs were subsequently implemented and tested; see the "P5–P8 Planning Addendum" dated notes below and `internal-docs/TASKS.md` for the canonical status.*

## P5–P8 Planning Addendum (2026-11-21 — PROPOSED — NOT APPROVED)

The limitation statements above are preserved as acceptance-time history and are intentionally not rewritten. The authoritative roadmap now defines Phase 8 (P2, COMPLETE), Phase 9 (P3) and Phase 10 (P4), plus proposed P5–P8 (Phase 11–14) planning candidates. A source-level capability audit recorded 23 of 40 requested P5–P8 capabilities as already implemented and wired into the workflow — including the planner, tool registry, evidence/citation graph, verification, PostgreSQL persistence, checkpoint/resume, runtime budgets, control API approval gates, bounded model gateway and container/CI setup. The audit found no MCP server implementation in `src/`. Only four genuinely new tasks were added (`P5-07`, `P6-07`, `P6-08`, `P8-07`); the remaining gaps are refinements of capabilities that already exist. No architecture was changed by this addendum. See `internal-docs/ROADMAP.md` and `internal-docs/TASKS.md` for evidence and task definitions.

**Implementation roadmap and tracker.** `internal-docs/ROADMAP.md` owns task scope and acceptance criteria; `internal-docs/TASKS.md` → "P5–P8 Master Implementation Tracker" is the single canonical tracker for workflow status. The owner-fixed implementation order is P5-06 (Evidence Coverage Report) → P5-04 (Claim–Evidence Mapping) → P8-04 (Research Critic & Counter-Arguments) → P5-07 (Hallucination Detection) → P6-08 (Per-client Rate Limiting). All five are additive changes on existing seams: the report builder (`core/agents/report_agent.py` + `verification/`), the evidence/claim graph (`evidence/`), and the API boundary (`api/main.py`, `core/config.py`). No new persistence backend, tool runtime, model provider or infrastructure layer is introduced. P4 is delivered (merged to `main`) and awaiting governance acceptance; P5-P8 implementation has not started.

**Dated status note (2026-11-21 — supersedes the stale statements above without rewriting them).** P4-01 through P4-05 were formally accepted by the owner. P5-06 implementation is completed and targeted corrections from the final source review are being addressed; P5-06 final owner acceptance remains pending and its GitHub delivery remains uncommitted. The remaining implementation order is unchanged: P5-06 → P5-04 → P8-04 → P5-07 → P6-08, with tasks 2–5 still pending. The canonical status is `internal-docs/TASKS.md` → "P5–P8 Master Implementation Tracker".

**Delivery and implementation note (2026-11-22 — dated; historical statements above preserved).** The five owner-ordered tasks are now **COMPLETE_AND_PUSHED** to `feature/p4-remaining`, not merged into `main` and with no PR created: P5-06 (`ded49d4`), P5-04 (`29873ce`), P6-08 (`099006d`), P8-04 and P5-07 (`f53273c`). These close capabilities P5-C8, P6-C8 and P8-C6, moving capability coverage from 23/40 to 26/40 COMPLETE. An additional set of additive, offline report-side verification modules has been implemented locally (not yet committed or pushed): P5-02 citation-to-evidence verification (`verification/citation_verification.py`), P5-01 traceable source credibility (`verification/source_credibility.py`, with the legacy domain-tier heuristic retained for display only), P5-05 separate quality dimensions (`verification/quality_evaluation.py`), P6-03 freshness/timestamp validation (`verification/freshness.py`) and P6-05 deterministic source deduplication (`verification/source_dedup.py`), plus P7-03 `.env.example` completeness and P7-06 a credential-free readiness snapshot (`observability/readiness.py`) that leaves the public `/ready` contract unchanged. Database-dependent verification remains BLOCKED without `ADR_DATABASE_URL` / `ADR_TEST_DATABASE_URL`. Canonical status remains `internal-docs/TASKS.md` → "P5–P8 Master Implementation Tracker".

**2026-11-26 addendum (H1–H3):** the historical note above is preserved. `/ready` now performs a real PostgreSQL ping and returns 503 (not 200) on a database outage; `GET /research/{id}` and DB-dependent `POST /research` return a credential-free 503 instead of 500; `safe_url` parses the authority with the last `@` so a password containing `@` cannot leak; wrapped persistence errors retain `sqlstate`; and `ADR_REQUIRE_PG=1` converts PG test skips into failures.
