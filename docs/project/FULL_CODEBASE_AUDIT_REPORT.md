# Full Codebase Audit Report — Agentic Deep Research (ADR)

**Audit type:** Read-only, evidence-based, repository-wide code-level audit (Phases 1–7)
**Auditor:** OpenCode (sole technical owner)
**Branch:** `adr-completion-integration`
**HEAD audited:** `e6d78ccef7bed3eb82fdb277bebb6c7c7f47edb6` (`e6d78cc`)
**Worktree:** `C:\Users\leela\Desktop\My Projects\agentic-deep-research\.worktrees\adr-completion-integration`
**Report created:** 2026-12-03
**Report path:** `docs/project/FULL_CODEBASE_AUDIT_REPORT.md` (created after confirming it did not exist)

> **Governing rule applied:** the checked-in source code is the only proof of implementation. Documentation was used exclusively for reconciliation (Section 17). No implementation, migration, dependency change, configuration change, Git delivery action, or database operation was performed.

---

## 1. Executive summary

The ADR codebase is a substantial, largely coherent Python system (206 first-party source files, ~38.4k lines; 188 test files, ~29.8k lines). Its **core** — deterministic/agentic research orchestration, free-model-guarded model gateway, PostgreSQL persistence, exact pgvector retrieval, hybrid BM25+vector RAG, artifact storage, optional media/OCR/STT, FastAPI product boundary, Streamlit dashboard and CI quality gates — is genuinely implemented and connected through real call paths. PostgreSQL is mandatory and no SQLite reference exists in `src/` (independently verified).

However, the audit found that the **multi-tenant security layer (F7) is a component library, not a wired production capability**, and the **F5 prerequisites are not met**:

1. **`app.current_tenant` is set only by `tenancy/jobs.py`** and never by the primary research-session repository, the RAG pgvector store, the dashboard RAG service, or the API middleware. With the strict RLS policy in migration `0005`, this means either (a) a restricted `adr_app` connection sees *no* rows, or (b) an owner/superuser connection bypasses RLS entirely. Database-level tenant isolation is therefore **not established by code** for the main data paths.
2. **RBAC (`check_permission`, `has_permission`, `assert_tenant_access`, `require_tenant_context`) is defined, exported and unit-tested but never called in production.** Any authenticated active member (including `viewer`) can submit research; no role gate exists.
3. **Two concrete cross-tenant data paths were identified:** the "prior work" RAG context path in `ResearchApplication.submit()` calls the non-tenant-aware `build_service()`, so retrieved chunks are not filtered by tenant; and `resume_session_id` is passed to the orchestrator without an ownership check, so a tenant can potentially resume and overwrite another tenant's session.
4. **F5 is not implemented and cannot be validated yet:** there is no HNSW/IVFFLAT index or migration, no ANN mode in the retrieval interface, no ANN configuration, no exact-search fallback logic for ANN, and **no recall@k measurement on a representative dataset** (the existing "recall@k = 1.0" statement is trivially true by construction on random Gaussian vectors).

**F5 readiness verdict: `READY AFTER PREREQUISITE FIXES`.** F5 implementation must **not** start until F7 enforcement is wired, the two cross-tenant paths are closed, a recall@k harness with a representative dataset exists, and the retrieval interface/config contract is extended. These are concrete, localized prerequisites; no fundamental redesign is required, so this is not an architectural-blocker verdict.

The most severe findings are **F-02, F-03 and F-04 (CRITICAL)** and **F-01 (HIGH)**. None of them blocks the existing offline/deterministic single-tenant product; all of them block F5 in a multi-tenant/SaaS posture and F9.

---

## 2. Repository ground truth

### 2.1 Verified at audit start (read-only commands)

| Item | Verified value | Method |
|---|---|---|
| Worktree path | `.../adr-completion-integration` | `pwd` |
| Branch | `adr-completion-integration` | `git branch --show-current` |
| HEAD | `e6d78ccef7bed3eb82fdb277bebb6c7c7f47edb6` | `git rev-parse HEAD` |
| Report file absent | Confirmed before creation | filesystem test |
| `.env` | Present, **105 bytes** — existence/size only, **never read** | `ls -la` |

### 2.2 Pre-audit Git status (recorded, unchanged by auditor)

- **34 modified tracked files** (no staged changes) and **42 untracked entries**.
- Modified tracked files include: `.env.example`, `.github/workflows/quality.yml`, `README.md`, `docs/DECISIONS.md`, `docs/SECURITY_GUIDELINES.md`, `pyproject.toml`, `src/deep_research/api/main.py`, `src/deep_research/api/research_service.py`, `src/deep_research/control/api.py`, `src/deep_research/core/config.py`, `src/deep_research/core/free_model_guard.py`, `src/deep_research/core/provider_wiring.py`, `src/deep_research/dashboard/app.py`, `src/deep_research/media/remote.py`, `src/deep_research/models/model_gateway.py`, `src/deep_research/persistence/schema.py`, `src/deep_research/persistence/sqlalchemy_repository.py`, `src/deep_research/rag/{index,pg_store,service}.py`, `src/deep_research/runtime/{budget,harness}.py`, `src/deep_research/scale/storage.py`, `src/deep_research/security/{api_tokens,data_safety}.py`, `src/deep_research/tools/{reliability,source_common,web_tools}.py`, `src/deep_research/verification/citation_verification.py`, and 5 test files.
- Untracked entries include: `alembic/versions/0003_tenants_and_rls.py`, `0004_tenant_jobs.py`, `0005_app_role_and_rls.py`, `docs/project/` (whole directory), `scripts/benchmark_pgvector.py`, `scripts/check_dependency_policy.py`, `src/deep_research/models/capabilities.py`, all four new native provider gateways, the whole `src/deep_research/tenancy/` package, and 15 new test files.
- The worktree was already dirty before this audit. **Nothing was cleaned, reset, staged, committed or modified by the auditor.**

### 2.3 Exclusions from first-party analysis

Excluded and recorded: `.mypy_cache` (~155 MB), `.pytest_cache`, `.ruff_cache`, all `__pycache__` directories, `.git`, `data/vector_store/research_memory.json` (runtime data), `docs/images/*.png`, `docs/architecture/master_architecture.png`, `examples/demo-data/data/{chart.png,field_note.pdf}`, and the 703 KB `uv.lock` (third-party dependency lock, inspected only for the PyAV constraint via `pyproject.toml`). No `.venv` exists in the worktree. `docs/*.md`, `internal-docs/` and `examples/` were read only for reconciliation, not as implementation evidence.

---

## 3. Complete directory and module inventory

### 3.1 Quantitative inventory

| Area | Files | Lines | Notes |
|---|---:|---:|---|
| `src/deep_research/**/*.py` | 206 | 38,358 | first-party runtime code |
| `tests/**/*.py` | 188 | 29,765 | 10 integration test files incl. helpers |
| `alembic/versions/*.py` | 5 | — | baseline, RAG chunks, tenants/RLS, jobs, app role/RLS |
| `docs/**/*` | 83 | — | specs, architecture, policies, reports, images |
| `internal-docs/` | 7 | — | status, roadmap, tasks, Trivy evidence JSON |
| `scripts/` | 6 | — | 2 Python utilities, 1 SQL, 2 start scripts, 1 `__pycache__` |
| `.github/workflows/` | 1 | 278 | `quality.yml`; plus `dependabot.yml` |
| `config/`, `deploy/`, `extensions/`, `examples/` | — | — | agent identity, price catalog, OTel collector, Chrome extension, demo data |

