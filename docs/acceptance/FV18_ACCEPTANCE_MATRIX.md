# FV-18 Final Acceptance Matrix — final

- **Main SHA (verified):** `6babe18` (`origin/main`, fetched and confirmed 2026-12-11); includes PRs #84, #85, #86 and #83 after the earlier FV work.
- **Date:** 2026-12-11 (documentation reconciliation; the FV verification evidence below remains dated historical evidence).
- **Hardware / OS:** Windows 11 host, x86_64; 11th Gen Intel Core i3-1115G4 @ 3.00 GHz (2 cores / 4 logical). PostgreSQL 16.15 + pgvector 0.8.7 is the canonical test stack; only the safe test target was used (never port 5434 / `adr_test_v2`).
- **Python / venv:** 3.12.10 in **this worktree's own `.venv`** (`uv sync --frozen --extra test`; no `PYTHONPATH` to the main repo). `git diff --exit-code uv.lock pyproject.toml` passed.
- **Source (canonical FV definitions):** owner brief 2026-12-06. FV-01/02/03 = tenant context, run ownership, RBAC, artifact scoping; FV-04 = HNSW migration + query cast; FV-07 = retrieval metrics; FV-10 = source deduplication (independent validation); FV-12 = canonical test baseline; FV-13 = documentation reconciliation. FV-14/16/17/18 and the removal of FV-05/15 are from the same owner brief stream. The repository itself still contains no FV task register.
- **Scope:** Group D final — FV-01..FV-18 verification, documentation reconciliation, canonical full-suite baseline, and final acceptance matrix. No PR merge, tag, demo or FV-11 gate change was performed.
- **Evidence convention:** `EVIDENCE` = command + observed result / file:line / commit / PR actually checked. `ASSUMPTION / GAP` = anything not independently re-executed or not defined in the repo. No test is claimed as run unless its command and count appear below.
- **DB test lock:** DB-touching runs used `C:\Users\leela\.adr-locks\pytest`; Part 1b used `owner.txt = FV-18-1b` (160 passed), and the final full suite used `owner.txt = FV-18-2` with 60 s retries and a 60 min cap. Both lock folders were removed by their own owners (verified `LOCK_RELEASED`).

## Matrix

