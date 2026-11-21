# Project Status

## Current Phase

Phase 8 (P2) — Performance and Scalability (APPROVED; **P2 DELIVERY CLOSED 2026-11-21**). All six tasks P2-01 through P2-06 are COMPLETE with independently verified evidence. P2-05/P2-06 were delivered through PR #15 (merge commit `d350c953edc63c445514f3143d5147197949bbb9`; clean feature-branch commit `2bc5ba055c9ff4f9f468a860ee906501f152bf5d`) after GitGuardian, Python 3.11/3.12/3.13 CI and all local gates passed. Phase 0–7 remains complete and the P1 PostgreSQL migration is published. The successors Phase 9 (P3) and Phase 10 (P4) are **PROPOSED — NOT APPROVED — NOT STARTED**; see the planning section below.

## P1 Completion Evidence

- P1 PostgreSQL-only persistence migration completed and published: commits `713ed99` (migration) and `0ebd227` (merge with reviewed upstream `main`).
- All four stores (research sessions, assistant, lessons, span/trace) use PostgreSQL at runtime; no SQLite runtime dependency or fallback remains.
- Validated baseline at the published commit: full pytest 1288 passed / 57 skipped; real-PostgreSQL integration 24 passed / 3 skipped; Ruff, MyPy, Windows MyPy and offline lock check all exit 0.
- Forward-only research migrations and real-PostgreSQL integration tests are in place; legacy local database files were preserved, not deleted or imported.

## Completed Phases

- [x] Phase 0 — Project foundation and authoritative documentation
- [x] Phase 1 — Configuration, domain contracts, API, and test foundation
- [x] Phase 2 — Master orchestrator and deterministic agentic core
- [x] Phase 3 — Multimodal tool registry, selection, and deterministic research tools
- [x] Phase 4 — Bounded state graph, evaluation/reflection history, evidence-gap detection, replanning, and termination
- [x] Phase 5 — Local persistence, bounded research memory, deterministic context selection, and session recovery
- [x] Phase 6 — Bounded runtime controls, provider routing/fallback, observability/reporting, and product API integration
- [x] Phase 7 — End-to-end/adversarial validation, stabilization, performance/security review, demos, and release packaging

## Phase 7 Validation

- [x] Complete pytest suite passes (1287 passed, 11 skipped; 1298 collected) on Python 3.11, 3.12 and 3.13
- [x] Ruff passes
- [x] MyPy strict mode passes for all 56 checked source files
- [x] Full-stack orchestration, persistence, recovery, bounded context, harness accounting, and provenance propagation are tested offline
- [x] Adversarial input, secret-like metadata, credential-bearing URLs, exception sanitization, and bounded registries/batches are tested
- [x] Pydantic V2/date-time stabilization removes project-owned deprecation warnings
- [x] Deterministic demo, GitHub Actions gate, license, security, contribution, and resume artifacts are packaged
- [x] Phase 0–6 regression behavior remains supported
- [x] Mandatory validation makes no network or paid-model calls and costs $0

## Post-Phase 7 Work

- [x] Restored missing provider modules; fixed all MyPy strict errors; STT `transcribe` interface; fail-closed base STT provider
- [x] Offline STT router and audio tool tests
- [x] Live research mode (web search/fetch + free LLM synthesis), offline by default
- [x] PDF and image tools with optional free vision descriptions; attachments in research submissions
- [x] Python 3.13 support, CI matrix 3.11–3.13, TestClient deprecation removed, Dockerfile
- Note: `pyproject.toml` author is still the placeholder `Principal Agentic AI Engineer <engineer@example.com>`

## Phase 8 (P2) Status