### 3.2 First-party package inventory (all under `src/deep_research/`)

| Package | Principal modules | Classification | Notes |
|---|---|---|---|
| `api/` | `main.py` (629), `research_service.py` (1,117), `error_handlers.py` | **Complete** for the 6-route product API | Bearer auth, tenant binding middleware, rate limit, body cap, readiness ping |
| `core/agents/` | 11 agents incl. `planning_agent.py`, `research_agent.py`, `live_research_agent.py`, `report_agent.py` (631) | **Complete** (deterministic + LLM variants) | LLM path gated on OpenRouter key |
| `core/orchestration/` | `master_research_orchestrator.py` (1,351), `parallel.py`, `step_gate.py`, `supervisor.py` | **Complete** | 9-state graph, checkpoints, HITL gates, replanning, supervisor |
| `core/` | `config.py`, `provider_wiring.py`, `free_model_guard.py`, `attachment_context.py` | **Complete** | provider policy and wiring |
| `models/` | `model_gateway.py`, `metered_gateway.py`, `guarded_gateway.py`, `routed_gateway.py`, `provider_recovery.py`, `capabilities.py`, `free_stt_router.py`, `openrouter_catalog.py`, `providers/` (5) | **Complete**; native OpenAI/Anthropic/Gemini **disconnected from main flow** (F-10) | see Section 8 |
| `persistence/` | `schema.py`, `sqlalchemy_repository.py`, `contracts.py`, `factory.py`, `migrations.py`, `pg_store.py`, `pitr.py`, `backup.py`, `rules.py`, `ephemeral.py` | **Complete** for sessions; **RLS context not wired** (F-01) | PostgreSQL-only |
| `rag/` | `index.py` (310), `pg_store.py` (227), `service.py` (177), `chunking.py` (180), `embedders.py`, `hybrid.py`, `backfill.py`, `grounding.py`, `config.py` | **Complete** for exact hybrid retrieval; **no ANN** | legacy `PgVectorIndex` is obsolete/dead |
| `memory/` | `embeddings.py`, `vector_store.py`, `reranker.py`, `factory.py`, `research_memory.py` | **Complete** (long-term memory) | Chroma HNSW here is unrelated to RAG |
| `tenancy/` | `context.py`, `db.py`, `api.py`, `rbac.py`, `models.py`, `jobs.py`, `service.py`, `audit.py`, `oidc.py` | **Partial — unconnected components** | see Section 10 |
| `scale/` | `storage.py`, `queue.py`, `worker.py`, `jobs.py`, `graph.py`, `graphrag.py`, `spanstore.py`, `tracing.py`, `migrate.py`, `config.py` | **Partial** | storage complete; `tenancy/jobs.py` unused; RQ queue optional |
| `media/` | `frames.py`, `transcribe.py`, `pipeline.py`, `remote.py`, `config.py`, `errors.py`, `timecode.py` | **Partial** (optional engines, no persisted job state) | PyAV constraint preserved |
| `tools/` | 25 tools (web, pdf, image, OCR, academic, social, SEC, YouTube, audio, media, MCP adapter, registry, reliability) | **Complete** | registry-based source selection |
| `verification/` | 16 modules (critic, fact_check, citation_verification, grounding_guard, coverage, contradictions, etc.) | **Complete** | H5 fail-closed behavior |
| `assistant/`, `dashboard/`, `control/`, `export/`, `learning/`, `evaluation/`, `observability/`, `runtime/`, `performance/`, `domain/`, `evidence/`, `security/`, `errors/`, `demo/`, `cli.py`, `mcp_server.py` | — | **Mixed**: mostly complete; `learning`/`evaluation` opt-in; `demo` synthetic | no circular import evidence found |

### 3.3 Obsolete / duplicate / disconnected components

- `rag/index.py:167–310` — `PgVectorIndex`/`open_index` perform **runtime DDL** and are explicitly "RETIRED from application entry points"; still public and usable by direct callers (F-13).
- `tenancy/jobs.py`, `tenancy/service.py` (`export_tenant`/`delete_tenant`), `tenancy/audit.py` (`record_audit`), `tenancy/rbac.py` (`check_permission`) — no production callers found (F-03, F-05, F-14).
- `models/capabilities.py` static registry — used only by native gateway `.capabilities()` introspection, not by routing decisions.
- Native provider gateways are constructed by `provider_wiring.py` but unreachable through `ResearchApplication` unless an OpenRouter key is present (F-10).
- `docs/FINAL_VALIDATION_REPORT.md` / `PROJECT_STATUS.md` metrics diverge (F-08).

---

## 4. Architecture diagram (textual map)

```
                         ┌──────────────────────────────┐
   Browser / CLI / MCP  │ FastAPI api/main.py          │
   ─────────────────────▶│ ResearchGuardMiddleware      │
                         │  bearer + tenant binding     │
                         │  + rate limit + body cap     │
                         └───────────┬──────────────────┘
                                     │ POST /research
                         ┌───────────▼──────────────────┐
                         │ api/research_service.py      │
                         │ ResearchApplication.submit   │
                         │  _RunContext (ContextVar)    │
                         └───┬──────┬──────────┬────────┘
                             │      │          │
        ┌────────────────────┘      │          └─────────────────────┐
        ▼                           ▼                                ▼
┌────────────────┐      ┌────────────────────────┐      ┌────────────────────────┐
│ provider_wiring│      │ MasterResearchOrchestrator│   │ rag/service.py         │
│ Guarded/FREE   │◀─────│ plan→research→analysis→  │────▶│ hybrid BM25 + vector   │
│ Metered/Bounded│      │ evaluate→report (+HITL) │      │ (RRF, optional rerank) │
└───────┬────────┘      └───────────┬────────────┘      └───────────┬────────────┘
        │                           │                               │
        ▼                           ▼                               ▼
┌────────────────┐      ┌────────────────────────┐      ┌────────────────────────┐
│ OpenAI / OpenR │      │ persistence/contracts  │      │ rag/pg_store.py        │
│ Anthropic/Gemini│      │ sqlalchemy_repository  │      │ rag/index.py (legacy)  │
│ local / STT    │      │ JSON aggregate/session │      │ adr_rag_doc_chunks     │
└────────────────┘      └───────────┬────────────┘      └───────────┬────────────┘
                                    │                               │
                         ┌──────────▼───────────────────────────────▼────────┐
                         │ PostgreSQL 16 + pgvector (mandatory)             │
                         │ research_sessions, adr_rag_doc_chunks, adr_jobs,  │
                         │ adr_tenants/orgs/users/memberships/audit_logs     │
                         │ RLS policies (0003/0004/0005) — see F-01         │
                         └───────────────────────────────────────────────────┘

  Parallel planes:
  • control/server.py → control/api.py (loopback 127.0.0.1) → RunManager (in-memory) → scale/storage.py (local/S3)
  • dashboard/app.py (Streamlit) → research_service / rag_service() / export / assistant stores
  • tenancy/* (context, rbac, jobs, service, audit, oidc) — largely ORPHANED from the planes above
```

Key call-path observations:

