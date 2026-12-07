# ADR Capability Matrix

Baseline: `main` @ `e6d78cc` · Integration branch: `adr-completion-integration` (worktree `.worktrees/adr-completion-integration`, dirty with prior integrated work).  
Assessment date: 2026-12-01. Evidence is source-first; documentation claims are treated as claims until verified.

Classification legend:
1. **IMPLEMENTED AND VERIFIED** — source present and exercised by passing tests/gates.
2. **IMPLEMENTED BUT NEEDS VALIDATION** — source present; real weights/services/network not exercised.
3. **PARTIALLY IMPLEMENTED** — exists but incomplete, unwired, or optional-only.
4. **NOT IMPLEMENTED** — no source.
5. **BLOCKED BY ENVIRONMENT OR PROVIDER** — cannot be exercised in this environment.

## A. Core research

| Capability | Classification | Evidence / paths |
|---|---|---|
| Planning agent | IMPLEMENTED AND VERIFIED | `src/deep_research/core/agents/planning_agent.py`, `llm_agents.py:84`, `deterministic_research_agent.py`; tests `test_autonomous_planner.py`, `test_deterministic_research_agent.py`, `test_agentic_agents.py` |
| Research agent (deterministic + live) | IMPLEMENTED AND VERIFIED | `research_agent.py`, `live_research_agent.py:115` (LLM tool-choice loop; fallback fixed search/fetch); tests `test_live_research.py`, `test_live_search_reliability.py` |
| Analysis agent | IMPLEMENTED AND VERIFIED | `analysis_agent.py`, `live_analysis_agent.py:108`; tests `test_live_analysis_agent.py` |
| Evaluation agent | IMPLEMENTED AND VERIFIED | `evaluation_agent.py`, `llm_agents.py:220`; tests `test_quality_evaluation.py` |
| Report generation | IMPLEMENTED AND VERIFIED | `core/agents/report_agent.py:81`, `verification/charts.py`; tests `test_report_charts.py`, `test_h5_claim_verification.py` |
| Orchestration & workflow state | IMPLEMENTED AND VERIFIED | `core/orchestration/master_research_orchestrator.py` (9-state table `:129-141`, `_transition_to :989`); checkpoint resume `:396-443`; tests `test_orchestrator.py`, `test_phase7_final_integration.py` |
| Execution harness (retry/timeout/budget/emergency stop) | IMPLEMENTED AND VERIFIED | `runtime/harness.py`, `runtime/contracts.py`, `runtime/budget.py`; tests `test_runtime_reliability.py` |
| Human approval gate / safety supervisor | PARTIALLY IMPLEMENTED | Implemented but opt-in by default (`research_service.py:463-485`, `supervisor.py:35-44`); tests `test_engineering_architecture.py` |

## B. RAG

| Capability | Classification | Evidence / paths |
|---|---|---|
| PostgreSQL + pgvector (exact cosine) | IMPLEMENTED AND VERIFIED | `rag/pg_store.py:80-84,137-156` (`<=>`), migration `alembic/versions/0002_grounded_rag_chunks.py`; CI PG16+pgvector `quality.yml:27-85`; `tests/integration/test_rag_grounding_migration.py:127-171` |
| Approximate/HNSW/IVFFLAT retrieval | PARTIAL (FV-04/06/07) | Exact cosine search remains the default; an optional partial HNSW index (Alembic 0007, 256-dimension rows) is verified on real PostgreSQL, with deterministic and real-world benchmark evidence in `docs/benchmarks/`. No IVFFLAT; Chroma HNSW in the memory extra is a separate path. |
| Document ingestion | IMPLEMENTED AND VERIFIED | `tools/document_tool.py`, `tools/pdf_tool.py`, `tools/web_page_tool.py`; tests `test_document_tool.py`, `test_pdf_tool.py` |
| Chunking + provenance | IMPLEMENTED AND VERIFIED | `rag/chunking.py:19-180`; tests `test_rag.py:65-91,383-403` |
| Embeddings (local ST / free API / hashing) | IMPLEMENTED BUT NEEDS VALIDATION | `rag/embedders.py:50-152`, `memory/embeddings.py:47-113`; real weights/API not exercised in CI (extras not installed) |
| Vector retrieval (hybrid BM25 + RRF) | IMPLEMENTED AND VERIFIED | `rag/hybrid.py:15-46`, `rag/service.py:19,101-121`; tests `test_rag.py`, `test_rag_reranking.py` |
| Grounding & citations | IMPLEMENTED AND VERIFIED | `rag/grounding.py:17-68`, wired `research_service.py:119-130,789`, `report_agent.py:20-29`; tests `test_rag_grounding.py:61-213` |
| Evidence coverage | IMPLEMENTED AND VERIFIED | `verification/coverage.py:218-357`; advisory, non-blocking; tests `test_evidence_coverage.py` (25) |
| Retrieval accuracy/performance | IMPLEMENTED BUT NEEDS VALIDATION | Offline benchmarks `performance/benchmark.py`, `test_performance_benchmark.py`; no production load test |