| FV | Requirement (one line, owner brief 2026-12-06) | Status | EVIDENCE (code / test / doc / commit / PR) | ASSUMPTION / GAP |
|---|---|---|---|---|
| FV-01 | "Tenant context is bound from verified identity on control-plane routes; never unscoped fallback." | PASS | CODE `src/deep_research/control/api.py:97-132`, `:279-283`, `:555-567`; TEST `uv run --no-sync pytest -q tests/unit/test_step2_rbac_routes.py tests/unit/test_tenancy.py tests/unit/test_control_run_ownership.py tests/unit/test_engineering_report_share.py tests/unit/test_demo_compose_roles.py` → **158 passed in 41.96s** under lock `FV-18-1b`. Tenant-context nodes: `test_tenancy.py::test_tenant_context_require`, `::test_token_tenant_identity_parsing_and_authorization`, `test_control_run_ownership.py::test_audit_log_stamps_bound_tenant`, `::test_create_stamps_owner_from_verified_context_not_client`, `test_step2_rbac_routes.py::test_enforce_permission_lost_context_fails_closed`, `::test_tenant_token_without_membership_is_denied_on_control`. Also included in the final full suite. | No production-exercised tenant provisioning; control tests use stubbed membership. |
| FV-02 | "Control-plane mutations check run ownership; foreign runs return 404 without disclosure." | PASS | CODE `src/deep_research/control/api.py:461-471`, `:504-520`; TEST same 158-test command as FV-01. Ownership nodes: `test_control_run_ownership.py::test_owner_can_resume_own_run`, `::test_same_tenant_admin_can_resume_other_users_run`, `::test_foreign_run_mutation_is_404_without_disclosure[...]`, `::test_foreign_run_steps_are_undisclosed[...]`, `::test_tenant_admin_approvals_foreign_run_is_404`. | Same shared run; no live production exercise. |
| FV-03 | "RBAC roles and artifact scoping restrict read/mutate routes by tenant and role." | PASS | CODE `src/deep_research/control/api.py:279-288`, `:406-419`, `:461-481`; TEST same 158-test command. RBAC nodes: `test_step2_rbac_routes.py::test_enforce_permission_matrix[...]`, `::test_viewer_cannot_create_research_and_no_run_starts`, `::test_viewer_cannot_run_run_mutations[...]`, `::test_below_admin_cannot_use_admin_routes[...]`, `::test_below_admin_cannot_manage_shares[...]`; `test_tenancy.py::test_role_rank_order`, `::test_has_permission`, `::test_removed_permissions_fail_closed`. Artifact nodes: `test_control_run_ownership.py::test_artifact_store_receives_tenant_id`, `::test_tenant_admin_cannot_save_artifact_for_foreign_run[...]`, `::test_tenant_admin_saves_artifact_for_own_tenant_run`, `::test_legacy_artifact_save_unchanged`, `test_engineering_report_share.py::test_create_share_defaults_to_fragment_path_with_legacy_compat_key`. | All four sub-areas have named tests; share-link tests are role-gated, not a tenant-bound share store. |
| FV-04 | "HNSW migration and query cast: partial pgvector HNSW index at 256 dimensions with a cast that resolves in the extension's schema." | PASS | CODE `alembic/versions/0007_hnsw_rag_embedding.py:68-117`, `src/deep_research/rag/pg_store.py:85-92` (schema-derived `<=>`/`vector_dims`), `:164-179`; TEST `tests/integration/test_hnsw_index.py::test_hnsw_index_is_present_and_used`, `::test_ann_recall_matches_exact_search` → **2 passed in 18.17s** under lock `FV-18-1b`; also in the final full suite. **Test-harness fix:** `tests/integration/test_hnsw_index.py:84-95,140-146` replaced hardcoded `public.<=>`/`public.vector_dims` with the extension schema derived from `vector_type` — production code already did this, so no app change and no weakened assertion. No migration was run manually; the test applies Alembic only to its own isolated schema. | Defect was in the test harness, not the application. Extension schema is discovered at runtime, not assumed to be `public`. |
| FV-05 | "Removed from scope by owner brief; no canonical requirement in this checkout." | OUT OF SCOPE | Only repo trace is `tests/unit/test_control_run_ownership.py:1` docstring `ADR-FV-01/02/03/05`; `rg -n -i -F "FV-05" . -g "*.md"` → no matches. | Removal source is the owner brief, not a repo record. |
| FV-06 | "Real-world labelled retrieval benchmark on a BEIR SciFact subset with fixtures, metrics and determinism." | MERGED (verified on main) | PR #62 merge `f9d30f9`, feature `1789846`; TEST `tests/unit/test_fv06_real_retrieval.py` present on `origin/main`; DOC `docs/benchmarks/REAL_WORLD_RETRIEVAL_EVALUATION.md`. | Key test existence verified; not separately re-executed. |
| FV-07 | "Deterministic offline retrieval metrics (BM25 / vector / hybrid / GraphRAG) with precision and latency columns and no live calls." | PASS | CODE `scripts/eval_retrieval.py`, `src/deep_research/rag/`; TEST `uv run --no-sync pytest -q tests/unit/test_eval_retrieval.py` → **9 passed in 5.13s** (pure unit), incl. `test_evaluate_is_deterministic`, `test_evaluate_scores_every_mode_or_reports_skip`, `test_every_qrel_id_exists_in_corpus_and_queries`, `test_script_runs_end_to_end`; DOC `docs/benchmarks/RETRIEVAL_EVAL.md`. | Published metric values are historical documentation; determinism/schema were tested, not a fresh benchmark table. |
| FV-08 | "Structured document ingestion: PDF classification, native extraction, tables, figures, OCR adapter and retrieval chunks." | MERGED (verified on main) | PR #64 merge `395fb7b`, feature `2a58866`, bench refresh `189364e`; TEST files on main: `tests/unit/test_fv08_classify.py`, `test_fv08_extract.py`, `test_fv08_ocr.py`, `test_fv08_figures_tables.py`, `test_fv08_chunks.py`, `test_fv08_bench.py`; DOC `docs/architecture/DOCUMENT_INGESTION.md:1`. | OCR CER/WER MEASURED (synthetic fixtures, rapidocr-onnxruntime): mean CER 0.1147, median 0.1346, WER mean 0.8021, median 1.0000 (raw, primary) — see docs/benchmarks/results/ocr_accuracy.json. |
| FV-09 | "Additive audio/video understanding with honest adapters and a unified timeline producing retrieval chunks." | MERGED (verified on main) | PR #66 merge `9247dd0`; TEST `uv run --no-sync pytest -q tests/unit/test_fv09_audio_video.py` → **49 passed in 4.43s** (Part 1b run). `src/deep_research/audio_video_ingest/media_probe.py:205` rename `container` → `container_name` is now on main via PR #68; this merge kept main's identical version. | WER only claimed with a reference transcript; no live media engine exercised. |
| FV-10 | "Source deduplication (independent validation): multi-signal exact dedup with an honest, deterministic benchmark." | PASS | CODE `src/deep_research/verification/source_dedup.py:54`; TEST `uv run --no-sync pytest -q tests/unit/test_source_dedup.py` → **6 passed in 4.09s** (pure unit), incl. `test_identical_urls_group_with_representative_retained`, `test_cross_domain_copy_groups_by_content_without_merging_distinct_sources`, `test_contradicting_sources_are_not_silently_merged`, `test_report_integration_and_fail_safe`; DOC `docs/benchmarks/SOURCE_DEDUP.md:1`. | Repo benchmark numbers not re-measured here. |
| FV-11 | "Deterministic fail-closed publication gate for claim → evidence → source with five canonical statuses, without weakening H5." | MERGED (verified on main) | PR #65 merge `f61cda1`, feature `4d60a32`; CODE `src/deep_research/verification/publication_gate.py:1,45`, `src/deep_research/core/agents/report_agent.py:370-386`; TEST `tests/unit/test_fv11_publication_gate.py` present on main; DOC `docs/architecture/CITATION_EVIDENCE_GATING.md` plus the Part 1 note line. | Offline/demo reports remain BLOCKED by design; gate/H5 unchanged. |
| FV-12 | "Canonical test baseline: verified full-suite counts, environment, and REPORTED-vs-VERIFIED classification." | PASS | **Historical baseline (not current):** main SHA `3521ac496e327b45f616cd54db48407b4a1f2f76`, date 2026-12-07, **2625 passed, 64 skipped, 0 failed, 0 errors, 5 warnings in 271.97 s (0:04:31)**; `ADR_REQUIRE_PG=1`, real PostgreSQL + pgvector, worktree-owned `.venv`, no `PYTHONPATH`; precheck `URL: OK`, `PGVECTOR: OK`, `ALEMBIC_HEAD: OK`; lock `FV-18-2`, released. DOC `docs/testing/CANONICAL_TEST_REPORT.md:1` retains the earlier 2026-12-06 count as dated evidence. The current suite count was not rerun for this documentation update. | This historical run used the `test` extra only, so optional-feature skips were higher (64) than the all-extras baseline (10); skips are reported as skips, not passes. |
| FV-13 | "Documentation reconciliation: docs agree with code, scope, counts and links." | PASS (FIXED; historical review) | At the 2026-12-07 FV-13 review, static `def test_` count and README Snapshot were both **2091**. This is historical evidence only; this 2026-12-11 documentation update did not recount the suite or validate the current README count. The earlier link scan found no missing local links; SQLite appeared only as ruff bans; no 100–1000-user or cloud-provisioning claim was found. | Historical `docs/audit/` snapshots and dated FV-13 checks are preserved as evidence; they are not current checks. |
| FV-14 | "Local performance and reliability baseline." | MERGED (verified on main) | PR #68 merge `3521ac4`, head `6397743`; key artifacts on `origin/main`: `tests/unit/test_fv14_local_reliability.py`, `scripts/bench_local_reliability.py`, `docs/benchmarks/LOCAL_PERFORMANCE_RELIABILITY.md`, `docs/benchmarks/results/local_reliability.json`. Focused FV-14/FV-16/benchmark/README-count run in PR #68: **27 passed**; FV-14 tests are included in the final full suite. | Single-laptop baseline; not a capacity claim. `adr_test_v2` is pre-existing from `32667a5` and untouched. |
| FV-15 | "Removed from scope by owner brief; no canonical requirement in this checkout." | OUT OF SCOPE | `rg -n -i -F "FV-15" . -g "*.md"` → no matches; no code/test/doc located. | Removal source is the owner brief, not a repo record. |
| FV-16 | "Portable installation and self-hosted deployment profiles." | MERGED (verified on main) | PR #67 merge `9da3261`; key artifacts on `origin/main`: `tests/unit/test_fv16_install.py`, `docker-compose.selfhost.yml`, `docs/deployment/INSTALLATION_GUIDE.md`, `docs/deployment/SELF_HOSTED_DEPLOYMENT.md`, `docs/deployment/CLOUD_DEPLOYMENT_PROFILES.md`, `scripts/install/install-local.ps1`, `scripts/install/install-local.sh`. FV-16 tests included in the final full suite. | AWS/Azure files are documentation/templates only, not cloud provisioning. |
| FV-17 | "Dependency and container security audit with documented high findings and remediation proposal (analysis only)." | MERGED (verified on main) | PR #63 merge `f19ce22`, docs commit `e1f0988`; DOC `docs/security/DEPENDENCY_SECURITY_AUDIT.md:1`, `docs/security/CONTAINER_FINDINGS_REMEDIATION.md:1` on main. | Documentation/analysis only; no new scan or dependency change. |
| FV-18 | "Final acceptance matrix covering FV-01..FV-18 with status, evidence, assumptions and limitations." | FINAL (this file) | This matrix is present on `origin/main` at `6babe18` (verified 2026-12-11); earlier matrix work was merged via PRs #69/#70. | Engineering acceptance was recorded by owner on 2026-12-07 (see Overall verdict); portfolio acceptance remains **PENDING OWNER APPROVAL**; production/SaaS release is out of scope. |

