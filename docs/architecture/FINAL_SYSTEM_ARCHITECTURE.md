# ADR Final System Architecture

Baseline `e6d78cc` · Integration branch `adr-completion-integration`. Status: approved-by-evidence (implementation status is separated from future support in §10).

## 1. Architectural principles

1. **Self-hosted first.** The operator owns compute, data, credentials, database, and storage. No mandatory central cloud.
2. **PostgreSQL is the sole authoritative persistence backend.** SQLite and file-backed fallbacks are prohibited (ruff banned-api; `persistence/factory.py` fails closed).
3. **Provider-neutral boundaries.** Model gateways, storage adapters, and persistence contracts are interfaces; concrete providers are injected.
4. **Bounded autonomy.** Explicit 9-state workflow, iteration/tool/token budgets, timeouts, emergency stop, deterministic fallbacks, opt-in human gate.
5. **Fail closed.** Missing configuration or optional dependencies produce explicit errors or reported fallbacks, never silent success.
6. **Honest maturity.** Implemented-and-verified vs. future support is recorded in `CAPABILITY_MATRIX.md`.

## 2. High-level topology

```
CLI / FastAPI / Control API / Streamlit Dashboard
        │
        ▼
ResearchApplication.submit  (api/research_service.py)
        │
        ├── Auth (scoped tokens) + rate limit + body cap
        ├── Project/session boundary + secret detection
        │
        ▼
MasterResearchOrchestrator (9-state graph, checkpoints)
        │
        ├── Planner / Researcher / Analyst / Evaluator / Reporter
        ├── Verification (coverage, critic, grounding, contradictions, charts)
        ├── ExecutionHarness + RuntimeBudgetManager
        ├── SafetySupervisor / StepGate (opt-in)
        │
        ├── Model gateways (guarded, metered, bounded)
        ├── ToolRegistry + source/media tools
        │
        ├── ResearchSessionRepository (PostgreSQL)
        └── Bounded read cache (LRU-targeted)
        │
        ▼
RAG (opt-in): chunking → embeddings → hybrid retrieval → grounded context
Media (opt-in): image/video ingestion → frames/OCR/transcripts → bounded downloads
Storage: PostgreSQL (state) + ArtifactStore (local FS / S3-compatible)
Observability: structlog redaction, optional OTLP metrics (disabled by default)
```

## 3. Multi-agent architecture

- **Orchestrator** (`core/orchestration/master_research_orchestrator.py`): validated state table (`_STATE_TRANSITIONS`), bounded replan loop, checkpoint/recovery, partial-report on failure.
- **Planner** (`core/agents/llm_agents.py:84`, `planning_agent.py`, `deterministic_research_agent.py`): strict JSON + schema; deterministic fallback.
- **Researcher** (`research_agent.py`, `live_research_agent.py:115`): LLM tool-choice loop; deterministic fixed search/fetch + snippet synthesis fallback.
- **Analyst** (`analysis_agent.py`, `live_analysis_agent.py:108`): LLM claims + citation validation; extractive fallback.
- **Evaluator** (`evaluation_agent.py`, `llm_agents.py:220`): COMPLETE/CONTINUE/FAILED JSON; deterministic fallback.
- **Reporter** (`report_agent.py:81`): template-driven with advisory verifiers; deterministic by construction.
- **Supervisor / StepGate** (`orchestration/supervisor.py:83`, `control/runtime.py:360`): risk-classified approval, limit assertions, fail-closed when no decision (opt-in).

Advisory verification (coverage, critic, grounding, contradictions, source credibility/dedup) never rewrites evidence.

## 4. AI provider abstraction

### 4.1 Contracts
- `ModelGateway` (`models/model_gateway.py:12-69`): `ModelRequest`/`ModelResponse`, `generate`, `health_check`, optional `transcribe` (fails closed).
- Wrappers: `GuardedModelGateway` (free-model policy + capability check), `MeteredModelGateway` (real usage reporting, conservative fallback), `BoundedModelGateway` (concurrency caps), `RoutedModelGateway` (ordered routes, transient-only fallback).
- HTTP: `ManagedAsyncClient` (`models/http_client.py`) with per-instance pooling and injected-client safety.