- `api/main.py:493` constructs a single `ResearchApplication`; run-local mutable state is correctly isolated in a `ContextVar` (`research_service.py:110–124`).
- `api/main.py:479` `ScaleSettings().require_database_url()` fails startup without PostgreSQL (`scale/config.py:108–119`).
- `research_service.py:800–831` builds the orchestrator with agents, repository, context builder, supervisor and the report agent's RAG service.
- `master_research_orchestrator.py:1106–1140` checkpoints each phase via `session_repository.save_session()`.
- `rag/service.py:101–121` loads all chunks, computes BM25 in-process, calls `index.vector_search(..., VECTOR_POOL=50)`, fuses with RRF, then optional rerank.
- `rag/pg_store.py:144–166` builds the exact `<=>` query with dimension guard and optional tenant/session/run filters.

---

## 5. Module-by-module implementation assessment

| Module | Status | Evidence (independent code reading) |
|---|---|---|
| FastAPI product app | **Complete** | `api/main.py:486–629`; 6 routes; middleware guards; lifespan DB requirement |
| Application service | **Complete** | `research_service.py:430–1117`; 1,117 lines; per-run context; cache TTL; cost cap; gateways |
| Orchestration | **Complete** | `master_research_orchestrator.py` 1,351 lines; state transitions, resume, adaptive iterations, partial report, runtime failure handling |
| Planning/Research/Analysis/Evaluation/Report agents | **Complete** | `core/agents/*`; deterministic + LLM variants wired in `_build_orchestrator` |
| Verification/H5 | **Complete** | `verification/*`; report agent uses `ClaimVerifier(None)` by design (`research_service.py:805–816`) |
| Provider gateway | **Complete but partially disconnected** | `provider_wiring.py:90–194`; `free_model_guard.py:28–77`; F-10 |
| PostgreSQL persistence | **Complete** | `sqlalchemy_repository.py` 449 lines; pooling, redaction, row-lock/savepoint concurrency; `persistence/factory.py` fails closed |
| Alembic migrations | **Complete** | 5 forward-only revisions; no destructive downgrades; `alembic check` design in `schema.py:96–116` |
| RAG retrieval | **Complete (exact only)** | `rag/service.py`, `rag/pg_store.py`, `rag/hybrid.py`; no ANN |
| Storage/artifacts | **Complete (local/S3)** | `scale/storage.py`; safe key + `resolve()` containment + `.part` rename |
| Media/multimodal | **Partial** | `media/*`; ffmpeg/PyAV/whisper/STT present; no persisted async job path in production |
| Multi-tenancy | **Partial / unconnected** | `tenancy/*`; F-01–F-05, F-14 |
| Dashboard | **Complete** | `dashboard/app.py` 1,669 + `core.py` 1,454; RAG service is non-tenant-aware (F-18) |
| Control API | **Complete** | `control/api.py` 472; loopback-only server; in-memory `RunManager` |
| Observability/metrics | **Complete** | `observability/*`; allowlisted metrics; `/metrics` loopback+token gated |
| Tools/connectors | **Complete** | `tools/registry.py`, 25 tools; registry-driven policy |
| Export | **Complete (optional extras)** | `export/__init__.py` 700 lines; PDF/DOCX/PPTX/JSON/MD/HTML |
| Tests/CI | **Complete with gaps** | 188 test files; 3-version CI matrix + optional-features matrix; see Section 15 |

---

## 6. Critical execution-flow analysis

### 6.1 Request → persistence (verified path)

1. `ResearchGuardMiddleware.__call__` (`api/main.py:391–452`) authorizes the bearer via `api_tokens.authorize` (`security/api_tokens.py:161–193`) and calls `_establish_tenant_context` (`api/main.py:82–108`) when the token has a server-side tenant binding. Membership is resolved by `tenancy/api.py:11–36`.
2. `submit_research` (`api/main.py:589–610`) acquires a concurrency slot and calls `ResearchApplication.submit`.
3. `submit` (`research_service.py:476–582`) resolves prior-work RAG context, builds an orchestrator, runs it inside tracing spans, writes honesty labels, optionally auto-indexes the report, persists final labels and warms the cache.
4. `MasterResearchOrchestrator.start_research` (`master_research_orchestrator.py:196`) drives `planning → researching → analyzing → evaluating → reporting`, checkpointing via `_persist_checkpoint` (line 1106).
5. `_persist_checkpoint` snapshots state and calls `SQLAlchemyResearchRepository.save_session` (`sqlalchemy_repository.py:319`), which uses `SELECT … FOR UPDATE` + savepoint + immutable-history check and writes the JSON payload with `tenant_id` from the ContextVar.
6. `GET /research/{id}` → `ResearchApplication.get` (`research_service.py:674`) validates cache token/cross-tenant cache ownership and reloads from PostgreSQL, applying an ownership check via `session_tenant_id`.

### 6.2 Document → retrieval → agent → report (verified path)

`rag/service.py:88–99` (`index_report`) → `chunk_report` (`rag/chunking.py:130–180`) → embedder (`rag/embedders.py:50–113`) → `open_grounded_index` (`rag/pg_store.py:195–227`) → `PgVectorStore.replace_run` (line 102) → `adr_rag_doc_chunks`. Retrieval: `rag/grounding.py:40–61` → `RagService.search` → BM25 over all chunks + exact vector top-50 + RRF → optional rerank → `Hit` list → `report["retrieved_context"]`. The retrieved chunks are explicitly **advisory**; verification verdicts are unchanged (`rag/grounding.py:1–7, 55–61`).

### 6.3 Flow defects

- **F-02:** steps 3 and 5 of §6.2 use `build_service()` without tenant id in the `research_context`/`auto_index` paths (`research_service.py:492–507, 539–546`).
- **F-01:** no step in §6.1 or §6.2 sets `app.current_tenant` on the connections used by `SQLAlchemyResearchRepository` or `PgVectorStore`.
- **F-04:** `resume_session_id` bypasses the `get()` ownership check (`research_service.py:584–605` → `master_research_orchestrator.py:419–455`).
- **F-09:** `PermissionError` raised by tenant guards is rendered as HTTP 500 by the generic handler (`api/error_handlers.py:112–121`).

---

## 7. Agentic AI architecture assessment

The agentic system is **actually connected**: `ResearchApplication._build_orchestrator` (`research_service.py:742–831`) constructs all five agents and passes them to `MasterResearchOrchestrator`. `agentic` (line 947) is true only for `research_mode="live"` with an OpenRouter key present; otherwise deterministic fallbacks are used, which is honest and documented.

- **State machine:** explicit transition whitelist in `_transition_to` (`master_research_orchestrator.py:989–997`); terminal states blocked.
- **Replanning:** bounded adaptive iterations with reasons and gap records (`_run_adaptive_iterations`, line 357).
- **Tool execution:** `_execute_research_tasks` (line 549) with bounded parallelism and a tool-permission check (`_tool_permitted`, line 522).
- **HITL:** `StepGate`/`GateOutcome` (`core/orchestration/step_gate.py`), `HumanApprovalGate` (`research_service.py:388–427`), and control API approve/reject/retry routes (`control/api.py:237–254`).
- **Failure/recovery:** `_checkpoint_after_runtime_failure`, `_terminate_for_*`, `_write_partial_report` (lines 390–394, 1142–1183).
- **Agent-to-agent:** via `AgentContext` handoffs (`_record_handoff`, line 919) and shared `ResearchState`; no separate message bus.
- **Persistence:** every phase checkpointed to PostgreSQL.
- **Gaps:** workflow state is *not* tenant-owned (F-01/F-04); the LLM gateways for non-OpenRouter providers are not reachable from this path (F-10); agentic mode requires an OpenRouter key even when a native provider key is configured.

**Conclusion:** the agentic layer is real and usable; it is not mock-only. Its tenancy integration is the weak point.

---

## 8. Provider gateway assessment