## FV-13 change log (before -> after)

1. `docs/architecture/AI_PROVIDER_ARCHITECTURE.md:3`, `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:3`, `docs/architecture/MULTI_TENANT_ARCHITECTURE.md:3`, `docs/architecture/PRODUCT_VISION.md:3`, `docs/policies/PROVIDER_SELECTION_AND_SPENDING_POLICY.md:3`, `docs/project/IMPLEMENTATION_AUTHORIZATION_READINESS.md:3`, `docs/project/IMPLEMENTATION_GAP_PLAN.md:3`, `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md:3`, `docs/project/NINE_FEATURE_DEPENDENCY_MAP.md:3`, `docs/project/NINE_FEATURE_IMPLEMENTATION_PLAN.md:3`, `docs/project/PHASE1_REVISED_IMPLEMENTATION_SEQUENCE.md:3`, `docs/project/PHASE4_READINESS_REPORT.md:3`: `(proposed edit; apply only via the approved OpenCode task)` -> `(applied)`; `Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*.` -> merged/unit-verified status. Reason: U-5 was applied and F7/P0 code is on main.
2. `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:16` (was 14): `RetrievalEngine — exact cosine. **Missing:** HNSW + hybrid strategies (F5).` -> `exact cosine plus a partial HNSW index (Alembic 0007, 256-dimension rows) and deterministic hybrid/GraphRAG evaluation (FV-04/06/07).`
3. `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:17` (was 15): `TenantContext — exists, uncommitted, pending independent review + owner acceptance` -> `merged on main and enforced by tenant-bound tokens and RBAC (FV-01/02/03).`
4. `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:23`: `(F7 — exists, uncommitted, pending independent review + owner acceptance.)` -> merged and unit-verified wording.
5. `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:30`: `Tenant-scoped paths in SaaS.` -> `Tenant-scoped paths in self-hosted tenant-bound mode.`
6. `docs/architecture/DUAL_DEPLOYMENT_ARCHITECTURE.md:49` (was 41): `Most F1–F9 items are not yet implemented; this Phase 1 is assessment only.` -> current-status pointer to this matrix.
7. `docs/architecture/MULTI_TENANT_ARCHITECTURE.md:5`: `Current state (Phase 3 — EXISTS, UNCOMMITTED; pending independent review + owner acceptance)` -> `Current state (merged on main; unit-verified under FV-01/02/03)`.
8. `docs/architecture/MULTI_TENANT_ARCHITECTURE.md:7`: uncommitted F7 summary -> merged/unit-verified summary with production-exercised RLS and live-provisioning caveats.
9. `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md:23-24`: F5 `NOT IMPLEMENTED ... No HNSW/IVFFLAT index or migration` -> `IMPLEMENTED (FV-04/06/07)`.
10. `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md:30`: F7 `EXISTS — UNCOMMITTED` -> `MERGED ON MAIN`.
11. `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md:33`: F8 `PARTIALLY IMPLEMENTED` -> `MERGED (FV-08/09); optional engines unverified`.
12. `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md:40-43`: summary counts updated (F5/F7/F8 merged; F9 removed).
13. `docs/ROADMAP_TO_CODE.md:154`: HNSW "recall/latency evidence absent" -> merged FV-04/06/07 note.
14. `docs/project/NINE_FEATURE_DEPENDENCY_MAP.md:7`: F7 uncommitted -> merged on main.
15. `docs/project/PHASE4_READINESS_REPORT.md:14`: F5 not implemented -> implemented (FV-04/06/07).
16. `docs/project/PHASE4_READINESS_REPORT.md:148`: F7 uncommitted -> merged with production-unverified caveats.
17. `docs/project/CAPABILITY_MATRIX.md:31` and `:131`: HNSW/IVFFLAT not implemented -> PARTIAL (FV-04/06/07); IVFFLAT still absent.
18. `docs/architecture/FINAL_SYSTEM_ARCHITECTURE.md:137` and `:149`: no HNSW index/migration -> optional partial HNSW verified under FV-04.
19. No change was needed for: SQLite (only ruff bans), user-count/cloud-provisioning claims, broken local links, FV-11 gate/demo. README Snapshot was 2091 at that time; recounted to 2109 in this worktree (see README.md).

