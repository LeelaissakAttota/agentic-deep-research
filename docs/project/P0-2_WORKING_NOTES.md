# P0-2 Working Notes — F-01 Tenant Context + RLS Production Wiring

**Worktree:** `.worktrees/adr-completion-integration` · **Branch:** `adr-completion-integration`
**Baseline HEAD:** `e6d78ccef7bed3eb82fdb277bebb6c7c7f47edb6` (verified: 83 modified/untracked, 0 staged)

This file is a scratch log of evidence as sub-steps complete. It is NOT the final report.

---

## Step 0 — VERIFY (EVIDENCE)

```
pwd    -> .../.worktrees/adr-completion-integration
branch -> adr-completion-integration
HEAD   -> e6d78ccef7bed3eb82fdb277bebb6c7c7f47edb6
git status --porcelain | wc -l -> 83
git diff --cached --name-only | wc -l -> 0
```
Result: MATCH. Proceeded.

## Step 1 — BASELINE (EVIDENCE)

### Environment
- Local test DB reachable: PostgreSQL 16.15 (Debian), pgvector 0.8.7.
- `alembic_version` = `0005_app_role_and_rls`.
- Roles present at start: `adr_test` (SUPERUSER, BYPASSRLS, LOGIN), `adr_app` (NOSUPERUSER, NOBYPASSRLS, NOLOGIN).
- Row counts: research_sessions 1055 (**851 NULL tenant_id**), adr_rag_doc_chunks 204 (0 NULL),
  adr_audit_logs 0, adr_organizations 0, adr_invitations 0, adr_memberships 0, adr_tenants 204, adr_users 0, adr_jobs 238 (0 NULL).

### Test-infrastructure defect found (fixed, evidence below)
`tests/conftest.py` read `.env` with `encoding="utf-8"` while the local `.env` is UTF-8 **with BOM**
(`b'\xef\xbb\xbfADR'`). The first key `ADR_TEST_DATABASE_URL` was therefore never matched and **every
PostgreSQL integration test silently skipped** ("ADR_TEST_DATABASE_URL is not set"). Changed to
`encoding="utf-8-sig"`. This does not weaken any test: it makes the real PostgreSQL lane execute.

### Baseline A — owner/superuser role (real PostgreSQL)
Command:
`pytest tests/integration/ tests/unit/test_tenancy.py tests/unit/test_p0_cross_tenant_isolation.py tests/unit/test_rag_backend_policy.py -q -p no:randomly`
Result: **92 passed, 3 skipped** (skips = `test_social_sources_live.py`, live network only).

### Baseline B — restricted NOBYPASSRLS role (the real baseline)
Temporarily `ALTER ROLE adr_app LOGIN PASSWORD …` + `GRANT SELECT/INSERT/UPDATE/DELETE` on public tables +
`GRANT CREATE ON DATABASE` (needed only because the legacy harness creates per-test schemas), ran the same
selection with `ADR_TEST_DATABASE_URL` pointing at `adr_app`.
Result: **8 failed, 74 passed, 3 skipped, 6 errors**.
- 6 errors (`test_f7_pg_role_isolation.py`): fixture needs CREATEROLE to create a temp role — harness limitation.
- 8 failures: Alembic upgrade paths that execute migration 0005's `ALTER ROLE adr_app …` (requires superuser),
  and the per-test-schema DDL paths — harness limitations, not isolation results.
- **Real isolation defect proven:** `adr_tenants` is readable in full (240 rows) by `adr_app` with **no tenant
  context** — `adr_tenants`/`adr_users` have RLS disabled and a blanket `SELECT` grant (0005). Violates D9.
- Restricted role correctly sees **0** rows of `research_sessions` with no context (existing RLS works there).

`adr_app` restored to its Step-0 state afterwards: `NOLOGIN`, all public-table/sequence grants revoked,
`CREATE ON DATABASE` revoked. Verified: `[('adr_test', True, True, True), ('adr_app', False, False, False)]`.