### 8.1 Implemented

- `ModelGateway` contract with `generate`, `generate_stream`, `embed`, `health_check`, `capabilities`, `transcribe` (`models/model_gateway.py:40–89`).
- Wrappers: `GuardedModelGateway` (policy), `MeteredModelGateway` (token accounting), `BoundedModelGateway` (concurrency), `RoutedModelGateway` (fallback routing), `provider_recovery.py`.
- Native gateways: `openai_gateway.py` (174 lines — chat, SSE streaming, embeddings, retry with 429/5xx backoff, normalized `ModelError`, `ManagedAsyncClient` pooling), `anthropic_gateway.py` (183), `gemini_gateway.py` (186), `openai_compat_gateway.py` (local/Ollama), `openrouter_gateway.py` (197), `free_stt_router.py` (747).
- `FreeModelGuard` (`core/free_model_guard.py:28–77`) rejects unknown/paid models and capability mismatches before any provider call; OpenRouter `:free`/`openrouter/free`/`auto` allowed; local endpoints treated free.
- No live billable call was made by this audit.

### 8.2 Enforcement gaps

- **F-10 (MEDIUM):** `ResearchApplication.agentic` (`research_service.py:947–952`) depends solely on `openrouter_api_key`; native providers are constructed by `provider_wiring.py:90–148` but `build_provider_gateway` is only reached through `_agent_gateway()` which returns `None` when not agentic (lines 954–959). Consequently OpenAI/Anthropic/Gemini adapters are **factory-complete but workflow-disconnected**.
- **F-11 (MEDIUM):** `FreeModelGuard.is_free` returns `True` for *any* model belonging to an allowed paid provider (`free_model_guard.py:53–55`); no per-model allowlist or per-tenant spend limit is enforced in code. `cost_hard_cap_usd` (`research_service.py:626–657`) is a pre-reservation based on configured model prices only. No tenant/provider budget table exists.
- Streaming is implemented in gateways but the main research path uses non-streaming `generate`; no end-to-end streaming API surface.

---

## 9. PostgreSQL and persistence assessment

- **PostgreSQL-only verified:** `normalize_database_url` (`sqlalchemy_repository.py:50–65`) accepts only PostgreSQL schemes; `ScaleSettings.require_database_url` (`scale/config.py:108–119`) fails startup; no `sqlite` string anywhere in `src/` (independent grep). Ruff bans `sqlite3`/`aiosqlite` (`pyproject.toml:125–127`).
- **Connection management:** `SQLAlchemyResearchRepository._build_engine` uses `pool_size=5`, `max_overflow=10`, `pool_timeout=30`, `pool_recycle=1800`, `pool_pre_ping=True`, `connect_timeout=10`, and redacted error messages (`sqlalchemy_repository.py:264–282`).
- **Transactions/concurrency:** `save_session` uses `SELECT … FOR UPDATE`, `begin_nested()` savepoint for PK race, and immutable-history validation (lines 336–355).
- **Schema:** `research_sessions` with composite `saved_at DESC, session_id ASC` index (`persistence/schema.py:28–44`); `adr_rag_doc_chunks` with `VectorType`, PK `(model, chunk_id)`, btree index `(session_id, created_at DESC)` (lines 60–84). **No HNSW/IVFFLAT index.**
- **Migrations:** 0001 baseline, 0002 RAG chunks (guarded pgvector creation, no-op without extension), 0003 tenant tables + tenant_id columns + permissive RLS, 0004 `adr_jobs`, 0005 `adr_app` role + strict RLS. Downgrades are no-ops.
- **Schema drift controls:** `include_core_schema`/`include_rag_schema` (`schema.py:96–116`) intentionally exclude optional tables from `alembic check`.
- **Findings:** F-01 (RLS context not wired), F-04 (resume ownership), F-12 (`list_sessions`/`delete_session` unscoped), F-13 (legacy runtime-DDL index). No unsafe string-built SQL found in the primary RAG repository — all values are bound parameters; vector literals are numeric only (`rag/index.py:161–164`).

---

## 10. Multi-tenant security assessment

### 10.1 What actually exists

- `TenantContext` ContextVar (`tenancy/context.py`), server-side token→tenant binding (`security/api_tokens.py:26–28, 103–136`), API middleware that denies header switching and verifies active membership (`api/main.py:82–108`, `tenancy/api.py:29–36`).
- Tenant tables and RLS policies in migrations 0003/0004/0005; restricted `adr_app` role with `NOBYPASSRLS` (`0005_app_role_and_rls.py:48–61`).
- `tenant_transaction` sets `app.current_tenant` via `set_config(..., true)` and closes connections (`tenancy/db.py:39–59`); used by `tenancy/jobs.py` for all job operations.
- Tenant-aware artifact roots/prefixes (`scale/storage.py:197–213`), tenant-aware `PgVectorStore` filter parameter (`rag/pg_store.py:48–53, 151–153`), tenant-aware export/deletion functions (`tenancy/service.py:48–135`), OIDC scaffolding (`tenancy/oidc.py`), audit insert function (`tenancy/audit.py`).

### 10.2 What is NOT enforced by code

| Finding | Observation |
|---|---|
| **F-01** | `app.current_tenant` is set only by `tenancy/jobs.py`. The main session repository and RAG store never set it; RLS effectiveness depends on the runtime DB role, which the code neither selects nor verifies. |
| **F-02** | `ResearchApplication.submit()`'s prior-work RAG uses `build_service()` (tenant_id unset) → cross-tenant chunk reads; auto-index writes chunks with `tenant_id=NULL`. |
| **F-03** | RBAC functions have **zero production call sites**; membership existence is the only API-level authorization. |
| **F-04** | Resume path has no tenant-owner check. |
| **F-05** | `record_audit` has no production callers; no tenant access audit trail is generated. |
| **F-12** | `list_sessions`/`delete_session` are not tenant-filtered (latent — no production caller found). |
| **F-14** | OIDC is structure-only (no JWKS/signature verification), `export_tenant`/`delete_tenant`/jobs are not exposed through any API. |
| **F-09** | Tenant denials surface as 500, not 403. |

**Do not claim production SaaS security readiness.** The project's own architecture doc (`docs/architecture/MULTI_TENANT_ARCHITECTURE.md:3–5`) correctly states "PARTIALLY IMPLEMENTED" and lists "full tenant wiring into all APIs", "audit log integration", and "app-role RLS enforcement under pooled connections" as remaining. `PROJECT_STATUS.md:10` is accurate in calling it a "foundation".

---

## 11. Full RAG implementation assessment

### 11.1 Verified full path

