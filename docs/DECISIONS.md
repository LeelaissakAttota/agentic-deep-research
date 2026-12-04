# Decisions

## Phase 0 Decisions

### Decision 001: Project Structure
- **Date**: 2026-08-11
- **Decision**: Use a `src` layout with the package name `agentic_deep_research`.
- **Rationale**: Standard Python packaging practice; clear separation of source and tests/documentation.

### Decision 002: Documentation Authority
- **Date**: 2026-08-11
- **Decision**: The following documents are authoritative for reconstructing project state:
  PROJECT_RULES.md, ROADMAP.md, ARCHITECTURE.md, PROJECT_STATUS.md, TASKS.md, DECISIONS.md, TESTING_STRATEGY.md, MODEL_POLICY.md, COST_POLICY.md, EVIDENCE_POLICY.md, CITATION_POLICY.md, SECURITY_GUIDELINES.md, GIT_WORKFLOW.md.
- **Rationale**: Ensures future AI agents (and humans) can understand project constraints and progress.

### Decision 003: Engineering Methodologies
- **Date**: 2026-08-11
- **Decision**: Adopt Context Engineering, Loop Engineering, Harness Engineering, Graph/Dependency Engineering, Evaluation Engineering, and Evidence-Driven Development as core methodologies.
- **Rationale**: These methodologies provide disciplined, scalable, and verifiable development practices suited to agentic AI systems.

### Decision 004: Technology Stack
- **Date**: 2026-08-11
- **Decision**: Primary language: Python 3.11-3.13. Web framework: FastAPI (for API layer). Configuration: Pydantic + environment variables. Testing: pytest. Linting: Ruff. Type checking: mypy.
- **Rationale**: Modern, well-supported, and appropriate for the project scope without overengineering.

### Decision 005: Model Abstraction
- **Date**: 2026-08-11
- **Decision**: Design a provider-neutral model gateway to decouple the research engine from specific LLM providers.
- **Rationale**: Allows flexibility in model choice and prevents vendor lock-in.

## Future Phases
_No further phases are planned; the P5-P8 register is complete as of v1.2.0._

## Phase 4 Decisions

### Decision 006: Explicit Research State Graph
- **Date**: 2026-08-13
- **Decision**: Enforce legal workflow transitions in the orchestrator and record every visited state.
- **Rationale**: Makes loop behavior deterministic, inspectable, and testable while preventing accidental terminal-state regressions.

### Decision 007: Evaluation Feedback Is Loop State
- **Date**: 2026-08-13
- **Decision**: Retain the latest evaluation feedback for replanning and an ordered record of every evaluation for reflection evidence.
- **Rationale**: Replanning requires current gaps, while auditability requires the prior records not be overwritten.

### Decision 008: Bounded Deterministic Replanning
- **Date**: 2026-08-13
- **Decision**: Build follow-up plans from normalized, unique evaluation gaps and enforce a positive iteration limit.
- **Rationale**: The research loop must make targeted progress and terminate predictably without introducing Phase 5 memory or Phase 6 retry/budget systems.

## Phase 5 Decisions

### Decision 009: Local File Persistence Adapter
- **Date**: 2026-08-14
- **Decision**: Use a local file database behind a `ResearchSessionRepository` protocol as the Phase 5 local persistence adapter.
- **Rationale**: The repository did not mandate a database. A local file database provided atomic local writes, deterministic initialization, and zero-network tests without adding infrastructure or dependencies.

### Decision 010: Versioned Session Recovery Aggregate
- **Date**: 2026-08-14
- **Decision**: Persist a schema-versioned `ResearchSessionSnapshot` containing the request, active state, plan/task history, evidence graph, evaluation history, and report metadata.
- **Rationale**: An aggregate transaction prevents partial cross-entity checkpoints while retaining stable IDs and complete supported recovery state. Existing source, evidence, and claim objects are immutable across updates.

### Decision 011: Deterministic Bounded Context Selection
- **Date**: 2026-08-14
- **Decision**: Select working context with lexical relevance, stable tie-breakers, explicit item/character limits, and provenance-preserving evidence excerpts.
- **Rationale**: Context construction remains reproducible, testable, provider-independent, and free of LLM cost. This is a context-size mechanism, not the Phase 6 runtime token-budget system.

### Decision 012: Optional Fail-Closed Orchestrator Integration
- **Date**: 2026-08-14
- **Decision**: Inject persistence and context services optionally; checkpoint configured runs, expose session reconstruction, and convert normalized persistence failure into one terminal failure without retry.
- **Rationale**: Existing Phase 0–4 behavior and callers remain compatible while configured workflows gain recovery and bounded agent context without introducing Phase 6 retry infrastructure.

## Phase 6 Decisions

### Decision 013: Session-Scoped Execution Harness
- **Date**: 2026-08-14
- **Decision**: Place optional retry, timeout, resource accounting, emergency-stop, failure normalization, and event observation around orchestrator agent calls through one provider-neutral `ExecutionHarness`.
- **Rationale**: One application-layer boundary makes execution finite, traceable, and testable without coupling domain contracts or agents to infrastructure implementations.

### Decision 014: Retries Are Physical Calls, Not Research Iterations
- **Date**: 2026-08-14
- **Decision**: Count every retry against tool/model budgets while calling `begin_iteration` only from the existing bounded orchestrator loop. Use capped deterministic exponential delays and retry only timeout, connection, or explicit transient failures.
- **Rationale**: This prevents hidden cost and recursive loop growth while retaining deterministic Phase 4 planning/replanning semantics.