## OCR CER / WER

- The optional `ocr` extra (rapidocr-onnxruntime plus pytesseract fallback) already existed on `origin/main`; this PR adds no dependency changes — `pyproject.toml` and `uv.lock` are byte-identical to main — and only adds the benchmark, fixtures and docs.
- Importability check in the test Python: `rapidocr_onnxruntime` reported `True` under `extra == 'ocr'`.
- **MEASURED (synthetic fixtures):** 12 pages generated under `tests/fixtures/ocr/`, measured with `rapidocr-onnxruntime>=1.2`.
  - mean CER 0.1147, median CER 0.1346
  - mean WER 0.8021, median WER 1.0000 (raw; engine drops spaces between words)
  - per-page runtime ~1.2–2.1 s (measured wall clock; per-page table in OCR_ACCURACY.md, per-page rows in JSON)
- Root cause of raw WER median 1.0: each page yields a single box whose text concatenates words without spaces — real engine behavior, not a bug in our join code.
- Limitations: synthetic fixtures only (English text, no handwriting, no real scanned documents) — see `docs/benchmarks/OCR_ACCURACY.md` and `docs/benchmarks/results/ocr_accuracy.json`.

## Gates and canonical suite

| Gate | Command | Result |
|---|---|---|
| Ruff | `uv run --no-sync ruff check .` (worktree `.venv`, no `PYTHONPATH`) | All checks passed |
| MyPy (default) | `uv run --no-sync mypy src` | Success: no issues found in 234 source files |
| MyPy (win32) | `uv run --no-sync mypy --platform win32 src` | Success: no issues found in 234 source files |
| Lock + precheck | lock `FV-18-2`; read-only TEST DB check in the same Python | `URL: OK`, `PGVECTOR: OK`, `ALEMBIC_HEAD: OK` |
| Full suite | `ADR_REQUIRE_PG=1 uv run --no-sync pytest -q` (one run) | **2625 passed, 64 skipped, 0 failed, 0 errors**, 5 warnings, 271.97 s (0:04:31); lock released |