## C. Image and video

| Capability | Classification | Evidence / paths |
|---|---|---|
| Image ingestion & understanding | IMPLEMENTED AND VERIFIED (vision BLOCKED BY ENVIRONMENT/PROVIDER) | `tools/image_tool.py:26-164`, `tools/media.py:17-42`; tests `test_multimodal_tools.py:166-267` |
| Video processing | IMPLEMENTED BUT NEEDS VALIDATION | `media/pipeline.py:27-177`, `media/frames.py:18-122`; real ffmpeg/PyAV skipped in CI |
| Frame extraction | IMPLEMENTED BUT NEEDS VALIDATION | `media/frames.py:32-107`; real backend test skipped when binary absent (`test_media.py:382-383`) |
| OCR | IMPLEMENTED BUT NEEDS VALIDATION | `tools/ocr.py:38-129`; engine-dependent tests skipped without OCR engine (`test_ocr.py:56,69,82`) |
| Transcript/caption extraction | IMPLEMENTED AND VERIFIED (mocks); real Whisper BLOCKED BY ENVIRONMENT | `media/remote.py:96-186`, `media/transcribe.py:49-118`, `tools/youtube_tool.py:75-250`, `tools/audio_transcription_tool.py:180-552`; tests `test_media_fixes.py`, `test_youtube_tool.py` |
| Media security & bounded downloads | IMPLEMENTED AND VERIFIED | `media/remote.py:33-217`, `tools/web_tools.py:158-223`, `tools/media_tool.py:29-129`; tests `test_media_fixes.py:93-284`, `test_audit_fixes.py:294` |

## D. Dashboards and reporting

| Capability | Classification | Evidence / paths |
|---|---|---|
| Dashboard functionality | IMPLEMENTED AND VERIFIED (code-level); BLOCKED BY ENVIRONMENT to run | `dashboard/core.py:72-741`, `dashboard/app.py:50-1516` (8 pages); streamlit installed locally but no browser run verified |
| Charts & analytics | IMPLEMENTED BUT NEEDS VALIDATION | `verification/charts.py:29-89`, `export/__init__.py:71-155`, `app.py:940-975`; altair/pandas present locally but not exercised in tests |
| Report generation | IMPLEMENTED AND VERIFIED | `report_agent.py`, `dashboard/core.py:413-433,1269-1305`; tests `test_dashboard_charts.py:43,59,93` |
| Export functionality | PARTIALLY IMPLEMENTED | JSON/MD/HTML verified (`export/__init__.py:396-423`, `test_export.py:111-118`); PDF/DOCX/PPTX blocked by missing extras in CI (`test_export.py:28-51,97,134`) |

## E. AI provider architecture

