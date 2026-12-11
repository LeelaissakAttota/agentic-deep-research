# Changelog

## [1.3.0] — 2026-12-08

Additive FV work merged since `v1.2.0` (`042fba8`, 2026-11-22): real-world and measured benchmarks, structured document and audio/video ingestion, fail-closed publication gating, portable self-hosted install profiles, a local reliability baseline and FV-18 acceptance. Evidence: `git log v1.2.0..origin/main` and the PR titles below.

- PR #62 / FV-06: real-world labelled retrieval benchmark on a BEIR SciFact subset, with fixtures, metrics and determinism (`docs/benchmarks/REAL_WORLD_RETRIEVAL_EVALUATION.md`).
- PR #63 / FV-17: dependency and container findings audit with a remediation proposal (analysis/docs only).
- PR #64 / FV-08: structured document ingestion — PDF classification, native extraction, tables, figures and an OCR adapter (`docs/architecture/DOCUMENT_INGESTION.md`).
- PR #65 / FV-11: deterministic fail-closed publication gate for claim → evidence → source; offline/demo reports remain blocked by design.
- PR #66 / FV-09: additive audio/video understanding with a unified timeline and `mm:ss`-cited retrieval chunks.
- PR #67 / FV-16: portable installation and self-hosted deployment profiles (`docker-compose.selfhost.yml`, `scripts/install/install-local.*`, deployment docs).
- PR #68 / FV-14: local performance and reliability baseline — measured on one laptop, not a capacity claim.
- PR #69 / #70 / FV-18: final acceptance matrix and owner engineering acceptance (ACCEPTED 2026-12-07; portfolio acceptance pending; production/SaaS release out of scope).
- PR #71: GitGuardian false-positive cleanup (placeholder credentials and a local benchmark token); no secret values printed.
- PR #72: measured OCR CER/WER benchmark on synthetic fixtures (`docs/benchmarks/OCR_ACCURACY.md`).
- Earlier merges in this window (PR #37–#61): tenant/RLS provisioning and RBAC, audit closeout, scheduled research, load smoke, failure recovery, local monitor, retrieval/API-contract evaluation, dashboard benchmark page, GitHub polish and dependency updates.
- PR #73: stdlib-only near-duplicate source layer (token-bigram Jaccard + deterministic union-find) with `ADR_DEDUP_NEAR_THRESHOLD` (safe default 0.85), a 20-token short-text guard, contradiction guard kept, and `advisory: true` / `blocking: false` unchanged. Held-out precision/recall 1.0 / 1.0; bench precision 1.0 / recall 0.8333 (short `g12`–`g14` intentionally not tuned for); published pool benchmark numbers restored.

## [1.2.0] — 2026-11-22

Final closeout release. All 28 P5–P8 task IDs are implemented and tested; repository visibility is public; `render.yaml` provides a safe-by-default deployment blueprint.

- Added cooperative run cancellation, opt-in hard monetary cap, scoped API tokens, live-search reliability, provider fallback/isolation, contradiction reporting, bounded sub-task contracts, adaptive iterations, an opt-in SEC connector and an opt-in WAL/PITR helper.
- Full suite: 1732 collected, 1674 passed, 58 skipped on a disposable PostgreSQL 16.15 instance; Ruff clean; MyPy strict clean (178 files, both default and win32).
- Honest residuals: 56 High image findings have no upstream fix (the evaluated distroless alternative (archived, unsupported) was worse); live WAL replay is an operator step; safety/quality layers are opt-in.

## [Unreleased]

- docs: FV18 portfolio acceptance recorded; self-hosted guide corrected (restricted adr_app verified, CREATE grant not required)

### Scheduled research backend (2026-12-11)
- Scheduled research backend: Alembic `0009_research_schedules` (tenant RLS, NEEDS OWNER APPROVAL, not applied to any real DB), `control/schedules_store.py` (validation, `compute_next_run` in the schedule's zone, `ScheduleStore` with `FOR UPDATE SKIP LOCKED` claims), `/control/schedules` CRUD + `run-now` routes (tenant from token, 404 across tenants, audited), and the `python -m deep_research.control.scheduler --once|--loop` worker that starts runs through `POST /control/runs` with default (offline) settings. `REQUIRED_ALEMBIC_HEAD` is now `0009_research_schedules`. Docs: `docs/SCHEDULED_RESEARCH.md`.

### Dashboard: missing options (2026-12-11)
- New **Audit** page (audit log + approval history) reading `GET /control/audit` and `GET /control/approvals` with the dashboard's existing token and tenant scope; filters by run id and action, fetch limit and pagination.
- Live run view: **↻ Retry** for finished `research_task` steps (`POST .../steps/{id}/retry`) and an optional decision note for Approve/Reject (stored in the audit log).
- Version/build info (research API `/version`, falls back to the package version; commit from the checkout or `ADR_BUILD_COMMIT`) in the sidebar footer and Settings → General.
- Fixed the duplicated model-policy text in the welcome banner. Settings → General "Enabled source tools" now seed the New Research Pre-select picker and say that Auto/Step-by-step runs use the server's configured tools.
- New **Artifacts** page: lists stored exports via `GET /control/artifacts` (tenant-scoped by the API), filter by run id/format, inline view for small md/json/html files, download via `GET /control/artifacts/{key}`, and save a run's report to the store via the existing `POST /control/runs/{id}/artifacts`.
- New **Health** page: read-only checks of the research API (`/health`, `/ready`, `/version`) and control API (`/control/health`, token check via `/control/settings`) with green/red status, latency, refresh and last-checked time in IST.
- Scheduled research UI intentionally not added: the backend only has `scripts/scheduled_research.py` (CLI + JSON jobs file), no control API route.
- No API, schema, migration or dependency changes.

### Documentation reconciliation (2026-12-11)
- Reconciled project status, migration notes, and FV-18 provenance with `origin/main` at `6babe18`; clarified completed RBAC/audit and HNSW work, deferred enterprise-table removal, pending operator application of migration 0008, and retained portfolio acceptance as pending. Documentation only.
- docs: record 0008 applied + legacy-schema upgrade procedure.

### Phase 5 finalize — P1–P4 hardening merges (2026-12-10)

- PR #76 (docs cleanup): archived the unused distroless Dockerfile as unsupported, updated the supported release to v1.3.x and the container-scan wording, corrected MCP write-tool documentation (`rag_backfill` only), and refreshed the README test-count snapshot. No dependency changes.
- PR #77 (SEC-03): added `DEEP_RESEARCH_ALLOW_LEGACY_CONTROL_TOKEN` so the legacy full-admin, unbound control token can be disabled (401); when tenant/scoped tokens are configured it is refused fail-closed unless explicitly allowed, with a redacted startup warning that never logs a token.
- PR #78 (SEC-01): fail closed on privileged database connections (owner, superuser or `BYPASSRLS`) when tenant-bound tokens are configured; `ADR_DB_REQUIRE_RESTRICTED_ROLE` enforces this and `ADR_ALLOW_PRIVILEGED_DB_ROLE` is an explicit local-development override. Privileged connections produce a redacted warning.
- PR #79 (SEC-04 / SEC-07): `ADR_HITL_REQUIRED` is a process-wide approval floor that a run cannot lower and that also disables auto-approval of low-risk steps; explicitly high-risk steps always need a human. Share creation resolves run ownership via `_resolve_run_or_404` and uses only the stored report (a client report body is ignored); run details expose attachment metadata only, never base64 bytes or file paths.
- PR #80 (DATA-01 / SEC-06 / TST-01): Alembic revision `0008_aux_tenant_scope` owns the assistant, learning and span tables with `tenant_id`/`store_key`, compatibility views and FORCE RLS; runtime stores no longer issue DDL and work as the restricted `adr_app` role. Existing rows in per-store schemas are copied with `tenant_id = 'legacy'` and left in place. **Migration 0008 must be applied separately with operator approval** — run `alembic upgrade head` as `adr_migrator` before deploying a build that connects as `adr_app`; see `docs/MIGRATIONS.md` for upgrade and downgrade behavior.
- PR #81: dashboard trust panels for publication gate, claim evidence, timeline, cost, freshness, contradictions and system health, plus generated test counts — built only from recorded run data, without inventing missing figures or rendering secrets.
- PR #82 (COR-01): live runs with a configured guarded model gateway reuse it in `ClaimVerifier`, recording the method (`llm:<model>` or `heuristic`); an LLM `supported` verdict can reach `VERIFIED` via H5 and pass the publication gate only when evidence and citations also validate. Judge errors, timeouts, invalid replies and budget limits fall back to an advisory heuristic that H5 leaves unverified; offline runs and live runs without a gateway make no judge call.

### 2026-12-01 audit closeout
- Control API: replaced the deprecated `@app.on_event("startup")` hook with an async `lifespan` handler; the opt-in RAG backfill runs once and a failure is logged without stopping the API.
- Citation verification: `source_id` and `evidence_id` are now separate fields. An evidence ID is only reported when a claim edge links it to the cited source; invalid, missing and unavailable edges never promote a source ID into an evidence ID. Added 10 unit tests plus a PostgreSQL snapshot round-trip test.
- CI: pinned the `pgvector/pgvector:0.8.7-pg16` service image, added an explicit `CREATE EXTENSION vector` check, applied Alembic migrations before tests, and added a real pgvector insert/retrieve/cosine-ranking integration test. A missing extension now fails the required gate instead of silently skipping the positive path.
- Docker: applied the only available Debian trixie-security fixes (`libzstd1`, `passwd`); Trivy High findings 54 -> 53, Critical remains 0.
- Embedders: dimension lookup now uses `get_embedding_dimension` when available and falls back to `get_sentence_embedding_dimension`, removing the sentence-transformers FutureWarning.
- CI validate job timeout raised from 10 to 15 minutes to cover install, migrations and the full suite on shared runners.
- Full suite after these changes: **2022 passed, 9 skipped, 4 warnings** (Windows 11, Python 3.12, PostgreSQL 16.15 + pgvector 0.8.7); Ruff, strict MyPy, lock and whitespace checks clean.

### Engineering follow-up to the 2026-11-25 audit
- Hardened trusted-proxy handling: duplicate, peer-mismatched and over-long `X-Forwarded-For` chains now fail closed to the authenticated peer; untrusted-content framing escapes closing-tag variants.
- Live web search/fetch and `web_page_reader` now consume the external-API budget; the opt-in adaptive-iteration loop is wired via `DEEP_RESEARCH_AGENT_ADAPTIVE_EXTRA_ITERATIONS`.
- `SearchReliability` enforces a hard per-attempt deadline; metering charges one token conservatively when a provider reports no usage; read-cache eviction is LRU; the decision log is capped; two previously vacuous test assertions now detect regressions.
- Regenerated `uv.lock` for the declared `defusedxml>=0.7`; `uv lock --check --offline`, Ruff and strict MyPy pass.
- Full suite after the fixes: **1775 collected, 1747 passed, 28 skipped** (Windows 11, Python 3.12, 2026-11-25). README test badge and run table reconciled to those numbers.
- Remaining audit engineering items closed: opt-in human-approval gate + finite supervisor permissions, registry-backed live source tools, opt-in (never automatic) ephemeral offline repository, claim scores on every report, fail-closed SSRF peer check, fragment-first share links, and documented RAG/media/compose flags. One legacy share test was updated for the fragment-first default. Final suite: **1826 collected, 1798 passed, 28 skipped** (6:48); MyPy clean on 180 source files.
- Container base re-scanned per owner direction: digest-pinned `python:3.13-slim-trixie` plus removal of build-time pip artifacts. Trivy: **0 Critical / 53 High** (was 0/56 on bookworm; distroless trial (archived, unsupported) was 2/119 and was rejected). Image smoke: `/health`, `/ready`, `/version` all 200 as uid 10001. README/dashboard now report 53 High.
- Live WAL/PITR recovery validated on two disposable PostgreSQL 16 containers: base backup before probe rows, target time between two inserts, recovered exactly the pre-target row. Evidence in `docs/BACKUP_RESTORE_EVIDENCE.md`; full-cluster physical restore remains an operator procedure.
- Owner decision recorded on 2026-11-25 to keep the repo **PRIVATE** until release; this is superseded — `gh repo view` now reports the repository as **PUBLIC**. GitHub-ready description, topics, skills section and launch post are in `docs/GITHUB_REPO_POST.md`. Compose local-dev passwords now have clearly marked placeholder defaults in `.env.example`; live API keys remain unused by design.

### Audit hardening follow-up (2026-11-24)
- Fixed token metering order: the per-run harness is now installed in the run context **before** the model gateway is built, so planning, evaluation, live analysis, verification and report calls are wrapped by `MeteredModelGateway` and their real `total_tokens` are charged to the run budget. The control step re-run path now creates a harness too.
- Budget violations raised by the post-response token recorder are recorded in runtime usage but no longer re-raised after an already successful provider call; the next `before_call()` still enforces the limit.
- Hardened SSRF (post-connect peer check), XML/ZIP parsing (`defusedxml`, entry caps), prompt-injection framing for untrusted content, stdlib log redaction, fragment-carried share tokens, trusted-proxy handling and per-run context isolation; bounded the process-global model catalog cache and gave queued jobs a polling deadline.
- Added regression tests in `tests/unit/test_audit_fixes.py` and dated addenda reconciling stale "not implemented" documentation statements.
- Full suite after the fixes: **1765 collected, 1737 passed, 28 skipped** (Windows 11, Python 3.12, PostgreSQL 16.15). README test badge and run table reconciled to those numbers.

### All remaining P5–P8 tasks implemented (2026-11-22)
- `P8-06`: cooperative run cancellation via `POST /control/runs/{id}/cancel` and an opt-in hard monetary cap with pre-reservation (`CostBudget`, `cost_hard_cap_usd`); advisory estimates unchanged.
- `P7-05`: multiple scoped API tokens (`DEEP_RESEARCH_API_TOKENS`) with `research:submit`, `research:read`, `control:admin` scopes; the legacy single-token path remains byte-identical.
- `P6-01`: `tools/reliability.py` — normalized search errors, bounded deterministic retries, response validation; failures never fabricate evidence.
- `P6-04`/`P6-06`: `models/provider_recovery.py` — ordered fallback chain with recorded redacted reasons and per-provider isolation; additive `routed_gateway.py` wiring.
- `P5-03`: advisory contradiction section preserving both sides with evidence IDs; `P8-01`: bounded sub-task contracts; `P8-05`: opt-in gap-triggered adaptive iterations with budget blockers and observable events.
- `P6-02`: opt-in keyless SEC EDGAR `sec_filings` connector with a concrete question-driven justification; `P7-01`: clean-environment rebuild evidence; `P7-02`: evaluated optional distroless image (archived, unsupported; not adopted — worse scan results); PITR helper added.
- Full suite after integration: **1732 collected, 1674 passed, 58 skipped** on disposable PostgreSQL 16.15; Ruff clean, MyPy strict `src` clean (178 files) on both default and win32 platforms.
- All 28 authoritative P5–P8 task IDs are now IMPLEMENTED AND TESTED. Residual limitations (56 High image findings with no upstream fix, operator-only live WAL replay, opt-in safety layers) are documented in `internal-docs/TASKS.md`.

### Delivery and readiness closeout (2026-11-22)
- Recorded that PR #19 (merge commit `85041af`) merged `feature/p4-remaining` into `main`; the five pushed-only P5–P8 tasks (P5-06, P5-04, P8-04, P5-07, P6-08) are now MERGED. Trackers (`internal-docs/TASKS.md`, `internal-docs/PROJECT_STATUS.md`) updated; stale "not merged" wording superseded.
- Reconciled README test counts to the final integrated run: 1732 collected / 1674 passed / 58 skipped (commit `f3fa547`); earlier 1638/1580/58 retained as a labelled historical row.
- Hardened the local, git-ignored `.env`: offline research mode, loopback bind, generated control token, per-client rate limiting enabled (60 req / 60 s). Deployment hardening lives in the new `render.yaml` blueprint (no dotenv, offline defaults, secrets injected, health check `/health`).
- Fixed `docs/DEMO.md` and `docs/API-EXAMPLES.md` curl examples to include the bearer token and PostgreSQL prerequisite (they previously returned 401).
- Added sanitized public evidence summaries `docs/SECURITY_SCAN_SUMMARY.md` (0 Critical, 56 High with triage; no claim of a vulnerability-free image) and `docs/BACKUP_RESTORE_EVIDENCE.md` (logical round-trip only; physical/PITR not validated).
- Corrected the stale `pyproject.toml` author note in `internal-docs/PROJECT_STATUS.md`.

### P4 complete locally (2026-11-21)
- P4-02: opt-in labelled monetary estimates (`runtime/cost.py`) with a versioned offline catalog, `unknown` on missing/ambiguous prices, no budget or routing impact.
- P4-03: opt-in advisory live citation verification (`verification/live.py`) reusing the SSRF-guarded WebFetchTool; results stored under `live_verification` only, never rewriting evidence.
- P4-04: two-worker queue validation (`tests/unit/test_scale_multiworker.py`) plus honest topology/HA constraints in `docs/SCALE.md`; no new mandatory infrastructure.
- P4-05: opt-in non-blocking `dependency-audit` CI job (`continue-on-error`, gated by `ADR_DEPENDENCY_AUDIT_ENABLED` or workflow_dispatch) and production operations guidance; mandatory gates remain offline and $0.
- 30 focused tests passed (2 optional-worker tests skipped); full suite 1408 passed / 58 skipped on disposable PostgreSQL; Ruff, MyPy src + win32 (157 files), lock and whitespace checks pass. Local only — P4-01 was separately merged via PR #17; P4-02 … P4-05 are not committed or pushed.

### P4-01 started locally (2026-11-21, final audit)
- Added a warn-only performance regression evidence gate (`performance/regression.py`): compares P2-01/P3-02 benchmark artifacts with a relative tolerance band, emits a deterministic Markdown report, never fails a build and uses no machine-specific timing thresholds (Decision 023 preserved).
- Final audit corrected three gaps: missing/insufficient baseline evidence now yields an explicit `inconclusive` status with a reason instead of a fabricated delta; malformed/missing/incomplete evidence is handled safely; reports explain the comparison basis and render only allowlisted environment fields (no credentials echoed). Input evidence files are never overwritten by the CLI.
- 12 focused tests + 7 benchmark tests passed; full suite 1390 passed / 56 skipped on disposable PostgreSQL; Ruff, MyPy src + win32 (155 files), lock check and whitespace check pass. Local only — no commit or push. P4-02 … P4-05 remain proposed.

### P3 (Phase 9) implemented locally (2026-11-21)
- All six P3 tasks implemented in order: P3-01 opt-in bearer+loopback `/metrics` route reusing the P2-06 registry; P3-02 HTTP pooling and fake-gateway concurrency scenarios added to the shared benchmark harness; P3-03 optional validated provider token accounting with byte-identical heuristic default; P3-04 opt-in checkpoint resume with fail-closed validation and restored budget; P3-05 TTL + `saved_at` token validation for the read cache; P3-06 per-hop redirect validation before the next request.
- Focused P3 tests 51 passed; full suite 1378 passed / 56 skipped on disposable PostgreSQL; Ruff, MyPy src + win32 (154 files), lock check and whitespace check pass. OpenAPI spec regenerated.
- P3 is local-only: no commit, push or merge. P4 remains PROPOSED and unstarted.

### P2 delivery closed (2026-11-21)
- PR #15 merged into `main` via squash commit `d350c953edc63c445514f3143d5147197949bbb9`; clean feature commit `2bc5ba055c9ff4f9f468a860ee906501f152bf5d` contained exactly the 13 approved P2-05/P2-06 files.
- The synthetic GitGuardian test fixture was permanently removed from reachable history by consolidating the two P2 commits into one; the fresh PR scan passes. No allowlist or bypass was used. GitGuardian and Python 3.11/3.12/3.13 CI passed before merge.
- Full suite 1346 passed / 56 skipped; Ruff, MyPy src + win32 (154 files) and offline lock check pass. P3/P4 planning remains PROPOSED and unstarted.

### Finalization: P2-05 and P2-06 (2026-11-21)
- P2-05: `ResearchApplication.build_research_agent()` now creates the per-run limiter lazily, closing a concurrency-cap bypass on the control re-run path. Added focused tests for cancellation slot release, `wait_for` timeout slot release, env override/upper bound, bounded control re-run wiring and offline agent-gateway behaviour (13 P2-05 tests total).
- P2-06: fixed invalid histogram exposition (buckets were cumulative at observation and re-accumulated during render); enforced monotonic counters and per-name counter/histogram types; locked `snapshot()`; made disabled registries ignore unknown names; made instrumentation exception-safe for hostile label values and failing metric objects. `adr_model_calls_total` is now incremented once per real provider attempt at `GuardedModelGateway`, with a bounded `kind="model"` label; blocked calls and health checks are not counted. Added eight focused tests (15 P2-06 tests total).
- Verification: focused P2 tests 28 passed; related tests 71 passed / 2 skipped; full suite on a disposable PostgreSQL container **1346 passed, 56 skipped**; Ruff, MyPy `src` + `--platform win32` (154 files) and `uv lock --check --offline` all pass. No P3/P4 scope change, no commit/push/PR.

### Planning: P3/P4 roadmap discovery and documentation (2026-11-21)
- Planning and documentation only — no P3/P4 implementation, and no source, test, dependency, configuration or migration changes.
- Independently verified P2-01 through P2-06 COMPLETE from source, tests, benchmark evidence and git history; the six P2 test files pass locally (44 passed in a combined run).
- No approved P3 or P4 definition previously existed. Documented Phase 9 (P3, tasks P3-01 … P3-06) and Phase 10 (P4, tasks P4-01 … P4-05) as **PROPOSED — NOT APPROVED — NOT STARTED** in `internal-docs/ROADMAP.md` and `internal-docs/TASKS.md`, with dependencies, sequencing, critical path, risks, acceptance criteria and test expectations.
- Preserved all Phase 0–7 history, P1 decisions and approved P2 scope; corrected only stale status wording in `internal-docs/ROADMAP.md`, `internal-docs/TASKS.md`, `internal-docs/PROJECT_STATUS.md` and `docs/TESTING_STRATEGY.md`.
- Git delivery unchanged: no commit, push or PR; all edits left locally for owner review.

### Phase 8 (P2) P2-05 and P2-06 (2026-11-21)
- P2-05 Parallel Model Execution: shared `BoundedModelGateway` with a per-run semaphore and `DEEP_RESEARCH_AGENT_MAX_PARALLEL_MODEL_CALLS` (default 2); ordering, budget charging, retries and timeouts remain those of the wrapped gateway. Mock-only tests and an offline concurrency benchmark recorded.
- P2-06 Prometheus Metrics: opt-in, dependency-free Prometheus text exposition with fixed metric names and allowlisted label values; instrumented operation calls, duration, failures and model-catalog cache hits. No scrape endpoint was added, so the API auth boundary is unchanged.
- Both tasks include authoritative task/status doc updates. No commit or push in this phase.

### Phase 8 (P2) roadmap amendment (2026-11-20)
- Planning/documentation change only — no feature implementation and no P2 task has been started.
- Approved Phase 8 (P2) contract with six registered tasks P2-01 through P2-06, all NOT STARTED: Performance Benchmark Baseline, HTTP Connection Pooling, Vector Search Optimization, RAG Reranking Integration, Parallel Model Execution, Prometheus Metrics.
- P2-01 (deterministic offline benchmark baseline with median/p95 observations) is the proposed first task. Sequential implementation only, via the repository Pull Request workflow.
- Documented that P2-04 (RAG reranking) is independent of P2-03 (vector search), based on the existing `(id, text)` reranker interface in `memory/reranker.py` and the un-reranked candidate fusion in `rag/service.py`.
- Preserved all Phase 0–7 history, acceptance records and P1 PostgreSQL decisions (020–022); added benchmark-first and secure-opt-in-metrics decisions (023–024).

### P1 — Repository-wide PostgreSQL migration (2026-11-20)
- The assistant store, lessons store and span/trace store now use PostgreSQL (same `ADR_DATABASE_URL`); their
  previous local-file adapters, fixtures and connection strings were removed. Legacy path arguments are retained as stable
  logical identifiers mapped to deterministic PostgreSQL schemas; no local database file is created.
- `ADR_TRACE_STORE` now accepts `off | postgres | jsonl`; any other value is rejected at configuration time.
- Added real-PostgreSQL integration coverage for all four stores (CRUD, transactions, constraints, concurrency,
  restart recovery and failure behavior) in `tests/integration/`.
- Existing legacy local database files are never deleted or modified; they remain untouched under `data/`.

### P1 — PostgreSQL-native persistence (2026-11-20)
- **Breaking:** PostgreSQL is now the mandatory database backend for research sessions. `ADR_DATABASE_URL` must be set; the previous local-file repository, fallback paths and in-memory persistence substitutes were removed. Startup fails closed with a credential-free error when configuration is missing or non-PostgreSQL.
- Session checkpoints are written on every orchestrator phase (independent of long-term-memory mode); `GET /research/{id}` recovers evicted sessions from PostgreSQL.
- PostgreSQL driver stack (`sqlalchemy`, `psycopg`) is now a core dependency; the `postgres` extra is a compatibility alias. Configurable pool size/overflow/timeout/recycle and connect timeout.
- Schema DDL is version-controlled in `persistence/migrations.py`: forward-only, idempotent upgrades that never drop or downgrade data.
- Added real-PostgreSQL integration tests (CRUD, restart recovery, transactions, concurrency, pool/failure handling, migrations) and CI service wiring.
- Updated persistence documentation; unrelated local features (assistant store, lessons, span traces) are unchanged.

Phase 6 and phase 7 work (previously two separate "Unreleased" sections) plus the demo-readiness fixes.

### Fixed: demo readiness (2026-11-12)
- Planner task cap (`agent_max_plan_tasks`) now limits only web/topic/source tasks; tasks for attached files are
  never silently dropped (deterministic planner and the LLM planner's output and fallback).
- Dashboard sidebar shows the product name "Agentic Deep Research" and the installed package version
  (`APP_VERSION`) instead of "Deep Research Assistant" / `DEEP_RESEARCH_VERSION`; `.env.example` version is 1.2.0.
- Dashboard default research mode follows `DEEP_RESEARCH_RESEARCH_MODE` until the user saves a choice, and the
  Tools page shows both values when the saved dashboard default differs from the server's configured mode.
- Ruff E702 in `tests/unit/test_persistence_connect_timeout.py`.

### Changed: repository hygiene (2026-11-12)
- Added `.gitattributes` (`* text=auto eol=lf`, binary types) and normalised CRLF/mixed files to LF.
- `.gitignore`: `docs/*.mp4`, `learning-live.json`, `.env.bak*`.

### Added: demo fixes (2026-11-12)
- Validated per-run overrides (`max_research_time_seconds` <= 600 s, `agent_max_plan_tasks` <= 2) on
  `POST /control/runs`, forwarded to queued jobs; global settings are never mutated.
- Step-approval waits no longer consume the research wall-clock budget; agent-phase wrappers no longer double-count
  model calls (provider calls are still metered by the routed gateway); runtime reports list the model ids used and a
  redacted exception message, location and traceback.
- Postgres connect timeout (10 s) with a clear, credential-free error; Streamlit file watcher disabled in the start
  scripts; dashboard header notifications and process indicator, example prompts and tool usage rows.


### Added: agent identity and self-improvement (2026-10-30)
- `config/agent_identity.yaml` + `deep_research.learning.identity`: versioned, human-owned identity (name, role,
  mission, principles, style, changelog) injected into the planner, analysis and writer prompts.
- `deep_research.learning`: post-run reflection (LLM with deterministic fallback) scores each run and writes 1-3
  lessons to a local file lesson store (evidence, run id, confidence, usage count) with secret/PII rejection,
  dedupe, contradiction handling, decay and pruning; tool reliability stats (success rate, latency) re-rank and skip
  live source tools; top-k relevant lessons are injected into the planner prompt. Settings:
  `DEEP_RESEARCH_SELF_IMPROVEMENT`, `..._TOP_K`, `..._MAX_LESSONS`.
- Dashboard: *Identity & Learning* page (identity card, lessons with toggle/delete, tool reliability, run-score chart).
- 22 new tests (`tests/unit/test_learning.py`).

### Fixed and improved (box review, 2026-10-30)
- Independent research tasks run concurrently when step-by-step approval is off (sequential with approval on).
- When another iteration would exhaust the wall-clock budget, the report is written from the evidence gathered so
  far instead of the run failing with no report.
- A research that ends with status `failed` now marks the control run Failed instead of Completed.
- The pgvector probe falls back to the local index when `sqlalchemy` is not installed.
- Start scripts run Python with `-P` so a stale top-level `deep_research/` folder cannot shadow `src/`;
  new `scripts/start-dashboard.sh` for Linux/macOS.
- Dashboard: page switches show one centered spinner with "Loading…"; placeholder
  "Claim based on evidence <id>" rows are hidden.
- Live-mode analysis agent: claims are built from the excerpts actually read (free LLM with validated citations, extractive fallback); no more placeholder claims.
- Tests: 1220 tests (1208 passing, 12 skipped without optional services).

### Fixed (phase 7 C follow-up)
- Span store: span names and error descriptions are redacted like attributes (URL credentials, keys, tokens).
- Span store retention: `ADR_TRACE_MAX_AGE_DAYS` (14), `ADR_TRACE_MAX_RUNS` (500) and
  `ADR_TRACE_PRUNE_INTERVAL_SECONDS` (3600) prune whole runs from the span store and the JSONL files. Pruning runs at
  startup and then periodically on write.
- Neo4j sync replaces each synced run's edges in one transaction: relationships carry per-run lists, so a run's
  stale `contradicts` and `cites` edges, and any edge left with no run, are deleted. Other runs are untouched.
- Failed and stopped runs show the trace timeline (report page and live run view).

### Added
- GraphRAG (off by default): the knowledge graph gains entity nodes (`mentions`) and claim `contradicts` edges.
  `deep-research graph-sync` and `ADR_GRAPH_AUTO_SYNC` MERGE runs into Neo4j idempotently (uniqueness
  constraint, run lists unioned). `ADR_GRAPH_RAG=true` expands the report chat's hybrid hits through
  contradicting, shared-source and shared-entity claims, weighted by `ADR_GRAPH_WEIGHT`, with citations kept
  valid. It falls back to the local graph when Neo4j is not configured or not reachable. The compose neo4j
  service has heap and page-cache limits.
- Per-run trace timeline (off by default): `ADR_TRACE_STORE` stores redacted spans per control run
  id (`ADR_TRACE_DIR`). The report page has a **⏱ Trace** waterfall tab showing names, durations, attributes and
  errors. Works with or without the OTLP/console exporter.

### Fixed
- Media SSRF: caption URLs from yt-dlp info, the extractor's own requests, the chosen media URLs and the final URL
  after redirects now all pass the public-address check (validating `YoutubeDL.urlopen`, native downloaders forced).
- Media transcription API: the `:free` model suffix only counts on OpenRouter; other hosts must be local.
- Malformed json3 captions (non-object JSON, bad `events`/`segs`, non-numeric times) raise `MediaError`, so the
  transcription fallback runs instead of crashing.
- Transcription timeouts stop the work: faster-whisper checks a cancel flag between segments, the API client
  uses an httpx timeout and checks the flag, and transcription runs on a bounded 2-thread pool.
- docs/SCALE.md section 9 lists `ADR_MEDIA_API_MODEL`, `ADR_MEDIA_API_KEY`, `ADR_MEDIA_WHISPER_DEVICE` and
  `ADR_MEDIA_WHISPER_COMPUTE_TYPE` individually.
- RAG chunks now have a hard `ADR_RAG_CHUNK_WORDS` cap: text without sentence breaks (lowercase, unpunctuated,
  Telugu and other scripts) is split into overlapping word windows instead of one unbounded chunk.
- The missing-embeddings hint now says `pip install -e '.[rag]'` (was `.[memory]`).
- Reports that produce 0 chunks still record their hash (`docs.json` / `adr_rag_docs`), so `rag-backfill`
  counts them as up to date instead of re-chunking every time; `--force` still re-processes them.

### Added
- **Report RAG (optional, off by default):** `ADR_RAG_ENABLED=true` gives the report follow-up chat and the
  Knowledge Base memory search hybrid retrieval: report body, claims and cited source excerpts are chunked
  (heading-aware sentence windows with overlap, `[n]` citations kept), embedded with a free model (local
  `all-MiniLM-L6-v2` by default, or an OpenAI-compatible endpoint limited to `:free`/localhost models), stored
  in pgvector (`adr_rag_chunks`, when `ADR_DATABASE_URL` is set and the extension exists) or a local
  FAISS/numpy store, and ranked by BM25 + vector reciprocal rank fusion. Chat answers keep their citations
  and still refuse unsupported questions; without the `rag` extra it falls back to word overlap.
- `deep-research rag-backfill [--runs-dir PATH] [--force]` indexes reports saved before RAG was enabled.
- `rag` extra (`sentence-transformers`, `faiss-cpu`, `numpy`).
- **Audio/video/YouTube analysis (optional, off by default):** `ADR_MEDIA_ENABLED=true` + the `media` extra
  (`faster-whisper`, `yt-dlp`, `av<16`) adds the `media_analyzer` tool and a new `media` attachment kind.
  YouTube links use existing captions first (yt-dlp; manual, then original auto captions), else the audio is
  downloaded and transcribed; uploads are transcribed locally with faster-whisper or a free/local
  OpenAI-compatible `/audio/transcriptions` server. Video keyframes (ffmpeg, PyAV fallback) are captioned by the
  configured free vision model. Transcript windows and frame captions become cited evidence labelled `mm:ss`
  (`Title (attached video, at 01:15)`, YouTube deep links with `&t=`), and flow into report RAG with their
  timestamps. Missing dependencies, ffmpeg or a vision model give a clear message instead of a result.
- Dashboard: the "coming soon" Audio/Video rows, Videos counters and toggle now show the real media state;
  New Research accepts MP3/WAV/M4A/OGG/FLAC/MP4/WEBM/MOV/MKV uploads and YouTube/Vimeo links (refused with the
  reason when media analysis is off); citations show `at mm:ss`. The CLI `--file` accepts the same.

### Changed
- Compose Postgres is now `pgvector/pgvector:0.8.7-pg16-bookworm` (PostgreSQL 16.15 + pgvector, pinned by
  digest) instead of `postgres:16.15-alpine`; the PG16 volume keeps working. Run the one-time `REINDEX` in
  docs/SCALE.md on an existing volume (musl -> glibc collation).

### Changed (phase 6: step-by-step approval)
- **Step-by-step approval** ("Asks for your OK before each important step") is now one setting, off by default:
  the toggle in Settings -> Approval policy is saved by the control API in `control_settings.json` (survives
  restarts), New Research has a per-run checkbox that defaults to it, and the run page shows the state.
  Initial default: `DEEP_RESEARCH_APPROVAL_MODE` from the environment or `.env` (precedence: saved value, then env/.env, then off).

### Fixed
- `control_settings.json` holding valid non-object JSON (`42`, `true`, `null`, `[]`, a string) no longer causes a 500; it is treated as empty. `approval_mode` / `auto_approve_low_risk` are parsed strictly: JSON booleans, or the strings true/false (also 1/0, yes/no, on/off, any case); anything else falls back to env/.env (approval) or off.

### Removed
- The General-tab toggle "Step-by-step approval on by default". It was a dashboard-only preference that defaulted
  to ON. Its `step_approval` key in the dashboard preferences file is now ignored (left in place, not migrated);
  use the Settings toggle instead.

## [1.0.0] - 2026-10-24

### Added
- LLM planning and evaluation agents, each with a deterministic fallback for every decision. Added an optional human-in-the-loop step gate.
- A supervised-control API (`deep-research-control`, 127.0.0.1 only, bearer token). It covers run lifecycle, step approve, reject and retry, an audit log, and write-only masked keys.
- A plain-text log format, secret redaction, safe 422 responses, HTTP and crash context in logs, and research lifecycle events.
- ZetaCell demo data with 24 ready-made requests (research, control and error cases).

### Changed
- Offline report titles now use the research objective instead of the request UUID.
- Version 1.0.0. The LICENSE and package author are now Attota Leelaissak. `DEEP_RESEARCH_CONTROL_TOKEN` is documented in `.env.example`.
- Policies, decisions, architecture and the testing strategy moved under `docs/`. Internal phase notes moved out of the repo. Screenshots were refreshed under `docs/images/`. The live-mode reference moved to `docs/LIVE_MODE.md`, and the README was rewritten.

## [Unreleased before 1.0.0]

### Changed (breaking)
- The old project acronym is gone everywhere. The settings env prefix is now `DEEP_RESEARCH_`, so rename the variables in an existing `.env`. The free-model cache dir is now `~/.cache/deep_research/` (`%LOCALAPPDATA%\deep_research\` on Windows). The demo command is `deep-research-demo`, the Docker image is `deep-research`, and the container user is `appuser`.
- Added `docs/SETUP_WINDOWS.md`.

### Fixed / improved (full polish)
- The free-model selection now persists across restarts. On first run the app discovers the OpenRouter `:free` models and probes the top-ranked text and vision models concurrently (tiny prompt, short timeout). If no model of a kind works, it probes the next batch, up to 3 batches. The fastest working model per kind is selected, and the selection, ranked lists, probe results and a timestamp are saved as JSON in the per-user cache dir (`DEEP_RESEARCH_OPENROUTER_MODEL_CACHE_PATH`, `off` to disable). The API key is never written. The file is reused for 6h; after expiry the app re-discovers and re-probes automatically.
- Fallback now also covers 200 responses with an error body, and null or empty content (reasoning models that run out of budget). Failed models are demoted.
- Attached PDFs and images are processed before web tasks. Their text is split into page chunks, and the most relevant chunks are fed to every section's synthesis as primary sources, numbered ahead of web results and cited as `user attachment`. Sections still complete from the attachments alone if web search is blocked.
- Scanned or image-only PDFs no longer fail the run. The result carries the note `no extractable text`, the page count, metadata and an embedded-image inventory, plus free-vision descriptions of the first page's images when a vision model is available.
- Report headings are concise, keyword-based sections (Fundamentals / Benefits / Risks / ...) instead of the repeated question. Each section has an aspect-scoped search query and LLM focus. Full-width `【n】` citations and exotic spaces are normalised.

### Fixed (live mode, real world)
- Automatic runtime free-model selection: OpenRouter `/models` catalog (6h cache, refresh on failure), `:free` filtering, separate text/vision ranking, demotion of failed models, fallback on 403/404/408/429/5xx. `DEEP_RESEARCH_OPENROUTER_MODEL=auto` is the default; pinned `:free` ids are tried first.
- Web search: DuckDuckGo 202/challenge pages count as failures. Search now tries a no-key chain automatically: Tavily (only with a key) → DDG HTML → DDG Lite → Wikipedia full-text → DDG Instant Answer. The planner no longer adds a 'latest' prefix.
- Live reports now include the LLM syntheses with report-wide `[n]` citations that link to real source URLs, plus `models_used`.

### Fixed (post-Phase 7)
- Restored modules imported by `provider_wiring.py` but never committed (`core/free_model_guard.py`, `models/guarded_gateway.py`, `models/providers/openrouter_gateway.py`); `audio_transcription_tool` and `provider_wiring` previously failed with `ModuleNotFoundError`
- Added a `transcribe()` interface on `ModelGateway` (fails closed by default) and `ModelRequest.audio_data`; added provider credential settings; added `httpx` as a runtime dependency
- Replaced the bare `NotImplementedError` in `STTProvider.transcribe` with a structured `ModelError` so the router falls back cleanly
- MyPy strict passes again (the 26 errors left by "fix: resolve pre-existing mypy typing errors" are resolved)
- Removed the Starlette/httpx `TestClient` deprecation warning by testing the API through `httpx.ASGITransport`

### Added (post-Phase 7)
- Offline tests for the free STT router, providers, guard, guarded gateway, wiring and `AudioTranscriptionTool`
- Live research mode (`DEEP_RESEARCH_RESEARCH_MODE=live`, default `offline`): `LiveResearchAgent` with DuckDuckGo HTML (free) or Tavily search, SSRF-guarded size-capped page fetch, and cited LLM synthesis through the free-model-guarded OpenRouter gateway with snippet fallback
- `PdfReaderTool` (pypdf) and `ImageAnalysisTool` (Pillow + optional `:free` OpenRouter vision description) with size/page/pixel limits and safe errors; research submissions accept up to 5 PDF/image `attachments`, each routed to its own task
- Python 3.11/3.12/3.13 support and CI matrix; Dockerfile and `.dockerignore` (uvicorn, non-root, healthcheck)

### Removed
- Duplicate root-level `master_architecture.png.png` (identical to `docs/architecture/master_architecture.png`)

### Added
- Phase 7 full-stack offline integration coverage across orchestration, persistence, recovery, context construction, runtime controls, reporting, and provenance identifiers
- Adversarial tests for bounded input, secret-like metadata, credential-bearing URLs, sanitized tool failures, bounded session retention, and demo-batch exhaustion
- Shared application/infrastructure sensitive-data path detection that never returns discovered values
- Installable `deep-research-demo` command with bounded zero-network release scenarios
- GitHub Actions pytest/Ruff/MyPy quality gate, MIT license, contribution guide, security-reporting policy, and resume-ready project entry
- Phase 6 session-scoped execution harness with explicit retry, timeout, budget, emergency-stop, and normalized-failure contracts
- Deterministic exponential backoff, bounded transient retries, and independent retry/research-iteration accounting
- Tool/model request limits, measurable token limits, external-API limits, and wall-clock enforcement
- Provider-neutral ordered model routing with transient timeout/connection fallback
- Sanitized runtime event observation plus persistence-safe usage and failure reports
- Bounded research submission and result lookup FastAPI endpoints
- Phase 6 deterministic tests for success, failures, exhaustion, timeouts, budgets, routing, persistence, context, provenance, and API integration
- Phase 5 provider-independent persistence and versioned research-session snapshots
- Transactional local-file persistence adapter with deterministic schema initialization
- Bounded durable research memory with lexical relevance ordering and full provenance
- Deterministic context builder with explicit character and item limits and selection traces
- Optional orchestrator checkpoints, context-aware agent calls, and session reconstruction
- Phase 5 tests for CRUD, round trips, provenance, immutable history, secret rejection, retrieval quality, context limits, recovery, and persistence failures
- Phase 4 bounded research state graph with validated transitions and terminal states
- Per-iteration evaluation/reflection history with normalized evidence gaps
- Deterministic gap-driven replanning and executable research tasks
- Phase 4 workflow coverage for completion, replanning, blocking, failure, and iteration exhaustion
- Phase 1 core foundation: configuration, domain contracts, API foundation, testing foundation
- Implemented FastAPI application with health, ready, and version endpoints
- Added comprehensive test suite (unit tests for configuration, evidence, research requests, tasks, and API endpoints)
- Fixed all Ruff linting errors
- Fixed all mypy typing errors
- Added .env.example with placeholders
- Ensured .env is ignored by .gitignore
- Synchronized documentation (README, PROJECT_STATUS, TASKS, DECISIONS)
- Verified no secrets committed, no external service required for Phase 1
- Initial project structure
- Master architecture image copied to docs/
- Authoritative documentation files (README, PROJECT_RULES, ROADMAP, ARCHITECTURE, PROJECT_STATUS, TASKS, DECISIONS)
- Phase 0 planning documents

### Changed
- Phase 7 metadata validation now forbids unknown fields, null objectives, more than 50 metadata items, long keys/values, non-finite numbers, and secret-like field names
- Domain timestamps now default to timezone-aware UTC values and legacy Pydantic class configuration was removed
- Citation identifiers now reject blank values
- Project packaging now uses one authoritative `pyproject.toml` configuration and the real repository URLs
- Orchestrator agent invocations optionally pass through the Phase 6 harness while preserving legacy direct invocation
- Deterministic web-search output now supplies stable evidence/source identifiers for the zero-network product API
- Environment settings now expose every repository-defined Phase 6 cost and execution control
- Research agent contracts accept an optional bounded `AgentContext` while retaining existing call behavior
- Repeated evidence, source, and task identifiers are deduplicated before entering active state
- Successful research runs now become `completed` after report generation
- Orchestration accepts both mapping-based and typed Pydantic tool outputs from Phase 3
- Evaluation decisions and confidence values are validated at their contract boundary
### Fixed
- Deterministic tool failures no longer include raw exception messages in result/error surfaces
- Removed project-owned Pydantic V2 and naive-UTC deprecation warnings from the validation suite
- Mutable model/tool request defaults now use independent factories
- Persistence failures now terminate a configured workflow once instead of escaping into an unbounded research path
- Corrected mutable-state test captures that obscured iteration-specific feedback
- Removed an unavailable analysis tool assignment from deterministic research plans