| Stage | Source | Status |
|---|---|---|
| Report source | orchestrator report agent → `state.metadata["report"]` | wired |
| Ingestion | `rag/service.py:88–99` `index_report`, `rag/backfill.py:48–67` | wired (opt-in `auto_index`/backfill) |
| Chunking | `rag/chunking.py:130–180` — section/sentence windows, claims, sources, citation preservation | wired |
| Embedding | `rag/embedders.py:50–113` — local sentence-transformers or free `:free`/localhost OpenAI-compatible endpoint; L2-normalised | wired, optional extra |
| Persistence | `rag/pg_store.py:102–120` `replace_run`, one transaction, `CAST(:e AS vector)` | wired |
| pgvector schema | `alembic/versions/0002_grounded_rag_chunks.py`, `persistence/schema.py:60–84` | wired |
| Exact search | `rag/pg_store.py:144–166` — `1 - (embedding <=> :e)`, dimension guard, tenant/session/run filters | wired |
| Local exact search | `rag/index.py:55–158` — FAISS `IndexFlatIP`, NumPy matmul, or heapq dot product | wired |
| Hybrid | `rag/hybrid.py:21–51` — Okapi BM25 + RRF(k=60) | wired |
| Reranking | `rag/service.py:22–55` — off by default; lexical or cross-encoder with lexical fallback | wired |
| GraphRAG | `scale/graphrag.py` (276 lines), `scale/graph.py` | present, separate optional subsystem |
| Metadata/tenant filter | `rag/pg_store.py:149–159` | wired when caller supplies tenant_id |
| Evidence association | `Chunk.citations`, `rag/grounding.py:27–37` | wired; advisory only |
| Reranking eval | `tests/unit/test_rag_reranking.py:145–190` | 2-query synthetic micro-eval, no gate |
| Caching | none for retrieval results; bounded in-process session cache only | — |
| ANN/HNSW | **absent** | F-06 |

### 11.2 Backend policy

`rag/pg_store.py:195–227` `open_grounded_index` is the single authoritative policy: `local` uses local index; `pgvector` fails closed when URL/extension/migration are missing; `auto` prefers migration-backed pgvector and reports the reason. This is a genuine, defensible design. `rag/service.py:137–144, 147–168` routes both writer and grounded builders through it — with the important exception of tenant id (F-02).

---

## 12. Detailed F5 readiness assessment (14 questions)

| # | Question | Answer (evidence) |
|---|---|---|
| 1 | What exact vector retrieval capabilities already exist? | Exact cosine `<=>` in `rag/pg_store.py:144–166` (dimensions guard, tenant/session/run filters); exact dot-product local index in `rag/index.py:126–158` (FAISS/NumPy/Python); `LocalVectorStore.search` exact cosine (`memory/vector_store.py:84+`); hybrid BM25+RRF in `rag/service.py:101–121`; optional rerank. All independently verified. |
| 2 | Is pgvector exact search fully integrated? | **Yes** for the main path: `open_grounded_index` → `PgVectorStore`, migration 0002 table, fail-closed strict mode. Tenant filter exists but is not supplied by two callers (F-02). |
| 3 | Is HNSW already implemented anywhere? | **No pgvector HNSW.** The only HNSW string in `src/` is `memory/vector_store.py:130` `{"hnsw:space": "cosine"}` for Chroma long-term memory — a separate subsystem, not report RAG. |
| 4 | Are HNSW migrations/indexes present? | **No.** All five Alembic revisions inspected; no `hnsw`, `ivfflat`, `vector_cosine_ops`, `ef_search` or `ef_construction` in `alembic/` or `src/` (independent grep). |
| 5 | Does the retrieval interface support ANN? | **No.** `ChunkIndex.vector_search(vector, k, run_id)` (`rag/index.py:37–48`) has no mode/parameter object; `RagSettings` (`rag/config.py:19–42`) has no `search_mode`/`hnsw_*` fields. |
| 6 | Are queries tenant-scoped? | **Partially.** `PgVectorStore` supports `tenant_id` and `build_grounded_service` supplies it (report-agent path), but `build_service()` callers in `research_service.py:497, 544` and `dashboard/app.py:250–255` do not. |
| 7 | Are filters applied before or during ANN retrieval? | No ANN exists today. In the exact path, filters are in the SQL `WHERE` clause **before** `ORDER BY … LIMIT` (`rag/pg_store.py:149–163`). HNSW filtered-query semantics are therefore untested and unplanned. |
| 8 | Is there an exact-search fallback? | Exact search is the **only** mode; there is no ANN path to fall back from. The F5 spec's fallback conditions (`PHASE4_F5_IMPLEMENTATION_SPEC.md:65–74`) are unimplemented. |
| 9 | Are recall@k benchmarks implemented? | **No.** `scripts/benchmark_pgvector.py:86–87` prints `recall@k: 1.0` explicitly "by construction"; `performance/benchmark.py` measures latency only; `tests/unit/test_rag_reranking.py:152–187` is a 2-query synthetic metric computation with bounds assertions, not a gate. |
| 10 | Are benchmark datasets representative? | **No.** `benchmark_pgvector.py:25–28, 58–61` uses random Gaussian vectors in a throwaway schema; `benchmark.py:87–91` uses `HashingEmbedder` on templated text. No real report chunks, no multiple embedding dimensions/models, no tenant/session/run filters. |
| 11 | Are latency and recall measurements reproducible? | Latency: **yes** (deterministic harness, median/p95, env metadata in `benchmark.py:223–252`). Recall: **not meaningfully** (no labeled ground truth beyond "exact = itself"). No committed baseline artifact (output is gitignored). |
| 12 | Are concurrent requests and transaction pooling handled safely? | Session repository uses a bounded pool with `pool_pre_ping` and row locks. `PgVectorStore` uses `engine.connect()` per call and `open_grounded_index` may create a fresh engine per service build with no registered disposal — a latent pool-growth risk under repeated service construction (HNSW must not worsen this). |
| 13 | Does HNSW require changes to existing contracts? | **Yes, but backward-compatibly:** add optional fields to `RagSettings`, add an optional mode/params argument to `ChunkIndex.vector_search`, add a migration/index, and define filter strategy. Existing exact callers can keep working unchanged if defaults are preserved. |
| 14 | What regression risks exist for existing RAG functionality? | ANN near-tie reordering could break parity tests; filtered ANN may be slower than exact on small tenant sets; adding `tenant_id` to previously unscoped callers changes result sets (which is the intended fix); index creation on a live table is expensive; `RagService.search` depends on `VECTOR_POOL=50` candidate depth, which ANN top-k semantics may alter. |

### 12.1 Verdict inputs

F5's own spec (`PHASE4_F5_IMPLEMENTATION_SPEC.md:3–10, 28–36, 141–161`) states preparation-only, "PASS WITH LIMITATIONS", exact default, and that tenant-scoped HNSW is not implementable safely without F7. The audit confirms those statements are accurate — but F7 is not complete (Section 10), and the recall evidence required by acceptance criterion (`recall@k ≥ 0.95`) does not exist. Therefore **F5 must not be implemented yet**, but the prerequisites are concrete and localizable.

---

## 13. F6 and F8 readiness summaries

### F6 — NAS adapter: NOT READY (foundation only)
- Present: `ArtifactStore` protocol, `LocalArtifactStore` (atomic `.part`+`replace`, path containment via `resolve()`, 50 MB cap), `S3ArtifactStore` (MinIO/S3, tenant prefix, bounded retries), API save/list/download (`control/api.py:335–388`).
- Missing: `NASArtifactStore`, checksum/integrity verification, NAS-specific retry/locking/health checks, real-mount tests. S3 degrades to local on *any* exception including auth failures (`scale/storage.py:126–155`) — a reliability/semantics concern to address before NAS work.
- No F6 implementation was performed.

### F8 — Multimodal: PARTIAL / NOT READY for completion
- Present: `media/frames.py` (ffmpeg→PyAV fallback, `av>=12.0,<16` preserved at `pyproject.toml:84`), `media/transcribe.py` (faster-whisper + free API STT), `media/pipeline.py`, `media/remote.py` (SSRF/redirect protections, yt-dlp with native downloaders), `tools/ocr.py`, audio/image/video tools.
- Missing: real-engine validation in CI, persisted async media job state machine (the `tenancy/jobs.py` contract exists but is unconnected), retry/dead-letter handling, per-tenant artifact permissions, resource accounting enforcement, citation validation integration.
- No PyAV/media dependency change was made.

