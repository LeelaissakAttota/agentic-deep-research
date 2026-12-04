# Component 1 — User Interface: Research UI · API · CLI

Scope: box copy, not laptop. Primary = integration worktree (`.worktrees/adr-completion-integration`, "wt"); main = `ba974cf`. Static analysis only; no tests run.

| Sub-component | Implementing modules | What the code does (entry → persistence) | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Research API (FastAPI) | `api/main.py:505-634` (`/health`, `/ready`, `/version`, `/metrics`, `POST /research`, `GET /research/{id}`); `Dockerfile:50` runs `uvicorn deep_research.api.main:app` | `POST /research` → `require_research_token` (:114) → `ResearchApplication.submit` (`api/research_service.py:483`) → orchestrator → PG checkpoints (`master_research_orchestrator.py:205,235`) → in-process LRU cache (`research_service.py:573-580`) | EXISTS-COMPLETE (2 research routes only) | YES (Docker entry) | `test_api.py`, `test_research_api_auth.py`, `test_api_scoped_tokens.py`, `test_api_rate_limit.py`, `test_api_db_unavailable.py`, `test_api_persistence_error_status.py` | VERIFIED (code) / results NOT VERIFIED |
| Control API (second FastAPI app) | `control/api.py:99-443` (`build_control_app`, 30 routes: settings, runs, steps approve/reject/retry, logs/stream, approvals, audit, keys, clips, artifacts, shares) ; entry `deep-research-control` → `control/server.py` | runs research via `control/service.py` with a `StepGate`; run state in memory (`control/runtime.py:525`, max 50 runs); settings/secrets/audit in JSON files (`control/service.py:96-101`) | EXISTS-COMPLETE (single-operator admin) | YES (script entry) | `test_control_api.py` (+18 files import `control.service`) | VERIFIED (code) |
| Research UI (Streamlit) | `dashboard/app.py` (1,477 LOC; pages `page_dashboard:550`, `page_new:730`, `page_researches:1296`, `page_knowledge:1310`, `page_sources:1410`, `page_tools:1469`, `page_settings:1563`, `page_learning:470`); `dashboard/core.py` (1,155 LOC); `scripts/start-dashboard.sh` | talks to the control service in-process; KB search via `build_service()` without tenant (`dashboard/app.py:252-255`, F-17) | EXISTS-COMPLETE (single-tenant) | YES (`streamlit run`, `dashboard` extra) | 11 `test_dashboard*`/`test_media_dashboard` files | VERIFIED (code) |
| CLI | `cli.py` (262 LOC) subcommands `run`, `rag-backfill`, `setup-rag`, `rag-eval`, `graph-sync` (`cli.py:85-104`); entry `deep-research` | `run` → `ResearchApplication` → same path as the API; RAG commands use `build_service()` without tenant (`cli.py:139,168,190`) | EXISTS-COMPLETE | YES | `test_cli.py` | VERIFIED |
| MCP server | `mcp_server.py` (113 LOC), entry `deep-research-mcp` | exposes research as MCP tools | EXISTS (not in architecture) | YES (script) | 1 test | VERIFIED |

## Gaps vs architecture
1. **Two separate FastAPI apps** (research API and control API) with different auth models: tenant-bound bearer tokens vs `control:admin` + self-asserted `X-Operator` (S-09). The architecture shows one FastAPI layer.
2. The public API has **no list, export, cancel or approval routes**. Those exist only on the control API and dashboard, which have no tenant context (tenant count in `dashboard/` = 0, `control/` = 3).
3. `GET /research/{id}` serves from the process-local cache with PG fallback, under one worker semaphore (`api/main.py:130-157`).
4. UI is Streamlit, single-operator. There is no multi-user research UI.

## Hot spots
`dashboard/app.py` 1,477 LOC (max CC 30, `page_learning`/`page_settings`), `dashboard/core.py` 1,155 LOC (max CC 33, `verification_stats`).
