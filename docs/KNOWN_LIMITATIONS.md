# Known Limitations

Scope revision — U-5 APPROVED 2026-12-04. Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate
migration (0007) that needs its own approval and is not applied. PostgreSQL remains
the only supported database.

Last updated: 2026-12-05 · Base: `b5c051f958e8df2918c4969f9dea7c6f9ce94725` (main, Dec 5 merges through PR #55).

## Gaps closed on 2026-12-05 (PRs #48–#53)

- **#48** — offline retrieval quality is measured (BM25 / vector / hybrid / optional GraphRAG) in
  `docs/benchmarks/RETRIEVAL_EVAL.md`; GraphRAG tied hybrid on the small synthetic fixture and stays
  opt-in.
- **#49** — OpenAPI snapshots for both apps are enforced by `tests/unit/test_openapi_contract.py`;
  route or schema changes now fail CI until `scripts/export_openapi.py` is re-run.
- **#50** — failure-recovery tests and the security-audit write rate limit are in place
  (`tests/integration/test_failure_recovery.py`, `tests/unit/test_audit_rate_limit.py`).
- **#51** — a local health monitor exists (`scripts/monitor_health.py`, `docs/AUTOMATION.md`).
- **#52** — real local load-smoke numbers are recorded in `docs/benchmarks/LOAD_SMOKE.md`.
- **#53** — the Docker demo API runs as the restricted `adr_app` role; migrations stay owner.

## Database role and RLS

- The documented Docker demo (`docs/DEMO.md`, `docker-compose.yml` `api-demo`) now runs the
  runtime as the restricted `adr_app` role with `ADR_DB_REQUIRE_RESTRICTED_ROLE=1`, so RLS is
  enforced. Migrations run as the owner `adr` on a fresh database (0006 creates `adr_migrator`);
  production should run migrations as `adr_migrator` and the runtime as `adr_app`.
- Existing demo databases created before this change still need a one-time provisioning step:
  run `scripts/provision_app_role.sql` as the owner with `psql -v app_password=...`, then re-run
  `scripts/seed_demo_tenant.py` if the demo tenant is missing. Both are idempotent. The
  non-Docker Python path still uses whatever `ADR_DATABASE_URL` points to; point it at the
  provisioned `adr_app` URL for RLS, or keep the owner URL for local-only development.
- RLS is proven in tests under `SET ROLE adr_app` on a restricted, non-owner,
  NOBYPASSRLS role: `tests/integration/test_s13_app_metadata_read.py:55` and
  `tests/integration/test_step5_token_usage_pg.py:49`. `adr_app` owns no table and has
  no admin-only grants (`scripts/check_app_role.py`).
- The Docker demo now exercises the split for the initial migration (`migrate` as owner `adr`)
  and the runtime (`api-demo` as `adr_app`); production should use `adr_migrator` for all
  migrations/DDL. The `adr_migrator` role is created by migration 0006, so a fresh database
  still needs the owner for the initial upgrade.

## CI and Python versions

- CI-verified on Python 3.11, 3.12 and 3.13 by the GitHub Actions `quality` workflow
  (quality run `47402917665` on `main`).
- CI installs the `test` and `dashboard` extras; optional extras (export, media,
  memory, queue, s3, tracing, rag, graph) are not all installed by the main job.
  Optional-feature coverage is reported by the separate optional job; absence there is
  not a failure of the main job.

## Implemented but not verified (environment-dependent)

- Live OpenRouter/vision/STT calls (no API keys in this environment).
- Streamlit dashboard execution in a browser.
- PDF/DOCX/PPTX export execution (optional extras not installed in CI by default; available via `export` extra).
- OCR engine tests (no OCR engine installed in CI).
- Video frame/transcript extraction with real ffmpeg/PyAV/Whisper.
- MinIO / S3 / Redis / Neo4j live services.
- Native installation end-to-end on a clean machine.
- MyPy `altair`/`pandas` resolution in environments without the dashboard extra (mitigated by ignore-missing-imports override).
- Native OpenAI/Anthropic/Gemini provider calls: the adapters exist (`src/deep_research/models/providers/`, `src/deep_research/core/provider_wiring.py`), but they are opt-in (credentials plus the free/paid model policy) and never run in CI. Live calls remain unverified.

## Partially implemented

- Human approval gate and safety supervisor (opt-in, off by default).
- Adaptive gap-driven iterations (opt-in, default 0).
- Routed multi-provider gateway (exists, used only in tests).
- F-03 route-level RBAC wiring: done on `main` (PR #46; see
  `docs/ROADMAP_TO_CODE.md`). F-05 security-event audit logging: done on `main`
  (PR #42; `src/deep_research/tenancy/audit.py`).
- `/control/clips` (browser-extension inbox): loopback-only
  (`127.0.0.1`/`::1`/`localhost`) with no role/tenant check — only local clients
  can use it.
- OIDC/SSO: removed (Feature 14, U-5 approved 2026-12-04). No OIDC code remains;
  authentication is static bearer tokens with optional server-side tenant binding.
- Dependency audit as a release-blocking gate (CI job added; network-dependent).
- RAG/media CI coverage (optional-features job added).

## Not implemented (deferred)

- HNSW / approximate pgvector retrieval (exact search only; no migration without evidence).
- Dedicated NAS / external-drive adapters.
- Subscription/application integrations (ChatGPT Plus, Claude Pro, etc.).
- Public deployment and hosted URL (self-hosted demo only; F9 removed under U-5).
- Full-cluster physical restore (logical + PITR verified; physical remains an operator procedure).
- Live paid-LLM verification (adapters exist but are opt-in and never run in CI).
- Migration 0007 (drop unused enterprise tables) — deferred and REQUIRES a backup and owner approval.
- Automatic release enforcement (A-11-F5 needs more evidence; no release workflow exists).

## Operational gaps

- The scheduled research runner has no built-in daemon or alerting; an OS
  scheduler (cron / Windows Task Scheduler) must invoke it.
- The local health monitor (`scripts/monitor_health.py`, PR #51) is loopback-only
  with **no alert delivery**; the scheduler must act on the exit code or JSONL log.
- Load-smoke numbers (PR #52) are local loopback `GET` samples on `/health` and
  `/ready`, not a capacity claim or production estimate.
- There is still no automated release-gate workflow (A-11-F5); migration 0007
  remains pending owner approval; HNSW, NAS, OTel dashboards and paid-LLM quality
  verification remain out of scope.

## Container image

- 53 High Trivy findings remain in the Debian 13 base (0 Critical), as of the 2026-12-02
  scan (`internal-docs/security-scans/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json`,
  `docs/A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT_2026-12-02.md`). No upstream fix is
  available for the 13 unique advisories; documented residual risk with compensating
  controls. "Zero vulnerabilities" is not claimed.

## Test suite

- Test counts are not hardcoded here. See the dated rows in `README.md` (Tests &
  validation) and the GitHub Actions `quality` workflow on `main` (Python 3.11/3.12/3.13).
- PostgreSQL integration tests require `ADR_TEST_DATABASE_URL`; with
  `ADR_REQUIRE_PG=1`, a skipped PostgreSQL test fails the gate.