---

## 14. API/frontend integration assessment

### 14.1 FastAPI product API (`api/main.py`)

| Route | Auth | Behavior | Gap |
|---|---|---|---|
| `GET /health` | none | liveness 200 | — |
| `GET /ready` | none | real PG ping, 503 on outage | — |
| `GET /version` | none | app metadata | — |
| `GET /metrics` | bearer + loopback + opt-in flag | allowlisted registry | — |
| `POST /research` | bearer (submit scope) | bounded run, 429 on capacity | tenant role not checked (F-03) |
| `GET /research/{id}` | bearer (read scope) | cache+PG read, tenant owner check | denial → 500 (F-09) |

### 14.2 Control API (`control/api.py`, loopback only)

~30 routes: runs CRUD, step approval/rejection/retry, logs + SSE stream, audit tail, masked key store, shares (fragment-token bootstrap), artifacts, clips. Authentication is the shared admin token or `control:admin` scope. **No tenant context is established by this app**; runs live in a process-local `RunManager`. This is consistent with a loopback operator tool, not a SaaS surface.

> **Correction (2026-12-06):** superseded. The control app now installs a tenant context for
> tenant-bound tokens (`_ControlTenantMiddleware`); run routes, artifact saves, approvals and
> audit reads resolve run ownership and return 404 for out-of-tenant run ids. The legacy admin
> token keeps the single-operator model. The finding above is kept as written for history.

### 14.3 Dashboard (`dashboard/app.py`, 1,669 lines)

Streamlit app with research intake, run history, assistant chat, knowledge base, memory, charts, export and scale status. `rag_service()` (`dashboard/app.py:250–255`) calls non-tenant-aware `build_service()`; if the dashboard were exposed to multiple tenants its KB search would be unscoped (F-18).

### 14.4 Disconnected UI/API elements

- Tenancy admin/export/delete/OIDC endpoints: **not exposed** anywhere (F-14).
- `record_audit` not called by API routes — the control API has its own separate `manager.audit` in-memory tail.
- No API surface for recall/benchmark or HNSW mode (expected pre-F5).

---

## 15. Testing and CI quality assessment

- **Coverage breadth:** 188 test files / ~29.8k lines spanning agents, orchestration, API, persistence, RAG, reranking, grounding, providers, storage, media, OCR, tenancy, dependency policy, optional features and CI workflow structure.
- **CI (`quality.yml`):** `validate` matrix Python 3.11/3.12/3.13 with PG16+pgvector service, `ADR_REQUIRE_PG=1`, `alembic upgrade head`, full `pytest`, Ruff, MyPy (both native and `--platform win32`). `dependency-audit` enforces production closure via `pip-audit`. `optional-features` installs all extras on 3.12/3.13 and runs targeted suites. `release-audit` is **manual, `workflow_dispatch` only** and intentionally exits 1 on A-08 High findings (`quality.yml:244–278`).
- **Skip discipline:** `tests/pg_gate.py:12–30` converts skips into failures under `ADR_REQUIRE_PG=1`; live/external tests are explicitly gated (`ADR_LIVE_TESTS`).
- **Weaknesses:**
  - RBAC/IDOR tests exist but only for isolated functions and `ResearchApplication.get()` (`tests/unit/test_f7_api_isolation.py:57–80`); **no test covers resume-scoped IDOR or RBAC enforcement in a route** (F-03/F-04).
  - F7 RLS integration tests exercise `tenancy/jobs.py` and a restricted role in isolation (`tests/integration/test_f7_security.py`, `test_f7_pg_role_isolation.py`); they do **not** exercise the main research-session/RAG path.
  - RAG recall evaluation is a 2-query, non-gated metric computation (`test_rag_reranking.py:145–190`).
  - Numerous `pytest.importorskip` in optional tests silently skip in the default `validate` job; the separate `optional-features` job compensates by design.
  - Historical suite counts disagree: `docs/FINAL_VALIDATION_REPORT.md:13–18` reports 2075 passed/9 skipped; `docs/project/PROJECT_STATUS.md:44` reports 2139 passed/9 skipped (F-08). Neither was re-executed during this audit.
- **Validation actually performed by this audit:** source-level reading only (see Section 20). No test suite was run.

---

## 16. Dependency and operational readiness

- `pyproject.toml`: Python `>=3.11,<3.14`; PostgreSQL/SQLAlchemy/psycopg/alembic are **core** dependencies; 12 optional extras; `av>=12.0,<16` preserved at line 84 with the PyAV 16 rationale.
- Ruff bans `sqlite3`/`aiosqlite`; MyPy strict mode with platform-conditional run in CI.
- Docker: `Dockerfile` and `Dockerfile.distroless` (archived, unsupported), `docker-compose.yml`, `render.yaml`, OTel collector config — present. No Docker build or scan was run by this audit.
- Secrets: `.env` exists (105 bytes) and was **not read**; `.env.example` is a template; `safe_url` and redaction utilities prevent credentials in logs/exceptions (`sqlalchemy_repository.py:152–162`, `observability/redaction.py`).
- A-11: production dependency closure audit in CI; `scripts/check_dependency_policy.py`; A-11 independent re-review claims F1–F4/F6 PASS and F5 (automatic release enforcement) NEEDS MORE EVIDENCE — **confirmed by code**: `release-audit` is manual-only (`quality.yml:244–250, 274–278`).
- A-07: optional-features CI job present; `ADR_REQUIRE_PG=1` preserved; Python 3.13 native-wheel compatibility **still unverified locally** (CI config declares 3.13, but no local interpreter evidence was available).
- A-08: 53 High findings, 0 Critical (2026-12-02 Trivy baseline); release remains blocked — consistent with the task's stated pending limitations.
- **No dependency upgrade, CI change, or Docker change was performed.**

---

## 17. Documentation versus code reconciliation

| Document claim | Code verdict | Notes |
|---|---|---|
| "Core research workflow, PostgreSQL/pgvector persistence (exact retrieval), RAG grounding/citations, media security, auth/secrets, Docker, tests implemented" (`PROJECT_STATUS.md:7`) | **Supported** | Verified across Sections 5–15 |
| "Native OpenAI/Anthropic/Gemini adapters implemented with mocked tests; live unverified" (`PROJECT_STATUS.md:8`) | **Partially supported** | Adapters exist; **not reachable from the main research flow without an OpenRouter key** (F-10) |
| "F7 ... implemented: tenant/org models, RLS with restricted role, RBAC, tenant-aware RAG/storage/jobs, OIDC scaffolding, audit logging, export/deletion" (`PROJECT_STATUS.md:10`) | **Partially supported / overstated** | Components exist but RBAC/audit/jobs/export/delete have no production callers; RLS not wired to main paths (F-01, F-03–F-05, F-14) |
| `MULTI_TENANT_ARCHITECTURE.md:3–5` "PARTIALLY IMPLEMENTED … Remaining: app-role RLS enforcement under pooled connections, full tenant wiring into all APIs, audit log integration" | **Supported** | This doc is accurate and matches code |
| F5 spec "PASS WITH LIMITATIONS" / "No HNSW, no recall harness, F7 dependency" (`PHASE4_F5_IMPLEMENTATION_SPEC.md:3–6, 28–36`) | **Supported** | Independently verified |
| `docs/FINAL_VALIDATION_REPORT.md:42` "recall@k 1.0 (200×32)" | **Supported but non-probative** | True by construction on random vectors; not a representative recall benchmark |
| `docs/FINAL_VALIDATION_REPORT.md:15` "2075 passed / 9 skipped"; `PROJECT_STATUS.md:44` "2139 passed / 9 skipped" | **Outdated/inconsistent metrics** | Both are historical; not re-executed |
| `docs/FINAL_VALIDATION_REPORT.md:35` "MyPy 191 source files"; `PROJECT_STATUS.md:46` "205 source files" | **Inconsistent metrics** | — |
| `A11_A07_FINAL_INDEPENDENT_REREVIEW.md:7` "Main clean at `e6d78cc`" | **Contradicted by orchestrator ground truth** | Orchestrator verified main HEAD `ba974cf…`; documentation is stale |
| `A11_A07_FINAL_INDEPENDENT_REREVIEW.md:19` A11-F5 NEEDS MORE EVIDENCE; automatic release enforcement NOT IMPLEMENTED | **Supported** | `quality.yml:244–278` confirms |
| `docs/architecture/FINAL_SYSTEM_ARCHITECTURE.md:149` "Not implemented: … HNSW/approx retrieval … NAS adapters" | **Supported** | — |
| `docs/architecture/AI_PROVIDER_ARCHITECTURE.md:16–18` native providers "NOT IMPLEMENTED (F1–F3)" | **Outdated** | Native gateway source files now exist and are wired in the factory, though unreachable from the main flow |