### 4.2 Current implementations
- **Chat/vision generation:** OpenRouter free (`:free`) models only (`provider_wiring.py:140-171`, `free_model_guard.py:39-45`). Auto-discovery, ranking, probing, persistent cache, bounded retries (`providers/openrouter_gateway.py`).
- **Free STT:** NVIDIA parakeet + HuggingFace whisper, registry-locked, quota fail-closed (`free_stt_router.py`).
- **RAG embeddings:** local sentence-transformers, OpenAI-compatible (OpenRouter `:free` or localhost), dependency-free hashing fallback (`rag/embedders.py`, `memory/embeddings.py`).
- **Media STT:** local faster-whisper or free/local API (`media/transcribe.py`).

### 4.3 Future support (not implemented)
- Direct OpenAI / Anthropic / Google Gemini adapters.
- Local chat providers (Ollama / llama.cpp / LM Studio) for generation — embeddings/STT local endpoints already supported.
- Paid API usage (by policy, free-only; paid would require explicit product decision).
- Subscription/application integrations (ChatGPT Plus, Claude Pro, etc.) — **not supported**; a subscription does not imply API access. No scraping of private sessions.

### 4.4 Abstraction contract for future providers
New providers must implement `ModelGateway`, pass the free-model guard (or be explicitly allow-listed by an operator decision), report usage to the meter, and be wired through `provider_wiring.build_provider_gateway`. Provider-specific SDKs are optional dependencies.

## 5. Database abstraction

### 5.1 Policy
- PostgreSQL is the sole persistent backend (`persistence/factory.py` fails closed without `ADR_DATABASE_URL`).
- Forward-only Alembic migrations (`alembic/versions/0001_baseline.py`, `0002_grounded_rag_chunks.py`), additive, never drop data.
- Real-PostgreSQL integration tests in isolated schemas (`tests/conftest.py`, `tests/pg_gate.py`).

### 5.2 Components
- `ResearchSessionRepository` contract; SQLAlchemy + psycopg implementation (`persistence/sqlalchemy_repository.py`, `persistence/pg_store.py`).
- Schema metadata versioning (`persistence/schema.py`, `persistence/migrations.py`).
- Backup/PITR (`persistence/backup.py`, `persistence/pitr.py`).
- RAG grounded store (`rag/pg_store.py`) — migration-backed, no runtime DDL, exact cosine search.

### 5.3 Configuration
- `ADR_DATABASE_URL` (app), `ADR_TEST_DATABASE_URL` (tests), `ADR_REQUIRE_PG=1` in CI.
- Remote PostgreSQL is supported by URL; no separate adapter needed.

## 6. File/object storage abstraction

### 6.1 Contract
- `ArtifactStore` protocol (`scale/storage.py:31-40`): `put`, `get`, `list` with safe keys.

### 6.2 Implementations
- `LocalArtifactStore` (local filesystem; can target a mounted drive/NAS path).
- `S3ArtifactStore` (boto3; `endpoint_url` supports MinIO and other S3-compatible stores; path-style addressing).

### 6.3 Selection
- `build_artifact_store(scale)` (`scale/storage.py:181-188`) selects S3 when `ADR_S3_BUCKET` is set and boto3 is installed; otherwise local. Failures are reported, not silent.

### 6.4 Future support
- Dedicated NAS adapter and explicit external-drive management are not implemented; operators use local FS paths. MinIO/S3 are supported via the S3 adapter.

## 7. Security architecture

