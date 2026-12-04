# Security status — F-01…F-18, S-07…S-13, new A-01

Scope: box copy, not laptop. "wt" = integration worktree (primary; untracked/uncommitted changes); "main" = `ba974cf`. Every row was re-checked against the code in this audit unless marked REPORTED. No tests run.

| ID | Sev. | Finding | wt status | main status | Evidence (wt) | Class |
|---|---|---|---|---|---|---|
| F-01 | HIGH | Runtime/CI connect as superuser `adr` → RLS bypass | OPEN (code sets tenant GUC; role not switched) | OPEN (no tenancy) | `docker-compose.yml:13,41`; `tenancy/db.py:40-73`; 0005/0006 roles | VERIFIED config/code; runtime NOT VERIFIED |
| F-02 | CRITICAL | Prior-work RAG without tenant | REMEDIATED IN CODE on the PG path (`research_service.py:508,555` pass `tenant_id`); fallback open → S-07 | OPEN (`build_service()` at main `research_service.py:483,530`) | as cited | VERIFIED |
| F-03 | CRITICAL | RBAC has 0 production callers | OPEN | N/A (no tenancy) | `tenancy/rbac.py` 2 public functions, 0 callers | VERIFIED |
| F-04 | CRITICAL | Resume without owner check | REMEDIATED IN CODE, review pending (U-2) | OPEN | `research_service.py:595-623`; `sqlalchemy_repository.py:322,388-414` | VERIFIED code / review BLOCKED |
| F-05 | HIGH | `record_audit` 0 callers | OPEN | N/A | `tenancy/audit.py` 0 callers; control JSONL audit separate | VERIFIED |
| F-06 | HIGH | No ANN/HNSW for pgvector | OPEN (feature gap, F5) | OPEN | no `hnsw` in `rag/` | VERIFIED |
| F-07 | HIGH | Benchmark uses synthetic vectors | OPEN | OPEN | `FULL_CODEBASE_AUDIT_REPORT.md:437` | REPORTED |
| F-08 | MEDIUM | Conflicting suite counts in docs | OPEN (docs) | OPEN | report :438 | REPORTED |
| F-09 | MEDIUM | PermissionError → 500 | REMEDIATED IN CODE ×2 (wt `error_handlers.py:178`; p0-3 `:136-146`). Owner must pick one | OPEN | `api/error_handlers.py:33,178-188` | VERIFIED |
| F-10 | MEDIUM | Agentic mode requires OpenRouter key | OPEN | OPEN | `research_service.py:1002-1007` | VERIFIED |
| F-11 | MEDIUM | Free-model guard passes any model of an allowed paid provider | OPEN | OPEN | report :441 | REPORTED |
| F-12 | MEDIUM | `list_sessions`/`delete_session` unscoped | REMEDIATED IN CODE (`require_tenant_id` + `tenant_transaction`, `sqlalchemy_repository.py:452-476`) | OPEN | as cited | VERIFIED |
| F-13 | LOW | Retired `PgVectorIndex` runtime DDL still selectable | OPEN | OPEN | `rag/index.py:167,202-208,285` | VERIFIED |
| F-14 | MEDIUM | OIDC structure-only; tenant jobs/export/delete not exposed | OPEN (orphaned; Feature 14/17, U-5 HOLD) | N/A | `tenancy/oidc.py`, `tenancy/jobs.py`, `tenancy/service.py` 0 callers | VERIFIED |
| F-15 | MEDIUM | S3 failure silently degrades to local store | OPEN | OPEN | report :445 | REPORTED |
| F-16 | INFO | `av>=12.0,<16` preserved; no SQLite in src | HOLDS | HOLDS | `pyproject.toml` media extra; `rg -i sqlite src` = 0 | VERIFIED |
| F-17 | MEDIUM | Dashboard KB `build_service()` without tenant | OPEN (also CLI) | OPEN | `dashboard/app.py:252-255`; `cli.py:139,168,190` | VERIFIED |
| F-18 | LOW | New SQLAlchemy engine per RAG service build | OPEN | OPEN | `rag/pg_store.py:184` | VERIFIED |
| S-07 | HIGH (cond.) | RAG `auto` falls back to untenanted `LocalIndex` | OPEN (D2 not implemented) | N/A | `rag/pg_store.py:210,222,228` | VERIFIED |
| S-08 | LOW | Long-term memory untenanted | OPEN | OPEN | `rg -i tenant memory/` = 0 | VERIFIED |
| S-09 | LOW | Self-asserted `X-Operator` | OPEN | OPEN | `control/api.py:94-96` | VERIFIED |
| S-10 | MEDIUM | chromadb 1.5.9: 2 CRITICAL + 2 HIGH advisories, no fix | OPEN (D-03 planning) | OPEN | `pyproject.toml` memory extra | VERIFIED (OSV, Stage 0) |
| S-11 | MEDIUM | CI dependency audit ignores extras | OPEN | OPEN (opt-in, continue-on-error) | wt `quality.yml:126,151` | VERIFIED |
| S-12 | MEDIUM | SQLite in a test | OPEN | N/A | `tests/unit/test_tenancy.py:124` | VERIFIED |
| S-13 | MEDIUM | `adr_app` lacks SELECT on `alembic_version`/`schema_metadata` | OPEN | N/A | 0006 grants; `persistence/migrations.py:89-120` | VERIFIED code / effect NOT VERIFIED |
| **A-01 (new)** | MEDIUM-HIGH | 3 auxiliary stores create 10 tables at runtime (`CREATE SCHEMA` `persistence/pg_store.py:76`; `assistant/store.py:22-29`, `learning/lessons.py:75-82`, `scale/spanstore.py:31`): outside Alembic (D6), no tenant column/RLS, will fail under a no-CREATE `adr_app` (D1) | OPEN | OPEN | as cited | VERIFIED code / runtime NOT VERIFIED |
| **A-02 (new)** | MEDIUM | Control API, dashboard, KG/GraphRAG, export, shares, learning, assistant have **0 tenant references**; only the research API path is tenant-bound | OPEN | OPEN | `rg -c -i tenant`: dashboard 0, export 0, assistant 0, learning 0, scale/graph* 0, control 3 | VERIFIED |