No feature was marked complete in this report on the basis of documentation alone.

---

## 18. Findings register (severity and evidence)

Severity legend: BLOCKER / CRITICAL / HIGH / MEDIUM / LOW / INFORMATIONAL.
Verification legend: **IV** = independently verified by source reading; **TE** = supported by existing test evidence (not re-run); **RV** = reported but not independently verified; **NV** = not verified (service/credential unavailable).

| ID | Severity | Module / file / location | Observed vs expected | Impact & remediation | Blocks F5? |
|---|---|---|---|---|---|
| **F-01** | **HIGH** | `tenancy/db.py:39–59`; `persistence/sqlalchemy_repository.py:319–444`; `rag/pg_store.py:102–166`; `alembic/versions/0005_app_role_and_rls.py:83–98` (IV) | Observed: `set_config('app.current_tenant')` used only by `tenancy/jobs.py`; main repo/RAG connections never set it. Expected: every tenant-scoped transaction sets the setting and uses the restricted role. | DB-level tenant isolation is role-dependent: restricted role → zero visible rows; owner role → RLS bypassed. Remediate by adding tenant-scoped connection/session wrappers to the repository and RAG store, and asserting the runtime role is `NOBYPASSRLS`. | **Yes** |
| **F-02** | **CRITICAL** | `api/research_service.py:492–507` and `539–546`; `rag/service.py:129–168`; `rag/pg_store.py:48–53, 144–166` (IV) | Observed: `build_service()` (no tenant_id) used for prior-work retrieval and auto-index. Expected: tenant-aware `build_grounded_service(tenant_id=…)` everywhere. | Cross-tenant chunk leakage into agent context and chunks written with `tenant_id=NULL`. Remediate by passing `_current_tenant_id()` at both sites and adding a regression test. | **Yes** |
| **F-03** | **CRITICAL** | `tenancy/rbac.py:8–33`; no production callers (grep verified); `api/main.py:82–108` (IV) | Observed: RBAC/IDOR helpers defined and unit-tested only; API checks membership but not role. Expected: `research.create`/`research.read` checked per route. | Any active `viewer` can submit research; admin/export actions have no role gate. Remediate by wiring `check_permission(ctx.role, …)` into middleware/routes and adding negative tests. | **Yes** |
| **F-04** | **CRITICAL** | `api/research_service.py:584–605`; `core/orchestration/master_research_orchestrator.py:419–455`; `persistence/sqlalchemy_repository.py:319–355` (IV; negative absent) | Observed: resume loads session by ID, no tenant-owner check; `get()` has one (lines 710–715). Expected: resume applies the same ownership guard. | Cross-tenant session takeover/overwrite. Remediate by reusing `session_tenant_id` guard in `_resume_or_start` and adding a cross-tenant resume test. | **Yes** |
| **F-05** | **HIGH** | `tenancy/audit.py:11–41`; zero production callers (IV) | Observed: audit insert helper never invoked by API/service paths. Expected: tenant data access recorded. | No audit trail for tenant operations; forensics/compliance gap. Remediate by calling `record_audit` from tenant-aware routes. | No (blocks F9) |
| **F-06** | **HIGH** | `rag/config.py:19–42`; `rag/index.py:37–48`; `rag/pg_store.py`; `alembic/versions/*` (IV) | Observed: no ANN mode/config/index/fallback; only Chroma HNSW in unrelated memory store. Expected per F5 spec. | F5 capability absent — this is the planned feature, not a defect. Implement only after prerequisites. | **Yes (scope)** |
| **F-07** | **HIGH** | `scripts/benchmark_pgvector.py:25–28, 58–87`; `performance/benchmark.py:87–136`; `tests/unit/test_rag_reranking.py:145–190` (IV) | Observed: random/synthetic vectors; recall "1.0 by construction"; no labeled dataset; no threshold gate. Expected: recall@k ≥0.95 on representative data. | F5 acceptance criterion is unmeasurable. Remediate with labeled report-chunk dataset, exact ground truth, reproducible recall+latency harness. | **Yes** |
| **F-08** | **MEDIUM** | `docs/FINAL_VALIDATION_REPORT.md:15,35`; `docs/project/PROJECT_STATUS.md:44,46`; `A11_A07_FINAL_INDEPENDENT_REREVIEW.md:7` (IV) | Conflicting suite counts (2075 vs 2139), MyPy file counts (191 vs 205), stale main HEAD claim. | Misleading readiness evidence; reconcile or date-stamp all metrics. | No |
| **F-09** | **MEDIUM** | `api/main.py:410–419`; `api/research_service.py:688–690, 714–715`; `api/error_handlers.py:112–121` (IV) | `PermissionError` from tenant guards rendered as HTTP 500. | Fails closed but wrong semantics/noisy monitoring. Add explicit 403 handler. | No |
| **F-10** | **MEDIUM** | `api/research_service.py:947–959`; `core/provider_wiring.py:90–148` (IV) | Native gateways exist but `agentic` depends only on OpenRouter key. | F1–F3 adapters unreachable in main workflow. Add provider-selection policy and tests using native keys. | No |
| **F-11** | **MEDIUM** | `core/free_model_guard.py:39–56`; `api/research_service.py:626–657` (IV) | Any model of an allowed paid provider passes the guard; no per-model allowlist or tenant budget enforcement. | Spend-policy gap versus `PROVIDER_SELECTION_AND_SPENDING_POLICY.md`. Add per-model allowlist and tenant budget checks. | No |
| **F-12** | **MEDIUM** | `persistence/sqlalchemy_repository.py:414–444` (IV; no production caller found) | `list_sessions`/`delete_session` not tenant-filtered. | Latent cross-tenant enumeration/deletion if exposed. Add tenant predicates or remove public methods. | No |
| **F-13** | **LOW** | `rag/index.py:167–310` (IV) | Retired `PgVectorIndex` still performs runtime DDL and is publicly selectable via `open_index`. | Dead/footgun code; restrict to tests or delete. | No |
| **F-14** | **MEDIUM** | `tenancy/oidc.py`; `tenancy/jobs.py`; `tenancy/service.py:48–135` (IV) | OIDC structure-only, no JWKS/signature verification or callback endpoint; jobs/export/delete not exposed. | SSO/SaaS flows not usable; document accurately. | No (blocks F9) |
| **F-15** | **MEDIUM** | `scale/storage.py:126–155, 197–213` (IV) | S3 failures degrade to local store; no checksum/integrity verification. | Silent store switch; F6 readiness gap. Classify errors, add checksums. | No |
| **F-16** | **INFORMATIONAL** | `pyproject.toml:84`; `quality.yml:244–278`; `pyproject.toml:125–127` (IV) | `av>=12.0,<16` preserved; no SQLite in src; release-audit manual only; A-08 High release blocker intact. | Confirms stated pending limitations. | No |
| **F-17** | **MEDIUM** | `dashboard/app.py:250–255` (IV) | `rag_service()` uses non-tenant-aware `build_service()`. | Dashboard KB search unscoped if multi-tenant exposure occurs. Pass tenant context or keep dashboard loopback-only. | No |
| **F-18** | **LOW** | `rag/pg_store.py:169–183, 195–227` (IV) | `open_grounded_index` may create a new SQLAlchemy engine per service build with no disposal hook. | Latent pool growth under repeated construction; HNSW work must not increase engine creation. Reuse an injected engine. | No |