## Decisions made

- FV-04 was a test-harness defect (hardcoded `public` schema); production code already derived the extension schema, so only the test was fixed and assertions were preserved.
- This worktree's own `.venv` was completed with `uv sync --frozen --extra test`; `uv.lock` and `pyproject.toml` remained byte-identical.
- The `media_probe.py` rename from Part 1b was identical to main's fix after PR #68, so main's version was kept with no behaviour change.
- FV-13 reconciled active docs and preserved historical audit snapshots; the README Snapshot was 2091 at the 2026-12-07 check and was later recounted to 2109 in that earlier worktree. Both figures are historical and were not rechecked in this update.
- FV-12 is now PASS from this suite; skips are reported as skips, not passes.

## Overall verdict

Engineering Acceptance = ACCEPTED by owner (Leela) on 2026-12-07, based on canonical suite 2625 passed / 64 skipped / 0 failed / 0 errors and PR #69 CI.

Portfolio Acceptance = PENDING OWNER APPROVAL (deferred by owner).

Production/SaaS Release = OUT OF SCOPE

FV-01/02/03, FV-04, FV-07, FV-10, FV-12 and FV-13 are PASS; FV-06/08/09/11/14/16/17 are merged and verified on main; FV-05/15 are out of scope. Engineering acceptance is recorded above; portfolio acceptance remains pending and production/SaaS release is out of scope.

## Known limitations

1. OCR CER/WER MEASURED (synthetic fixtures): mean CER 0.1147, median CER 0.1346, mean WER 0.8021, median WER 1.0000 (raw, primary; single box per page drops spaces) — see `docs/benchmarks/OCR_ACCURACY.md` and `docs/benchmarks/results/ocr_accuracy.json`. Real-document OCR benchmark deferred per owner decision.
2. Offline/demo reports without verified citations remain intentionally BLOCKED by the FV-11 fail-closed publication gate; this is by design, not a defect.
3. GitGuardian false positives on PR #68 (placeholder credentials and a local benchmark token) are pending cleanup; no secret values are printed here.
4. This full-suite run used the `test` extra only, so optional-feature skips are higher than the all-extras historical baseline; all skips are reported, none counted as passes.
5. FV-05 / FV-15 were removed by owner brief; the canonical removal record is external to the repository.

## Owner decisions pending

- Engineering acceptance — recorded by owner on 2026-12-07 (see Overall verdict).
- Portfolio acceptance approval.
- GitGuardian false-positive cleanup ownership (placeholders and local benchmark token).