**Summary line:** 3 CRITICAL (F-02 partial, F-03 open, F-04 code-fixed/unreviewed), 6 HIGH open or conditional (F-01, F-05, F-06, F-07, S-07, plus A-01 at MEDIUM-HIGH), F-09/F-12 fixed in code, nothing runtime-verified. main has none of the tenancy code.

## Tenant flow end to end (wt, static trace)
1. Token → `security/api_tokens.authorize` (`:161`) → `Authorized.tenant` from server-side config.
2. `api/main.py:82-111` → `tenancy/api.build_tenant_context` (`tenancy/api.py:30`; membership check, rejects switching) → `bind_tenant_context` (contextvar + tenant-bound marker).
3. `ResearchApplication.submit` captures `ctx.tenant_id = _current_tenant_id()` once (`research_service.py:497`).
4. RAG: `build_grounded_service(tenant_id=…)` → `PgVectorStore(tenant_id)` or **untenanted LocalIndex fallback (S-07)**.
5. Persistence: `save_session`/`load_session` through `tenant_transaction` (`tenancy/db.py:40-73`, `set_config('app.current_tenant', …, true)`) + app-level `_assert_tenant_owner` (`sqlalchemy_repository.py:322`).
6. Cache: `_CacheEntry(..., ctx.tenant_id)` (`research_service.py:577`); `get()` owner-checked → `PermissionError` → 403 (wt).
7. **Not tenant-scoped:** memory (S-08), learning, assistant, spans, KG, control runs/approvals/audit, exports, artifact store, dashboard.
8. **Not enforced:** role (F-03); audit (F-05); DB role (F-01: superuser bypasses RLS, so step 5's RLS is decorative until D1).