**Not verified because services/credentials unavailable (NV):** live provider billing behavior, live OIDC IdP verification, real Docker/Trivy rescan, actual PostgreSQL runtime RLS behavior under the deployed role (all evidence here is code + schema/test evidence only).

---

## 19. Technical debt and architectural risks

1. **Component-vs-wiring debt (largest):** F7 modules are well-written in isolation but disconnected from the runtime; this pattern repeats for native providers, jobs, audit, export/delete and OIDC.
2. **Two security assumptions not enforced by code:** "membership ⇒ authorized" (role ignored) and "RLS ⇒ tenant isolation" (setting never applied on main paths).
3. **Retrieval contract rigidity:** `ChunkIndex` has no notion of retrieval mode or parameters; adding ANN will touch every implementation and test double unless defaulted carefully.
4. **Benchmark credibility:** the phrase "recall@k 1.0" in docs and script output can be mistaken for evidence; it is tautological.
5. **Metric drift:** conflicting test/MyPy counts weaken the value of historical evidence.
6. **Legacy runtime-DDL index:** coexistence of `adr_rag_chunks` (legacy) and `adr_rag_doc_chunks` (migration-backed) doubles schema surface.
7. **Process-local state:** control API runs and session cache are in-memory; multi-worker deployment changes behavior (cache coherence has a TTL/token mitigation, but control runs do not).
8. **Pool lifecycle:** multiple independent engines (session repo, tenancy, RAG) with only partial disposal.

---

## 20. Recommended remediation priorities

Ordered; all are prerequisites to F5 implementation or release readiness. **No implementation was performed by this audit.**

1. **P0 — close cross-tenant paths (F-02, F-04):** pass `tenant_id` into both `build_service()` call sites in `research_service.py`; add the `session_tenant_id` ownership check to `_resume_or_start`; add negative tests for both.
2. **P0 — wire tenant context into persistence (F-01):** provide tenant-scoped connection/session helpers used by `SQLAlchemyResearchRepository` and `PgVectorStore`; assert the runtime role is non-bypass-RLS; verify with the existing PG integration harness.
3. **P0 — enforce RBAC (F-03):** call `check_permission` in the research middleware and control routes; add viewer/role-negative tests.
4. **P1 — build credible F5 evidence (F-07):** labeled report-chunk dataset with exact ground truth; recall@k + median/p95 harness; reproducible, committed evidence; threshold gate ≥0.95 before any ANN mode is enabled.
5. **P1 — define ANN contract (F-06):** add opt-in `search_mode`/HNSW settings (default `exact`), extend `ChunkIndex.vector_search` with defaulted parameters, migration for HNSW index after tenant migration, documented fallback and tenant-filtered strategy.
6. **P1 — audit + API semantics (F-05, F-09, F-14):** call `record_audit`, map tenant denials to 403, document OIDC as scaffolding until IdP verification exists.
7. **P2 — reconcile docs (F-08):** single dated source of truth for test/MyPy counts and main HEAD; correct native-provider status.
8. **P2 — provider policy (F-10, F-11):** make native provider selection reachable from `ResearchApplication`, add per-model allowlist and tenant budget enforcement.
9. **P2 — storage/pool hygiene (F-15, F-18):** classify S3 fallback errors, add integrity checks, reuse a single injected engine for RAG.
10. **Release gates (unchanged):** automatic release enforcement is NOT implemented; Python 3.13 native-wheel compatibility needs evidence; A-08 High findings remain release blockers.

---

## 21. F5 readiness verdict

## `READY AFTER PREREQUISITE FIXES`

**Rationale.** Exact pgvector retrieval, hybrid BM25+RRF, fail-closed backend selection and migration-backed schema are real and stable, so the foundation for ANN exists. There is no fundamental architectural redesign required to add HNSW: settings, an optional interface parameter, a forward-only index migration and a benchmark harness are additive and backward-compatible. However F5 **must not be implemented now**: (a) the tenant-isolation prerequisite is not actually enforced on the main data paths (F-01–F-04), (b) the mandatory recall@k evidence does not exist and the dataset is not representative (F-07), and (c) the ANN retrieval contract, fallback path and tenant-filtered index strategy are unspecified in code (F-06). Once P0/P1 items 1–4 are complete and evidenced, F5 can proceed with exact search remaining the default.

This verdict does **not** authorize implementation, migration creation, index creation, configuration changes, or any Git delivery action.

---

## Appendix A — Validation performed and deliberately not performed

**Actually executed (all read-only):**
- `git branch --show-current`, `git rev-parse HEAD`, `git status --short` (pre-audit capture).
- Filesystem existence test for the report path; `ls -la` on worktree root and `docs/project/`.
- `find`/`wc -l` inventories of `src`, `tests`, `alembic`, `scripts`, `config`, `deploy`, `.github`, `docs`, `internal-docs`, `examples`, `extensions`, `data`.
- `grep`/Grep tool searches for HNSW/ANN, SQLite, RBAC call sites, `app.current_tenant`, recall, provider capability usage, skip markers.
- Full source reads of the F5 spec, all RAG modules, API entry/service, persistence schema/repository, tenancy package, migrations 0002/0003/0004/0005, provider wiring/guard/native gateway, storage, control API, error handlers, CI workflow, dependency manifest, and key tests/docs listed throughout.

**Deliberately NOT executed:**
- `pytest` (full or targeted), `ruff`, `mypy`, `alembic upgrade/check`, Docker build/scan, Trivy, pip-audit, `uv sync`.
- Any live provider/embedding API call (billable or otherwise), any live OIDC flow.
- Any database connection, query, migration, schema change, or data modification.
- Any source/test/documentation modification other than creating this single report file.
- Any Git staging, commit, push, PR creation/update, merge, tag, release, or deployment.
- No cleanup/reset of the pre-existing dirty worktree.

## Appendix B — Required final state confirmation

The final structured summary to the orchestrator records: files inspected, module classification, findings with IDs/severities, security/architecture risks, verdict, exact report path, validation performed, and Git status before/after (expecting exactly one added file: `docs/project/FULL_CODEBASE_AUDIT_REPORT.md`), with explicit confirmation that no implementation, migration, dependency change or Git delivery occurred.