| Capability | Classification | Evidence / paths |
|---|---|---|
| Local models (chat generation) | NOT IMPLEMENTED | No local chat gateway. Local OpenAI-compatible endpoints used only for RAG embeddings (`rag/embedders.py:5-70`, `rag/config.py:21-25`) and STT (`media/transcribe.py:40-46`). |
| Ollama / llama.cpp / LM Studio (chat) | NOT IMPLEMENTED | No settings fields or adapters for chat base URL (`core/config.py:72-92`). |
| Other local inference endpoints (chat) | NOT IMPLEMENTED | Same. |
| OpenAI API (direct) | NOT IMPLEMENTED | No SDK/adapter/settings. `docs/policies/MODEL_POLICY.md:9,15-17` claims are aspirational (doc admits no SDK at L38-41). |
| Anthropic API | NOT IMPLEMENTED | No SDK/adapter/settings. |
| Google Gemini API | NOT IMPLEMENTED | No SDK/adapter/settings. |
| OpenRouter | IMPLEMENTED AND VERIFIED (unit-level; live BLOCKED BY ENVIRONMENT) | `models/providers/openrouter_gateway.py:21-197`, `models/openrouter_catalog.py:97-486`, `core/provider_wiring.py:61-174`; tests with `httpx.MockTransport`; no API key set here |
| Free-tier / paid API usage | NOT IMPLEMENTED (by policy) | Free-model guard (`models/free_model_guard.py:1-5,39-45`) forbids paid. Paid usage not supported. |
| Subscription/app integrations (ChatGPT Plus, Claude Pro, etc.) | NOT IMPLEMENTED | No subscription connectors. Documented as unsupported. Only Reddit app-only OAuth for a public source tool (`docs/LIVE_MODE.md:148`), not an LLM provider. |
| Routed multi-provider gateway (transient fallback) | PARTIALLY IMPLEMENTED | `models/routed_gateway.py:29-185` exists but is used only in tests, not production wiring (`research_service.py:949-969` uses single OpenRouter gateway). |

## F. Database and storage

| Capability | Classification | Evidence / paths |
|---|---|---|
| Local PostgreSQL | IMPLEMENTED AND VERIFIED | `persistence/pg_store.py`, `persistence/sqlalchemy_repository.py`, `persistence/factory.py`; tests `test_postgres_persistence.py` |
| Existing remote PostgreSQL | IMPLEMENTED AND VERIFIED | `ADR_DATABASE_URL` config-driven; `normalize_database_url`; `scale/config.py` secret handling |
| pgvector extension | IMPLEMENTED AND VERIFIED | Migration `0002_grounded_rag_chunks.py:43-81`; CI `CREATE EXTENSION vector` check `quality.yml:64-81` |
| Local filesystem | IMPLEMENTED AND VERIFIED | `scale/storage.py:41-84` (`LocalArtifactStore`) |
| External drives / NAS | NOT IMPLEMENTED | No dedicated adapter; local FS path may point at a mounted drive (operator-managed). Deferred. |
| MinIO | IMPLEMENTED BUT NEEDS VALIDATION | `scale/storage.py:86-179` (`S3ArtifactStore` with `endpoint_url`); no MinIO service in this environment |
| Amazon S3 | IMPLEMENTED BUT NEEDS VALIDATION | Same adapter (boto3 optional extra); no live S3 configured here (`ADR_TEST_S3_*` unset) |
| Other S3-compatible storage | IMPLEMENTED BUT NEEDS VALIDATION | Same adapter |
| SQLite | NOT IMPLEMENTED (prohibited) | Banned via ruff `TID251` banned-api and `sqlite3`/`aiosqlite` import ban in `pyproject.toml` |

## G. Deployment

| Capability | Classification | Evidence / paths |
|---|---|---|
| Docker Compose | IMPLEMENTED AND VERIFIED | `docker-compose.yml`, `Dockerfile` (digest-pinned trixie base, non-root uid 10001); docs `DEPLOYMENT.md` |
| Native installation | IMPLEMENTED BUT NEEDS VALIDATION | `docs/SETUP_WINDOWS.md`, `pyproject.toml`; not executed in this session |
| Environment configuration | IMPLEMENTED AND VERIFIED | `.env.example`, `core/config.py`, `scale/config.py`; keys present (values not printed) |
| Secrets management | IMPLEMENTED AND VERIFIED | `security/data_safety.py`, `observability/redaction.py`, `control/secrets_store.py`; tests `test_secret_metadata_detection.py` |
| Installation & upgrade documentation | IMPLEMENTED AND VERIFIED | `docs/DEPLOYMENT.md`, `docs/MIGRATIONS.md`, `docs/SETUP_WINDOWS.md` |

## H. Security

