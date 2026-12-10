# Architecture gap matrix — code vs t302u architecture

Scope: **box copy, not laptop**. Primary = integration worktree (uncommitted; tenancy, migrations 0003–0006 and native providers exist **only** there). main = `ba974cf`. Static analysis only, no tests run: test entries are presence only (results NOT VERIFIED). Detail in `components/`.

| # | Component | Status | Key files | Wired into production? | Tests (files) | Gap vs architecture | Sev. |
|---|---|---|---|---|---|---|---|
| 1a | Research API | EXISTS-COMPLETE (narrow) | `api/main.py:505-634`, `api/research_service.py:483` | YES (Docker CMD) | 6+ | only submit/get. No list/export/approval routes | MEDIUM |
| 1b | Research UI | EXISTS (single operator) | `dashboard/app.py` (1,477), `dashboard/core.py` | YES (streamlit) | 11 | no tenancy (A-02); second app | MEDIUM |
| 1c | CLI | EXISTS-COMPLETE | `cli.py:85-104` | YES | 1–2 | RAG cmds untenanted (F-17) | LOW |
| 2a | Authentication | EXISTS-COMPLETE (static bearer tokens) | `security/api_tokens.py:30-33,161`, `api/main.py:65-127` | YES | 2+ | no user login/SSO (OIDC orphan, F-14) | LOW (owner) |
| 2b | Request validation | EXISTS-COMPLETE | `research_service.py:332-345`, `api/main.py:441,595` | YES | 2 | — | — |
| 2c | Authorization | **STUB / ORPHANED** | `tenancy/rbac.py:8-33` | **NO (0 callers)** | 1 | F-03: roles never enforced | **CRITICAL** |
| 2d | Tenant context | EXISTS (wt only) | `api/main.py:82-111`, `tenancy/api.py:30`, `tenancy/db.py:40-73` | YES (wt) | 8 | DB role bypasses RLS (F-01) | HIGH |
| 3 | Agent orchestration (5 agents) | EXISTS-COMPLETE (deterministic default; LLM in live) | `core/orchestration/master_research_orchestrator.py:196,419,474,549`, `core/agents/*` | YES | 9 | F-10 OpenRouter-only agentic; Report agent template-only; `coordination.py` orphan | MEDIUM |
| 4a | Hybrid RAG BM25+vector | EXISTS, PARTIAL integration | `rag/hybrid.py:21,41`, `rag/service.py:101-121`, `rag/pg_store.py:196-228` | opt-in, **advisory only** (`research_service.py:507-518`) | 11 | not the evidence retrieval path; S-07 fallback; no ANN (F-06); full-pool BM25 | HIGH |
| 4b | GraphRAG / KG | EXISTS (optional) | `scale/graph.py`, `scale/graphrag.py` | chat/KB only | 3 | untenanted; value not measured | LOW |
| 5 | Evidence engine | EXISTS-COMPLETE (advisory) | `evidence/*`, `verification/*` (16), `report_agent.py:157-422` | YES | 17 | no relational evidence store (JSON payload); verification non-blocking | MEDIUM |
| 6a | PostgreSQL persistence | EXISTS-COMPLETE | `persistence/sqlalchemy_repository.py:334-476` | YES | 9 | F-01 role; tests PG-gated | HIGH |
| 6b | Migrations | EXISTS (wt 0001–0006; main 0001–0002) | `alembic/versions/*`, `persistence/migrations.py:68,89-120` | YES | 2 | recorded DB at 0005 (REPORTED); legacy DDL path; **A-01** 10 runtime tables outside Alembic | MEDIUM-HIGH |
| 7 | HITL approval gates | EXISTS-COMPLETE (control plane) | `core/orchestration/step_gate.py`, `control/runtime.py:360,525`, `control/api.py:237-279`, `research_service.py:395,645` | YES (control/dashboard); opt-in on API | 4 | **in-memory state, lost on restart**; no tenant; self-asserted approver (S-09) | HIGH |
| 8a | Reports & citations | EXISTS-COMPLETE | `core/agents/report_agent.py:104,532` | YES | many | CC 45 hot spot | LOW |
| 8b | Export | EXISTS-COMPLETE | `export/__init__.py:24-28,396` (md/json/pdf/docx/pptx) | control/dashboard/CLI only | 4 | not on the public API; no tenant | MEDIUM |
| C1 | Multimodal (PDF/OCR/image/audio/video) | EXISTS (OCR/video via extras) | `tools/pdf_tool.py`, `tools/ocr.py`, `tools/audio_transcription_tool.py`, `media/*` | YES (live/attachments) | 9 | — | LOW |
| C2 | AI providers | PARTIAL | `core/provider_wiring.py:58-62`, `models/providers/*` (4 wt-only) | partly | 6 | F-10; `routed_gateway.py` orphan | MEDIUM |
| C3 | API source integrations | EXISTS | `tools/*` (24 modules) | YES (live) | many | — | — |
| C4 | NAS storage | **MISSING** | spec only (`PHASE4_F6_IMPLEMENTATION_SPEC.md`) | — | — | no NAS code; S3/local artifact store only | MEDIUM (if in scope) |
| C5 | Research memory | EXISTS | `memory/*`, `learning/*` | YES | 7 | untenanted (S-08); chromadb (S-10) | MEDIUM |
| C6 | Background execution | PARTIAL | `scale/queue.py`, `scale/worker.py` (`with_scheduler=False`) | opt-in | 2 | `tenancy/jobs.py` orphan | MEDIUM |
| C7 | Scheduled research / continuous monitoring | **MISSING** | — | — | — | no scheduler/cron/watch code | HIGH (P6) |
| C8 | Monitoring | EXISTS | `observability/*`, `/health` `/ready` `/metrics`, `scale/tracing.py` | YES | 9 | — | LOW |
| C9 | Cost management | PARTIAL | `runtime/cost.py` (catalog empty), `runtime/budget.py`, `core/free_model_guard.py` | opt-in | 3+ | F-11 (REPORTED); no per-tenant budgets | MEDIUM |
| C10 | Deployment | EXISTS | `Dockerfile:50`, `Dockerfile.distroless` (archived, unsupported), `docker-compose.yml`, `render.yaml`, CI `quality.yml` | — | CI | superuser in compose/CI (F-01); extras not audited (S-11) | MEDIUM |