Approved roadmap contract in `internal-docs/ROADMAP.md`; six registered tasks P2-01 through P2-06 in `internal-docs/TASKS.md`. **P2-01 COMPLETE** (offline harness, 5 tests, baseline JSON with median/p95 at 1000 vectors / dimension 64). **P2-02 COMPLETE** (managed shared HTTP client with bounded limits; 6 pooling tests + 24 STT tests; no latency claim because P2-01 has no HTTP scenario). P2-03 COMPLETE: exact-score/heap top-k optimization; 10 parity tests; vector retrieval median 26.8175 → 4.5923 ms and RAG retrieval 29.0865 → 18.084 ms (25-rep benchmark). P2-04 COMPLETE: optional reranking behind `ADR_RAG_RERANK` (default off), lexical fallback, safe failure handling, 11 tests including offline Precision@K/Recall@K/MRR evaluation. **P2-05 COMPLETE:** shared bounded model-call gateway (default cap 2), **13 mock-only tests** after finalization; control re-run cap bypass closed. **P2-06 COMPLETE:** opt-in dependency-free Prometheus text metrics with allowlisted labels, **15 tests** after finalization; histogram buckets corrected, metric types enforced, `snapshot()` locked, and `adr_model_calls_total` instrumented once per real provider attempt. Final verification (2026-11-21): focused P2 tests **28 passed**; full suite against a freshly started **disposable** PostgreSQL container **1346 passed, 56 skipped**; Ruff, MyPy `src` + `--platform win32` (154 files) and `uv lock --check --offline` all exit 0. The implementation and all documentation edits remain uncommitted in the working tree; Git delivery is prepared but not executed (no commit, push or PR).

## Official P2 Closure (2026-11-21)

- PR #15 — https://github.com/LeelaissakAttota/agentic-deep-research/pull/15 — **MERGED** into `main` (squash merge commit `d350c953edc63c445514f3143d5147197949bbb9`). Final feature-branch commit `2bc5ba055c9ff4f9f468a860ee906501f152bf5d` contained exactly the 13 approved P2-05/P2-06 files; the five mixed-content documentation files were excluded from the PR.
- P2-05 — Parallel Model Execution: **COMPLETE / DELIVERED**. Bounded, per-run-isolated concurrency with safe cancellation/timeout slot release and a control re-run limiter fix; focused tests 13 passed.
- P2-06 — Prometheus Metrics: **COMPLETE / DELIVERED**. Thread-safe, allowlisted registry with valid histogram buckets, monotonic counters, enforced metric types, exception isolation and `adr_model_calls_total` wired once per real provider attempt; focused tests 15 passed.
- GitGuardian: the synthetic test fixture `sk-ant-abc123SECRET` was removed from reachable history by consolidating the two P2 commits into one clean commit; the fresh PR scan passes. No allowlist or bypass was added. Full suite 1346 passed / 56 skipped; Ruff, MyPy src + win32 (154 files) and offline lock check pass.
- **Status: P2 DELIVERY CLOSED.** P3/P4 remain PROPOSED and unstarted; this closure does not approve or begin any P3 work.

## P2 Residual Gaps (non-blocking; do not change COMPLETE status)

- P2-06 settings live in `src/deep_research/scale/config.py` (`ADR_METRICS_ENABLED` / `ADR_METRICS_NAMESPACE`), not `core/config.py` as the original task text stated; behaviour and acceptance are unchanged.
- No HTTP `/metrics` scrape endpoint exists — the registry is renderable in process only. This was an explicit P2-06 boundary (auth-boundary protection); exposure is proposed as P3-01 and is **not approved**.
- P2-05's cap governs model calls, not provider catalog discovery/probe I/O; `OpenRouterFreeModelCatalog` can still issue concurrent discovery/probe requests, and gateway `aclose()` is not called for process-shared catalogs. These are pre-existing P1/P2 boundaries, not defects introduced by the finalization.
- Standalone helper construction (`assistant/followup.py`, `tools/image_tool.py`, `tools/audio_transcription_tool.py`) builds unbounded gateways outside the research-run path; every gateway built by `ResearchApplication` for a run is bounded, including the control re-run path after finalization.
- Without `ADR_DATABASE_URL`, three `test_memory_wiring.py` tests fail on mandatory PostgreSQL configuration; this is environmental (P1 fail-closed design), not a P2 defect. The full suite was therefore run against a freshly started disposable container (`localhost:15432`), which was removed afterwards; a pre-existing `adr-test-postgres` container was not touched.

## Next Phase — PROPOSED, NOT APPROVED

Phase 8 (P2) is complete; there is no remaining P2 work. The next phases are **planning proposals only** and require separate written owner authorization before any implementation:

- **Phase 9 (P3) — Reliability and Operational Readiness Closure (IMPLEMENTED LOCALLY — NOT COMMITTED / NOT PUSHED):** all six tasks P3-01 … P3-06 implemented and verified locally (metrics scrape exposure; benchmark coverage; provider-aware context accounting; recovery continuation; multi-worker cache coherence; SSRF redirect-hop hardening). Focused P3 tests 51 passed; full suite 1378 passed / 56 skipped; Ruff, MyPy src + win32 and lock check pass. No P3 Git delivery has been performed.
- **Phase 10 (P4) — Advanced Capabilities and Scale-Out (ALL FIVE TASKS IMPLEMENTED LOCALLY):** P4-01 regression evidence gate (audited, 12 focused tests, full suite 1390 passed / 56 skipped); P4-02 opt-in labelled cost estimates; P4-03 advisory live citation verification; P4-04 two-worker/HA validation and docs; P4-05 opt-in non-blocking CI audit. Combined: 30 focused tests passed (2 optional skipped), full suite 1408 passed / 58 skipped, all gates green. **No P4 commit, push or merge has been performed.**

Full 11-field task definitions, dependency matrix and sequencing are in `internal-docs/ROADMAP.md`; the task register is in `internal-docs/TASKS.md`. Earlier deferred candidates (live-mode integration/eval runs, OCR for scanned PDFs, video input, persistent API sessions) are stale — all are already implemented; do not re-plan them. Live citation/source verification, monetary cost estimation, recovery continuation and scale-out remain genuinely open.

## Planning Status (P3 / P4)

| Phase | Status | Tasks | Basis |
| --- | --- | --- | --- |
| P2 (Phase 8) | COMPLETE — APPROVED | P2-01 … P2-06 | Verified code, tests, benchmark evidence, git history |
| P3 (Phase 9) | IMPLEMENTED LOCALLY — VERIFIED — NOT COMMITTED / NOT PUSHED | P3-01 … P3-06 | Originally proposed from `docs/ARCHITECTURE.md` limitations, `docs/DECISIONS.md:31-32`, P2 gaps; implementation authorized and completed locally 2026-11-21 |
| P4 (Phase 10) | PROPOSED — NOT APPROVED — NOT STARTED | P4-01 … P4-05 | No prior definition; derived from documented limitations and previously deferred objectives |

Recommended sequencing: P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06 → P4-01 → P4-02 → P4-03 → P4-04 → P4-05, strictly sequential. Critical path: P2-05 → P3-04, P2-06 → P3-01 and P2-02 → P3-05 converge on P4-04; secondary chain P2-01 → P3-02 → P4-01. No inter-P3 dependency exists; parallel implementation is not authorised. Acceptance criteria and required tests for every task are recorded in `internal-docs/ROADMAP.md` and summarised in `internal-docs/TASKS.md`.

## Blockers

- **BLOCKER — approval:** no owner approval exists for P3 or P4. All eleven proposed tasks remain PROPOSED / NOT STARTED; none may be implemented without separate authorization (Project Rule 1, Phase Discipline).
- **BLOCKER — delivery:** P2-05 and P2-06 implementation, plus the planning documentation, exist only as uncommitted/untracked working-tree changes. They must be delivered through the repository PR workflow before P3 evidence can use a stable baseline. No commit, push or PR was performed in this audit.
- **DOCUMENTED, not a blocker:** live research and paid API paths remain opt-in (`ADR_LIVE_TESTS`, `DEEP_RESEARCH_RESEARCH_MODE=live` unset/off by default); mandatory validation stays offline and $0. This is an intentional cost/safety boundary.
- **EVIDENCE GAP, not a blocker:** no local CI run artifacts are available; GitHub Actions runs only on push/PR to `main` and is not reproduced locally in this audit.

## Discovered Documentation Inconsistencies Corrected in This Update

- `internal-docs/ROADMAP.md` P2 task labels read "(NOT STARTED)" while the same file and the task/status docs marked all six tasks COMPLETE; labels now record COMPLETE with the original approval state preserved as history.
- `internal-docs/TASKS.md` Phase 8 header and paragraph claimed "NOT STARTED / unchecked"; corrected to COMPLETE.
- `docs/TESTING_STRATEGY.md:73` claimed "None of these tasks has been implemented" and `:91` claimed CI runs on Python 3.12 only; both corrected (see that file).
- `internal-docs/PROJECT_STATUS.md` "Next Phase" still proposed P2-01 and "Blockers" still said P2-01 was unauthorised; both replaced with the P3/P4 planning status above.
- Historical records (`PHASE7_ACCEPTANCE_AUDIT.md` "no Phase 8 contract", `CHANGELOG.md` 2026-11-20 amendment, `docs/ARCHITECTURE.md:154`) are intentionally preserved as history and were not rewritten.

## Last Updated

2026-11-21
