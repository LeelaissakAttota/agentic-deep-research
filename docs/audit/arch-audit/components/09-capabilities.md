# Capability areas (from t302u) — code-level status

Scope: box copy, not laptop (wt primary). Static only.

| Capability | Implementing modules | What it does / wiring | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Multi-agent orchestration | see component 3 | 5 roles + supervisor + bounded parallel tasks; LLM only in live+OpenRouter | EXISTS (deterministic default) | YES | 9 files | VERIFIED |
| Advanced RAG | see component 4 | BM25+vector RRF + reranker; advisory only, off by default; no ANN | PARTIAL | opt-in | 11 files | VERIFIED |
| Knowledge graph | `scale/graph.py` (199), `scale/graphrag.py` (221), Neo4j via `graph` extra | KG built from report claims/sources/entities; used by follow-up chat + KB page | EXISTS (optional, untenanted) | chat/KB only | 3 files | VERIFIED |
| Evidence & citation intelligence | see component 5 | 16-module verification pipeline in report agent | EXISTS-COMPLETE (advisory) | YES | 17 files | VERIFIED |
| Multimodal: PDF | `tools/pdf_tool.py` (270, `pypdf` core dep) | registered tool; used by live research agent and attachments | EXISTS-COMPLETE | YES | 3 | VERIFIED |
| Multimodal: OCR | `tools/ocr.py` (104; rapidocr → pytesseract → fallback), `ocr` extra | used by `image_tool`, `pdf_tool` (scanned pages) | EXISTS (optional) | YES | `test_ocr.py` | VERIFIED |
| Multimodal: image | `tools/image_tool.py`, `tools/commons_image_tool.py` | attachments + Wikimedia Commons | EXISTS | YES | 2 | VERIFIED |
| Multimodal: audio | `tools/audio_transcription_tool.py` (446), `models/free_stt_router.py` (595) | free STT provider routing | EXISTS | YES | 2 | VERIFIED |
| Multimodal: video | `media/pipeline.py` (159), `media/remote.py` (263), `media/frames.py`, `media/transcribe.py`, `tools/media_tool.py`, `tools/youtube_tool.py`; `media` extra (`faster-whisper`, `yt-dlp`, `av>=12.0,<16`) | transcript + keyframe captions → timestamped segments | EXISTS (optional) | YES | 4 media files | VERIFIED |
| AI providers | `models/providers/openrouter_gateway.py` (main), plus wt-only `anthropic_gateway.py`, `gemini_gateway.py`, `openai_gateway.py`, `openai_compat_gateway.py`, `models/capabilities.py`; `core/provider_wiring.py:58-62`; `guarded_gateway`, `metered_gateway`, `provider_recovery`, `openrouter_catalog` (423) | native gateways wired in `provider_wiring` but agentic mode requires OpenRouter (F-10) | PARTIAL | partly | 6 files (`test_native_providers.py`…) | VERIFIED |
| Provider router | `models/routed_gateway.py` (166) | bounded routing/fallback | ORPHANED (0 src importers; 4 tests) | NO | 4 | VERIFIED |
| API integrations (sources) | `tools/web_tools.py` (638), `academic_tool`, `reddit_tool`, `hackernews_tool`, `bluesky_tool`, `stackexchange_tool`, `sec_connector`, `web_page_tool`, `youtube_tool`; `tools/registry.py`, `tools/selector.py`, `tools/reliability.py` | live mode only (`enabled_source_tools` empty offline) | EXISTS | YES (live) | many | VERIFIED |
| MCP | `mcp_server.py` (server, entry point), `tools/mcp_adapter.py` (49) | adapter has 0 src importers | server EXISTS; adapter ORPHANED | partly | 1 each | VERIFIED |
| NAS / storage | `scale/storage.py` (S3/MinIO or local folder for exports); F6 NAS adapter only in `docs/project/PHASE4_F6_IMPLEMENTATION_SPEC.md` | no NAS/SMB/NFS code (`rg -i 'nas\b|smb|nfs'` = 0 in src) | NAS MISSING; artifact store EXISTS | — | 2 | VERIFIED |
| Research memory | `memory/research_memory.py`, `memory/vector_store.py` (Chroma or local JSON), `memory/factory.py`; `learning/` (lessons, reflection, identity, loop; PG aux store) | semantic memory feeds `context/context_builder.py`; learning lessons fed into planner | EXISTS (untenanted, S-08) | YES | 7 files | VERIFIED |
| Research automation: background | `scale/queue.py` (rq), `scale/worker.py` (entry `deep-research-worker`, `with_scheduler=False` `:36`), `scale/jobs.py`; `tenancy/jobs.py` (227, orphaned) | queue used by control service (opt-in `queue` extra) | PARTIAL | opt-in | 2 | VERIFIED |
| Research automation: scheduled / continuous monitoring | — | **no scheduler, cron, recurring or watch code** (`rg -i 'cron|schedul|recurring'` only finds retry text) | MISSING | — | — | VERIFIED |
| Monitoring | `observability/logging.py` (structlog), `observability/metrics.py`, `observability/redaction.py`, `/health`, `/ready`, `/metrics` (loopback + token, `api/main.py:505-579`), `scale/tracing.py` (OTLP http, `tracing` extra), `scale/spanstore.py` (local trace timeline in PG aux store) | wired | EXISTS | YES | 9 files | VERIFIED |
| Cost management | `runtime/cost.py` (price catalog "versioned but empty", opt-in `CostBudget` hard cap), `runtime/budget.py` (224), `core/free_model_guard.py`, `models/metered_gateway.py`; `_cost_cap_rejection` `research_service.py:488` | estimates advisory; cap opt-in; F-11 per-model allowlist gap (REPORTED) | PARTIAL | YES (opt-in) | `test_cost_estimation.py`, budget tests | VERIFIED |
| Deployment | `Dockerfile` (core only, uvicorn), `Dockerfile.distroless` (archived, unsupported), `docker-compose.yml` (pg, redis, minio), `render.yaml` (public portfolio demo, offline) ; CI `.github/workflows/quality.yml` | — | EXISTS | — | CI | VERIFIED |
| Performance | `performance/benchmark.py`, `performance/model_parallel.py`, `performance/regression.py` (orphan) | offline benchmarks | PARTIAL | partly | 1 | VERIFIED |
| Offline evaluation | `evaluation/` (`deep-research-eval`) | offline eval cases | EXISTS | YES | 3 | VERIFIED |