| Capability | Classification | Evidence / paths |
|---|---|---|
| Authentication | IMPLEMENTED AND VERIFIED | `security/api_tokens.py` (constant-time scoped tokens), `api/main.py:54-83`; tests `test_api_scoped_tokens.py` |
| Authorization | IMPLEMENTED AND VERIFIED | Scoped tokens (`submit`/`control`/`read`); `api/main.py:361-381` |
| Tenant & project isolation | PARTIALLY IMPLEMENTED | Runs are session-scoped; no multi-tenant project model or per-project data partitioning. Scoped auth gates access but no tenant boundary beyond session id. |
| Secret protection | IMPLEMENTED AND VERIFIED | `security/data_safety.py` (shared detector, redacted paths), `observability/redaction.py`; tests `test_secret_metadata_detection.py`, `test_audit_fixes.py` |
| Input validation | IMPLEMENTED AND VERIFIED | Pydantic `extra="forbid"`, `hide_input_in_errors=True` (`research_service.py:317`); secret detection at API + persistence |
| API security | IMPLEMENTED AND VERIFIED | 32 MB body cap, rate limiter (opt-in default 0), fail-closed 503 auth, loopback binds; `api/main.py:194-381` |
| RAG prompt-injection protections | IMPLEMENTED AND VERIFIED | Preamble + `<untrusted_content>` framing in 7 prompts; closing-tag escape hardened (audit A-05 closed); `core/agents/llm_support.py` |
| Media SSRF protection | IMPLEMENTED AND VERIFIED | `tools/web_tools.py:158-223` (DNS + global-IP + peer check); tests `test_engineering_ssrf_docs.py`, `test_media_fixes.py` |
| Dependency vulnerabilities | PARTIALLY IMPLEMENTED | pip-audit 0 in locked deps (audit 2026-11-25); Trivy 53 High in OS base, no safe fix; dependency-audit CI job advisory/non-blocking (A-11 gap) |
| Docker security | IMPLEMENTED AND VERIFIED | Digest-pinned base, non-root uid 10001, `cap_drop: [ALL]`, healthcheck; docs `SECURITY_SCAN_SUMMARY.md` |
| Database & storage access controls | IMPLEMENTED AND VERIFIED | SQLAlchemy engine, isolated schemas in tests, secrets via `ScaleSettings.secret()` |

## I. Quality

| Capability | Classification | Evidence / paths |
|---|---|---|
| Pytest | IMPLEMENTED AND VERIFIED | 2031 tests collected; `tests/` (unit + integration) |
| Ruff | IMPLEMENTED AND VERIFIED | `ruff check src tests` clean (audit); `pyproject.toml` ruff config |
| MyPy | IMPLEMENTED BUT NEEDS VALIDATION | `mypy src` success (190 files) locally with all extras installed; `altair` not in ignore-missing-imports overrides → import-not-found in environments without dashboard extra (A-09) |
| PostgreSQL integration tests | IMPLEMENTED AND VERIFIED (when DB available) | `tests/conftest.py:20-31`, `tests/pg_gate.py`; `ADR_TEST_DATABASE_URL` present here (pgvector 0.8.7) |
| CI coverage | PARTIALLY IMPLEMENTED | `quality.yml` installs only `--extra test --extra dashboard`; RAG/media/ocr/memory/s3 extras not installed → optional features skipped in CI (A-07) |
| Dependency auditing | PARTIALLY IMPLEMENTED | `dependency-audit` job advisory/non-blocking (`quality.yml:93-114`); no severity-based blocking gate (A-11) |

## Summary counts

- IMPLEMENTED AND VERIFIED: core workflow, PostgreSQL persistence, pgvector exact search, RAG hybrid/grounding/citations, chunking, media security, SSRF, auth, secrets, Docker, CI PG integration, tests/lint (with extras).
- IMPLEMENTED BUT NEEDS VALIDATION: embeddings weights/API, OCR engines, video frames/transcripts, MinIO/S3 live, native install, dashboard charts rendering, MyPy altair edge.
- PARTIALLY IMPLEMENTED: human gate/supervisor default-off, export PDF/DOCX/PPTX in CI, RAG/media CI coverage, dependency audit blocking, tenant/project isolation, routed gateway wiring, adaptive iterations (opt-in).
- NOT IMPLEMENTED: local chat providers, direct OpenAI/Anthropic/Gemini, paid API usage, subscription integrations, NAS dedicated adapter, external drives dedicated adapter. Optional HNSW/approx retrieval is implemented under FV-04/06/07 with exact search retained as the default.
- BLOCKED BY ENVIRONMENT OR PROVIDER: live OpenRouter/vision/STT calls (no keys), Streamlit app run, PDF/DOCX/PPTX export execution, OCR engine tests, video backend tests.