### Decision 015: Conservative Model Fallback
- **Date**: 2026-08-14
- **Decision**: Route across ordered `ModelGateway` instances only after transient or timeout exhaustion; permanent, invalid, budget, configuration, and emergency-stop failures do not fall back.
- **Rationale**: Provider independence is preserved without multiplying paid calls for requests that cannot succeed elsewhere.

### Decision 016: API Is the Phase 6 Product Surface
- **Date**: 2026-08-14
- **Decision**: Implement validated bounded FastAPI submission and process-local result lookup; do not invent a graphical frontend where the roadmap permits UI/API integration but defines no UI contract.
- **Rationale**: The API supplies a real product boundary while respecting phase discipline and leaving Phase 7 demo/packaging work untouched.

## Phase 7 Decisions

### Decision 017: Final Integration Adds No Provider Capability
- **Date**: 2026-08-14
- **Decision**: Treat Phase 7 as integration, adversarial validation, stabilization, review, demo, and packaging work only. Do not add live providers, new modality pipelines, a graphical UI, or an undefined Phase 8 feature.
- **Rationale**: ROADMAP.md freezes Phase 7 as Final Integration and contains no feature contract for later work.

### Decision 018: Shared Sensitive-Data Detection
- **Date**: 2026-08-14
- **Decision**: Use one provider-neutral sensitive-data scanner at both API-validation and persistence boundaries, returning only a field path and never a discovered value. Bound metadata keys, values, and item counts; normalize tool exceptions without raw messages.
- **Rationale**: Adversarial validation found that secret-like request metadata and raw deterministic-tool exception text required a common fail-closed control without coupling the API to the local file database.

### Decision 019: Offline Demo Is the Release Demonstration
- **Date**: 2026-08-14
- **Decision**: Package a finite `deep-research-demo`/`python -m deep_research.demo` path through the existing deterministic API application, with a maximum of ten scenarios and explicit synthetic/offline labeling.
- **Rationale**: This demonstrates the actual product boundary, runtime report, and evidence/source identifier flow at $0 without fabricating live multimodal or provider verification.

## P1 Decisions

### Decision 020: PostgreSQL Is the Mandatory Persistence Backend
- **Date**: 2026-11-20
- **Decision**: Use PostgreSQL as the sole persistent backend for research sessions. Remove the local-file repository and all backend-selection/fallback paths; fail closed when `ADR_DATABASE_URL` is missing or non-PostgreSQL. This supersedes Decision 009.
- **Rationale**: Research state must be authoritative, recoverable across restarts, and safe under concurrency. A file-backed fallback cannot provide row locks, connection pooling, or shared state across processes.

### Decision 021: Forward-Only Versioned Migrations Without Data Loss
- **Date**: 2026-11-20
- **Decision**: Keep schema versioning in `schema_metadata` but move DDL into checked-in, forward-only migrations that are idempotent and never drop, reset, or downgrade data.
- **Rationale**: Reproducible schema setup and safe upgrades require version control; silently resetting research data is unacceptable.

### Decision 022: Real PostgreSQL in Persistence Integration Tests
- **Date**: 2026-11-20
- **Decision**: Persistence integration tests connect to a real PostgreSQL instance (`ADR_TEST_DATABASE_URL`), each in an isolated schema. Mock-only and in-memory substitutes do not count as persistence acceptance tests.
- **Rationale**: Transaction, concurrency, pool and recovery behavior can only be validated against the actual database.

## Phase 8 (P2) Decisions

### Decision 023: Benchmark-First Performance Methodology
- **Date**: 2026-11-20
- **Decision**: Phase 8 (P2) begins with P2-01, a deterministic offline benchmark baseline that records median and p95 observations for retrieval and orchestrator paths using stdlib timing and existing fixtures. No performance improvement may be claimed without before/after evidence, and no machine-specific wall-clock pass/fail thresholds are permitted.
- **Rationale**: Without a reproducible local baseline, performance changes cannot be validated; brittle timing gates would produce unreliable CI failures.

### Decision 024: Secure Opt-In Metrics Design
- **Date**: 2026-11-20
- **Decision**: Any P2 observability output (P2-06) must be disabled by default, use optional dependencies only, and never include credentials, prompts, tool inputs, provider responses, or user content in labels or logs. Existing secret-redaction and sanitized-event conventions remain authoritative.
- **Rationale**: Metrics are process-wide and easily exported; they must not widen the project's secret or data-exposure boundary. This decision does not alter P1 Decisions 20–22: PostgreSQL remains the sole persistence backend with forward-only migrations and real-database integration tests.

## Dual-Deployment (Nine-Feature) Decisions

### Decision 025: User/Organization-Controlled Provider Selection and Spending
- **Date**: 2026-12-01
- **Decision**: The platform does not enforce a global preference for free or paid APIs. Each user or organization independently chooses providers, models, credentials, and spending limits. Free, paid, local, and self-hosted providers are supported through the provider-neutral `ModelGateway`. Paid usage requires explicit opt-in, consent, and budget. No silent switching from free/local to paid. Provider capability discovery must not trigger billable requests. Credentials are encrypted where persisted, masked, and never logged.
- **Rationale**: User and organizational autonomy over AI spend and provider choice; prevents forced free-only or paid-only operation; preserves free/local-only enforcement when chosen. See `docs/policies/PROVIDER_SELECTION_AND_SPENDING_POLICY.md`.
- **Supersedes**: The global free-only default mandate (Decision 005-era free-model guard remains as a default, now user-configurable).