- **Authentication/authorization:** scoped bearer tokens (`security/api_tokens.py`), constant-time comparison, fail-closed 503 when unconfigured, scoped route requirements (`api/main.py:361-381`).
- **Input validation:** Pydantic strict schemas, `extra="forbid"`, `hide_input_in_errors=True`; shared secret detector at API and persistence boundaries (`security/data_safety.py`).
- **Secret protection:** redaction in logs/structlog, secret-like metadata rejection with location-only diagnostics, `.env` gitignored.
- **API security:** 32 MB body cap, opt-in per-client rate limiting, loopback binds by default, forwarded-header handling.
- **SSRF:** DNS resolution + global-IP validation + connected-peer check, hop-by-hop redirect validation, bounded downloads (`tools/web_tools.py:158-223`, `media/remote.py:33-217`).
- **Prompt injection:** untrusted-content framing in 7 prompts with hardened delimiter escape.
- **Media security:** size/pixel/MIME caps, decompression-bomb guards, no fabricated provenance.
- **Container:** digest-pinned base, non-root uid 10001, `cap_drop: [ALL]`, healthcheck.
- **Dependencies:** lockfile-frozen installs, advisory pip-audit, Trivy/Docker Scout evidence, severity policy (A-11).

## 8. Installation strategy

- **Docker Compose:** `docker-compose.yml` + `Dockerfile` (digest-pinned trixie). Requires `ADR_PG_PASSWORD`, `ADR_MINIO_PASSWORD`, `ADR_NEO4J_PASSWORD` (documented placeholders in `.env.example`).
- **Native:** Python 3.11–3.13, `uv sync`, PostgreSQL + pgvector, optional extras.
- **Configuration:** `.env`/environment variables; `DEEP_RESEARCH_DISABLE_DOTENV` hermetic mode for tests.
- **Migrations:** `alembic upgrade head` (CI runs this against PG).
- **Upgrades:** forward-only migrations, additive schema, no data loss.

## 9. Security/quality decisions (A-07..A-11)

- **A-07 CI optional feature coverage:** CI installs `--extra test --extra dashboard` only; RAG/media/ocr/memory/s3 extras are not installed, so those tests skip. Gap: add coverage (see gap plan).
- **A-08 Docker security:** 53 High Trivy findings in OS base packages, no safe fix; documented in `SECURITY_SCAN_SUMMARY.md` / `SECURITY_RISK_ACCEPTANCE.md`. No blind mass upgrades.
- **A-09 MyPy altair:** `altair` not in ignore-missing-imports overrides; succeeds only when dashboard extra installed. Targeted fix candidate.
- **A-10 pgvector:** exact search remains the default; optional partial HNSW index/migration (Alembic 0007) is verified on real PostgreSQL under FV-04, with benchmark evidence; approximate behaviour is opt-in.
- **A-11 Dependency security:** severity-based policy to be documented and enforced; critical/qualifying High release-blocking; time-limited exceptions.
- **PR #29:** unmerged; `av>=12.0,<16` preserved.

## 10. Implementation status vs. future support

Implemented & verified: core workflow, PostgreSQL persistence, pgvector exact search, RAG hybrid/grounding/citations, chunking, media security/SSRF, auth, secrets, Docker, CI PG integration, tests/lint (with extras).

Implemented but needs validation: embeddings weights/API, OCR engines, video frames/transcripts, MinIO/S3 live, native install, dashboard charts rendering, MyPy altair edge.

Partially implemented: human gate default-off, export PDF/DOCX/PPTX in CI, RAG/media CI coverage, dependency audit blocking, tenant/project isolation, routed gateway wiring, adaptive iterations.

Not implemented: local chat providers, direct OpenAI/Anthropic/Gemini, paid API usage, subscription integrations, IVFFLAT, NAS/external-drive dedicated adapters. Optional HNSW/approx retrieval is implemented under FV-04/06/07 with exact search retained as the default.

Blocked by environment/provider: live OpenRouter/vision/STT calls, Streamlit run, PDF/DOCX/PPTX export execution, OCR engine tests, video backend tests.
