# Project Status

> **SUPERSEDED (2026-11-25):** the dated status sections below are historical snapshots, kept for the record. They are superseded by the latest dated addendum in this file and by CHANGELOG.md; the baseline at that time was 1798 passed / 28 skipped (2026-11-25). **Current verified status (2026-12-01): all 28 P5–P8 task IDs are implemented and merged into `main`; the full suite is 2022 passed / 9 skipped with Ruff and strict MyPy clean.** Do not read an older phase label or test count as current status; see README.md for the live baseline.

> **OWNER DECISION (2026-11-25, superseded):** the owner had decided to keep the repository **PRIVATE** until completion and release; `gh repo view` now reports **PUBLIC**, so "PUBLIC" below is current. Deployment is deferred to the final stage on a free tier (no VPS); live/provider API keys are intentionally unused — offline-first, open-source.

> **FINAL STATE (2026-11-22, v1.2.0):** All 28 P5-P8 task IDs are IMPLEMENTED AND TESTED; PR #19 merged `feature/p4-remaining` into `main`; the repository is PUBLIC. Older status wording below (PROPOSED / NOT STARTED / not merged / earlier test counts) is retained as dated history and is superseded by the final closeout section at the end of this file and by `CHANGELOG.md` [1.2.0]. Authoritative verification: 1732 collected, 1674 passed, 58 skipped.


## Current Phase

Phase 8 (P2) — Performance and Scalability (APPROVED; **P2 DELIVERY CLOSED 2026-11-21**). All six tasks P2-01 through P2-06 are COMPLETE with independently verified evidence. P2-05/P2-06 were delivered through PR #15 (merge commit `d350c953edc63c445514f3143d5147197949bbb9`; clean feature-branch commit `2bc5ba055c9ff4f9f468a860ee906501f152bf5d`) after GitGuardian, Python 3.11/3.12/3.13 CI and all local gates passed. Phase 0–7 remains complete and the P1 PostgreSQL migration is published. The successors Phase 9 (P3) and Phase 10 (P4) are **PROPOSED — NOT APPROVED — NOT STARTED**; see the planning section below.

## P1 Completion Evidence

- P1 PostgreSQL-only persistence migration completed and published: commits `713ed99` (migration) and `0ebd227` (merge with reviewed upstream `main`).
- All four stores (research sessions, assistant, lessons, span/trace) use PostgreSQL at runtime; no other database runtime dependency or fallback remains.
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
- Note: `pyproject.toml` author is `Attota Leelaissak` (version `1.1.0`); the former placeholder note was stale and has been corrected.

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

Full 11-field task definitions, dependency matrix and sequencing are in `internal-docs/ROADMAP.md`; the task register is in `internal-docs/TASKS.md`. Earlier deferred candidates (live-mode integration/eval runs, OCR for scanned PDFs, video input, persistent API sessions) are stale — all are already implemented; do not re-plan them. Live citation/source verification, monetary cost estimation, recovery continuation and scale-out remain genuinely open. *(Dated reconciliation 2026-11-24: this was accurate at acceptance time. All four now have opt-in implementations — `verification/citation_verification.py`, `runtime/cost.py`, checkpoint recovery and the scale backends in `src/deep_research/scale/`. Check `internal-docs/TASKS.md` for the authoritative, dated status.)*

- **New P5–P8 proposals (2026-11-21):** P5 Research Intelligence & Quality (Phase 11), P6 Real-World Intelligence & Integration (Phase 12), P7 Production Readiness & Deployment (Phase 13), P8 Advanced Autonomous Research & Multi-Agent Intelligence (Phase 14) are **PROPOSED — NOT APPROVED FOR IMPLEMENTATION** and BLOCKED pending P4 governance/delivery and separate written owner approval. 24 candidate tasks with measurable acceptance criteria are registered in `ROADMAP.md` and `TASKS.md`. No implementation was performed.

## Planning Status (P3 / P4 / new P5–P8 proposals)

| Phase | Status | Tasks | Basis |
| --- | --- | --- | --- |
| P2 (Phase 8) | COMPLETE — APPROVED | P2-01 … P2-06 | Verified code, tests, benchmark evidence, git history |
| P3 (Phase 9) | IMPLEMENTED LOCALLY — VERIFIED — NOT COMMITTED / NOT PUSHED | P3-01 … P3-06 | Originally proposed from `docs/ARCHITECTURE.md` limitations, `docs/DECISIONS.md:31-32`, P2 gaps; implementation authorized and completed locally 2026-11-21 |
| P4 (Phase 10) | PROPOSED — NOT APPROVED — NOT STARTED (five tasks implemented locally and verified, NOT committed/pushed/merged) | P4-01 … P4-05 | No prior definition; derived from documented limitations and previously deferred objectives |
| P5 (Phase 11) — Research Intelligence & Quality | PROPOSED — NOT APPROVED — NOT STARTED — BLOCKED on P4 governance + owner approval | P5-01 … P5-06 | Owner-supplied proposal added as planning candidates 2026-11-21 |
| P6 (Phase 12) — Real-World Intelligence & Integration | PROPOSED — NOT APPROVED — NOT STARTED — BLOCKED on P4 governance + owner approval | P6-01 … P6-06 | Owner-supplied proposal added as planning candidates 2026-11-21 |
| P7 (Phase 13) — Production Readiness & Deployment | PROPOSED — NOT APPROVED — NOT STARTED — BLOCKED on P4 governance + owner approval | P7-01 … P7-06 | Owner-supplied proposal added as planning candidates 2026-11-21 |
| P8 (Phase 14) — Advanced Autonomous Research & Multi-Agent Intelligence | PROPOSED — NOT APPROVED — NOT STARTED — BLOCKED on P4 governance + owner approval | P8-01 … P8-06 | Owner-supplied proposal added as planning candidates 2026-11-21 |

Recommended sequencing for P3/P4: P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06 → P4-01 → P4-02 → P4-03 → P4-04 → P4-05, strictly sequential. Critical path: P2-05 → P3-04, P2-06 → P3-01 and P2-02 → P3-05 converge on P4-04; secondary chain P2-01 → P3-02 → P4-01. No inter-P3 dependency exists; parallel implementation is not authorised. Acceptance criteria and required tests for every task are recorded in `internal-docs/ROADMAP.md` and summarised in `internal-docs/TASKS.md`.

**New P5–P8 proposals (2026-11-21):** 24 planning candidates were added to the authoritative `ROADMAP.md`, `TASKS.md` and this status document. All are explicitly **PROPOSED — NOT APPROVED FOR IMPLEMENTATION** and BLOCKED on resolution of P4 governance/delivery and separate written owner approval. Under the project's P-designation the new phases map to P5 = Phase 11, P6 = Phase 12, P7 = Phase 13, P8 = Phase 14, distinct from the frozen Phase 5/6/7/8 history. P4 is NOT falsely declared complete: it is implemented locally and verified but remains PROPOSED, uncommitted, unpushed and unmerged. Full definitions and measurable acceptance criteria are in `internal-docs/ROADMAP.md` under "Post-P4 Planning Proposals — P5–P8".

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

## P5–P8 Capability Audit Summary (2026-11-21)

A source-level audit of all 40 requested P5–P8 capabilities was completed. Full evidence, classifications and detailed new-task definitions are in `internal-docs/ROADMAP.md` ("P5–P8 Capability Audit & Detailed Task Register"); the register is in `internal-docs/TASKS.md`.

| Phase | Total capabilities | COMPLETE | PARTIAL | MISSING | BLOCKED | N/A |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P5 | 9 | 5 | 4 | 0 | 0 | 0 |
| P6 | 10 | 6 | 3 | 1 | 0 | 0 |
| P7 | 11 | 7 | 4 | 0 | 0 | 0 |
| P8 | 10 | 5 | 5 | 0 | 0 | 0 |
| **Total** | **40** | **23** | **16** | **1** | **0** | **0** |

- 23 capabilities are already implemented, wired into the workflow and test-covered — they are **not** re-planned as new tasks.
- 16 are PARTIAL and 1 is MISSING (MCP-compatible tool integration; no MCP implementation exists in `src/`).
- 28 registered tasks (24 prior + 4 new: `P5-07`, `P6-07`, `P6-08`, `P8-07`). None is COMPLETED; none is authorised. *(2026-11-22 supersession: five tasks are COMPLETE_AND_PUSHED to `feature/p4-remaining`; see "P5–P8 Delivery Reconciliation" below. This 2026-11-21 statement is retained as history.)*
- Recommended next task: `P5-06` Evidence Coverage Report — additive, reuses internal gap data, no new dependency, visible report outcome.
- This audit performed **no** code changes, no dependency changes, no external calls and no test-suite execution. Recorded test counts in the audit come from existing repository records, not from a fresh run in this session.

## P1–P4 Discrepancies Reported (not corrected)

Per planning rules, the following are **reported, not silently corrected**. They are historical/stale records and do not change P1–P4 implementation status:

1. `docs/ARCHITECTURE.md:134` states monetary cost estimation "is not implemented", while `CHANGELOG.md` (P4-02) and `runtime/cost.py` implement opt-in labelled estimates. Preserved as a historical limitation statement.
2. `docs/ARCHITECTURE.md:154` states "no Phase 8 scope … No Phase 8 planned at this time", while `internal-docs/ROADMAP.md` defines Phase 8 (P2) as COMPLETE/delivered. Earlier audit deliberately preserved this as history.
3. `internal-docs/PROJECT_STATUS.md:44` states `pyproject.toml` author is still the placeholder `Principal Agentic AI Engineer <engineer@example.com>`; actual `pyproject.toml` declares `Attota Leelaissak`. Stale note only; the note was subsequently corrected to Attota Leelaissak.
4. `internal-docs/PROJECT_STATUS.md` variously describes P4 as PROPOSED/NOT STARTED and as implemented locally/verified; the planning-status table now records the accurate combined wording (governance PROPOSED, implementation local-only, uncommitted).
5. `internal-docs/PHASE7_ACCEPTANCE_AUDIT.md` "no Phase 8 contract" is preserved as an acceptance-time record, not rewritten.

## P4 Delivery & Governance Audit Outcome (2026-11-21 — addendum)

Prior status lines above are preserved as history; this dated addendum supersedes the stale delivery claims.

- P4-01…P4-05: implementation **VERIFIED** (source + integration spot-checks). Focused test run executed this date: **30 passed, 2 skipped** (`test_performance_regression.py`, `test_cost_estimation.py`, `test_live_citation_verification.py`, `test_scale_multiworker.py`, `test_quality_workflow.py`). Full suite not re-run here.
- Delivery: **all 5 MERGED** to `origin/main` — P4-01 in `c6b9d95` (PR #17); P4-02…05 squashed into `7fd4746` (PR #18). Local `HEAD` tree is byte-identical to `origin/main`. Live GitHub verification unavailable (HTTP 404 on repository/PR pages), so merge evidence is local Git refs + commit messages only.
- Governance: **all 5 UNDER_REVIEW — not APPROVED.** No formal approval artifact or acceptance record exists; owner review is in progress.
- Conclusion: P4 is **ready for owner acceptance**; no delivery work remains. Acceptance is blocked only by governance documentation/approval, not by implementation or tests.
- Canonical tracking moved to `internal-docs/TASKS.md` → "P4 Delivery & Governance Audit" and "P5–P8 Master Implementation Tracker".

## P4 Formal Owner Acceptance (2026-11-21)

The owner has explicitly accepted P4-01 through P4-05. Governance status is updated from UNDER_REVIEW to **APPROVED** for all five tasks. This is a record of **owner acceptance only**; it does not assert that a new full-suite test run or live GitHub PR verification occurred during this acceptance. Historical audit findings and delivery evidence remain intact and unchanged (see "P4 Delivery & Governance Audit Outcome" above).

| Task | Governance status | Basis |
| --- | --- | --- |
| P4-01 Regression Evidence Gate | **APPROVED** (owner acceptance 2026-11-21) | Explicit owner acceptance; prior audit: VERIFIED implementation, MERGED via `c6b9d95` (#17) |
| P4-02 Opt-in Cost Estimates | **APPROVED** (owner acceptance 2026-11-21) | Explicit owner acceptance; prior audit: VERIFIED implementation, MERGED via `7fd4746` (#18) |
| P4-03 Advisory Live Citation Verification | **APPROVED** (owner acceptance 2026-11-21) | Explicit owner acceptance; prior audit: VERIFIED implementation, MERGED via `7fd4746` (#18) |
| P4-04 Two-worker Scale-out Validation | **APPROVED** (owner acceptance 2026-11-21) | Explicit owner acceptance; prior audit: VERIFIED implementation, MERGED via `7fd4746` (#18) |
| P4-05 Opt-in CI Dependency Audit | **APPROVED** (owner acceptance 2026-11-21) | Explicit owner acceptance; prior audit: VERIFIED implementation, MERGED via `7fd4746` (#18) |

P4 is therefore **ACCEPTED** as of 2026-11-21. No P4 implementation code was modified to record this acceptance.

## P5-06 Readiness Report (2026-11-21 — readiness only; no implementation)

**1. Implementation scope.** Add an additive, deterministic "Evidence Coverage Report" to the delivered report: answered/partially answered/unanswered research questions, evidence coverage, missing evidence, research gaps, limitations and uncertainty, and an explicit list of claims that must not be treated as verified. Reuse existing evaluation results; **no new scoring system, no new dependency, no change to existing report fields**.

**2. Files likely to require modification.**
- Modify: `src/deep_research/core/agents/report_agent.py` (build and insert the new section, analogous to `_verify` at L112–135).
- Add (small, optional): `src/deep_research/verification/coverage.py` (pure builder from existing state/scorecard data).
- Add tests: `tests/unit/test_evidence_coverage.py`; one integration addition to `tests/integration/test_phase7_final_integration.py` (existing file, additive).

**3. Existing functions to reuse (verified in source).**
- `evaluation_agent.py:13-34 EvaluationResult.gaps` (normalized/de-duplicated), `:66-74 _failed_task_gaps()`, deterministic "Insufficient evidence gathered" gap at `:165-170`.
- `master_research_orchestrator.py:540-553 _handle_evaluation_result()` stores `last_evaluation_gaps`, `last_evaluation_reasoning`, `last_evaluation_confidence` and appends `EvaluationRecord(iteration_number, decision, confidence, reasoning, gaps)` to `research_state.evaluation_history`; fields exist at `research_state.py:8-15,54-72`.
- `evaluation/offline_eval.py:108-122 _coverage()` returns coverage plus `{"missed_points": ...}` and `{"sections": ..., "sections_with_claims": ...}`; `Scorecard` at `:41-55`.
- `verification/fact_check.py:70-98 extract_claims()`, `:141-172 ClaimVerifier`, `:215-232 verification_markdown()` — reuse verdicts for "not verified" claims.
- `report_agent.py:174-182 insert_section()` for Markdown placement; `:112-135 _verify()` as the wiring pattern; `:914-927 _mark_partial_report()` and orchestrator `:869-881 _write_partial_report()` for limitation flags.
- `evidence/claim.py` `supported_by`, `evidence/citation.py`, `_CitationBuilder` L234–259 for evidence-ID traceability.

**4. Proposed report structure.** Additive `report["coverage"]` object: `questions` [{question, status: answered|partial|unanswered, evidence_ids}], `evidence_coverage` (coverage + missed_points from `_coverage()`), `missing_evidence` (union of deduplicated gaps and missed_points), `gaps` (derived from `evaluation_history`), `limitations` (partial-report flag, verification counts, no-failover/lexical-retrieval caveats where relevant), `unverified_claims` (claims with `no_evidence`/`contradicted`/`insufficient` verdicts). Add one Markdown section inserted before `## Sources` via existing `insert_section`.

**5. Acceptance criteria.** Every original research objective/sub-question is represented with one of the three statuses; gaps from `evaluation_history` appear verbatim and de-duplicated; `missing_evidence` is non-empty whenever gaps exist; unverified claims are listed without rewriting body claims; output is deterministic offline; no existing report field removed or renamed; no new mandatory dependency; no new score introduced.

**6. Required unit tests.** all-answered · partially-answered · unanswered · no-gaps · partial-run-with-limitations · gap de-duplication across iterations · unverified-claim listing · determinism (identical input → identical section) · no-content-in-logs · backward-compatibility of existing report keys.

**7. Integration test requirements.** One offline full-orchestrator run with deterministic fake agents that emit gaps, asserting the report contains the coverage section with those gaps; one partial-report run asserting limitations appear; one persistence round-trip confirming gaps survive checkpoint/reconstruction. No live model, network or paid call.

**8. Regression risks.** `docs/openapi.json` checked-in contract test (`test_checked_in_openapi_matches_the_app`); existing report-content and dashboard-rendering assertions; `insert_section` marker placement; export consumers; self-improvement reflection masks. Mitigation: additive fields only, no schema rename, run full quality gates.

**9. Offline execution requirements.** Unit tests require no network, credentials or PostgreSQL; integration tests may use the existing disposable-PostgreSQL fixture; all fixtures deterministic; mandatory validation remains $0.

**10. Dependencies and blockers.** Technical dependencies all exist (items in §3). Non-technical blockers: owner authorization to implement P5-06; P4 governance acceptance. Implementation order is fixed by the owner (P5-06 first); do not reorder.

**Readiness conclusion:** P5-06 is technically ready — all required data is already computed by the orchestrator and offline evaluator; the work is an additive report/presentation layer. Awaiting owner review and explicit authorization.

## P5-06 Implementation Status (2026-11-21 — dated update)

P5-06 was authorized and implemented. Readiness notes above are preserved as history.

- Implementation: COMPLETED — additive `report["coverage"]` with `questions`, `question_counts`, `evidence_coverage` (existing `offline_eval._coverage()`), `missing_evidence`, `gaps`, `limitations`, `unverified_claims` (existing `ClaimVerifier` verdicts); one advisory Markdown section inserted before `## Sources` via existing `insert_section`. Existing report fields and API contract unchanged; no new dependency or scoring system.
- Tests: PASSED for P5-06 evidence — `tests/unit/test_evidence_coverage.py` 14 passed; new offline integration test 1 passed; relevant regression set 143 passed / 22 skipped / 8 failed (all `ADR_DATABASE_URL` configuration errors); full unit suite 1274 passed / 73 skipped / 79 failed / 27 errors (all environmental DB-configuration failures). Ruff and strict MyPy pass.
- Review: NOT_REVIEWED. GitHub: NOT_COMMITTED — no commit, push, PR or merge was performed; delivery requires separate explicit authorization.
- Canonical status is in `internal-docs/TASKS.md` master tracker. The remaining four tasks (P5-04, P8-04, P5-07, P6-08) are untouched and pending. *(2026-11-22 supersession: these four tasks were subsequently implemented, tested, committed and pushed to `feature/p4-remaining`; see "P5–P8 Delivery Reconciliation" below. This 2026-11-21 statement is retained as history.)*

**Post-review corrections (2026-11-21, dated addition):** findings F-01…F-05, F-07 and F-08 were corrected within P5-06 scope — sanitized structured logging + bounded `coverage_error` for advisory failures, objectives aggregated across all research plans with evidence-corroborated classification, single combined missing-evidence/gaps rendering, full-text gap de-duplication before display truncation, and an explicit zero-score explanation for citation-free reports. Verification after corrections: 24 unit tests + 2 offline integration tests passed; broader regression set 153 passed / 22 skipped / 9 failed (all missing-`ADR_DATABASE_URL` environmental failures); Ruff, MyPy and `git diff --check` clean. P5-06 owner acceptance remains pending and GitHub delivery remains uncommitted.

## P5–P8 Delivery Reconciliation (2026-11-22 — local tracker update; historical statements preserved)

**Verified delivery evidence.** All five tasks below are **COMPLETE_AND_PUSHED**: implemented in source, tested locally, committed with the exact hashes shown, and pushed to `feature/p4-remaining`. Local HEAD, `origin/feature/p4-remaining` and the live remote all equal `f53273cab0005ef1549ca56e94d5515df9850a1c` (0 ahead / 0 behind). **None is merged into `main`** (`origin/main` = `7fd4746`; none of the four commits is its ancestor), and **no PR was created or merged** (no PR refs found). This distinction must not be collapsed into COMPLETE_AND_MERGED.

| Task | Commit | Test evidence | Delivery distinction |
| --- | --- | --- | --- |
| P5-06 Evidence Coverage Report | `ded49d40cc7565c373ebf018d277380d26b19d0` | 29 focused passed, 1 skipped, 1 DB-dependent BLOCKED | Committed + pushed to feature branch; not merged; no PR |
| P5-04 Claim–Evidence Mapping | `29873ce395b2634fa66ae7d9c7c9f345f58450eb` | 15 focused passed | Same |
| P6-08 Per-Client Request Rate Limiting | `099006dff322519a53b2dda0a7e87ed1909116d7` | 22 dedicated + 3 config passed; Ruff/MyPy/win32/diff-check green | Same |
| P8-04 Critic & Counter-Arguments | `f53273cab0005ef1549ca56e94d5515df9850a1c` | 16 focused passed | Same |
| P5-07 Hallucination Detection | `f53273cab0005ef1549ca56e94d5515df9850a1c` | 16 focused passed; 32 dedicated + 75 combined regression passed | Same |

**Recalculated task counts (28 authoritative task IDs; "Delivered" = committed and pushed, not merged):**

| Phase | Total | Delivered (pushed) | Pending or partial | Blocked | Merged into main |
| --- | ---: | ---: | ---: | ---: | ---: |
| P5 | 7 | 3 (P5-06, P5-04, P5-07) | 4 | 0 | 0 |
| P6 | 8 | 1 (P6-08) | 6 | 1 (P6-07) | 0 |
| P7 | 6 | 0 | 6 | 0 | 0 |
| P8 | 7 | 1 (P8-04) | 5 | 1 (P8-07) | 0 |
| **Total** | **28** | **5 (17.9%)** | **21 (75.0%)** | **2 (7.1%)** | **0 (0%)** |

Capability totals move from 23/40 COMPLETE to **26/40 COMPLETE (65%)**, with 13 PARTIAL (32.5%) and 1 MISSING (P6-C5 MCP, 2.5%), because P5-C8, P6-C8 and P8-C6 are now implemented by P5-07, P6-08 and P8-04 respectively. Database-dependent tests remain **BLOCKED** (`ADR_DATABASE_URL` / `ADR_TEST_DATABASE_URL` unset); no claim of a full-suite pass is made. `P6-07` and `P8-07` remain **BLOCKED** pending owner design decisions. Canonical per-task status is `internal-docs/TASKS.md` → "P5–P8 Master Implementation Tracker".

## Last Updated

2026-11-22

## 2026-11-22 Addendum — Next Implementation Batch (local only, awaiting owner review)

**Baseline preserved.** Branch `feature/p4-remaining`, HEAD `f53273cab0005ef1549ca56e94d5515df9850a1c` at entry. All seven pre-existing Group A/B implementations and all prior tracker edits were verified present and left intact. No reset, clean, stash, checkout, stage, commit, push, PR, merge, tag or release was performed. No live trading, external execution or unrestricted network access was enabled.

**Assessed (9):** P7-01, P7-02, P7-04, P8-02, P8-03, P8-06, P8-07, P6-02, P6-07. Source, tests, configuration and acceptance criteria were inspected; documentation-only existence was not treated as completion.

**Implemented (5, COMPLETE_AND_TESTED_LOCALLY):** P8-07 typed agent-to-agent envelopes (`domain/research/agent_message.py`, bounded `ResearchState.messages`, orchestrator handoffs); P8-02 specialist registry/delegation tool budgets/no-escalation (`core/agents/coordination.py`); P8-03 bounded task execution + deterministic evidence aggregation (`core/orchestration/parallel.py`, wired via `agent_max_parallel_research_tasks`); P7-04 guarded backup/restore (`persistence/backup.py`, `docs/DATABASE_BACKUP_RECOVERY.md`); P6-07 descriptor-only opt-in MCP adapter (`tools/mcp_adapter.py`).

**Partial (4):** P7-01 (`docs/DEPLOYMENT.md` + topology validation, but no offline clean-env image build); P7-02 (compose hardening + loopback doc fix, but no offline build/scan); P8-06 (supervisor with permissions/cancellation/limit assertions, but no main-API cancel endpoint and cost advisory only); P6-02 (documented "no new connector justified" decision in `docs/EXTERNAL_CONNECTOR_ASSESSMENT.md`, no speculative connector added).

**Blocked (0):** the previous P6-07 and P8-07 design-decision blockers are resolved by the explicit owner scope in this batch's request. Remaining external blockers are: offline `docker build` (PyPI access needed), full-cluster physical backup evidence, and a public cancellation endpoint — none of which invalidate the completed local scope.

**Counts:** of 28 authoritative task IDs — 5 COMPLETE_AND_PUSHED (unchanged), 12 COMPLETE_AND_TESTED_LOCALLY (5 new + 7 pre-existing Group A/B), 4 PARTIAL, 0 BLOCKED, 7 NOT_STARTED. Local completion 17/28 = 60.7%; pushed-only 17.9%; merged into `main` 0%.

**Quality evidence (executed):** focused new/regression batch 54 passed; full suite on a disposable PostgreSQL 16.15 container **1580 passed / 58 skipped / 0 failed**; Ruff clean; MyPy strict `src` clean (173 files); `git diff --check` clean; `docker compose config` exit 0 with locally generated placeholder passwords; live P7-04 round-trip `seeded=2 exported=2 restored=2 state_match=True schema_mismatch_rejected=True`, container removed. One newly introduced failure (README test-count guard) was found by the first full run and fixed; the second full run is clean. No credential, token, paid API or live network provider was used in mandatory tests.

**Final status:** `PARTIAL_IMPLEMENTATION_WITH_EXPLICIT_BLOCKERS` overall (four PARTIAL tasks and seven NOT_STARTED tasks remain). The file group implemented in this batch is itself `IMPLEMENTATION_COMPLETE_PENDING_OWNER_REVIEW`: all of its focused tests, the full suite and all quality gates pass; the residual limitations are documented per task above.

## 2026-11-22 Addendum — Docker Image Build and Runtime Smoke (local, uncommitted)

**Baseline:** `main` at `85041af765920dcf07fde48d99bb8b380485c08d`, clean tree. The pre-existing `adr-test-postgres` container was not touched.

**Changes:** `Dockerfile` now uses a digest-pinned `python:3.13-slim` base and installs from the checked-in `uv.lock` with pinned `uv==0.11.33` (`uv sync --frozen --no-dev --no-editable`), keeping the existing non-root user, port, healthcheck and uvicorn entry point. `.dockerignore` additionally excludes `data/`, `logs/`, `dashboard_runs/`, `learning-live.json` and `*.log`. `docs/DEPLOYMENT.md` records the executed evidence.

**Build:** `docker build --tag agentic-deep-research:main-85041af … .` exited **0**. Image ID / digest `sha256:5af5e12ffc1d96639d955b5cd56230606d51cfb3526f42af5cea53e3db3e5d77`, size 466,452,390 bytes, source label `85041af765920dcf07fde48d99bb8b380485c08d`, runtime user `appuser` (uid 10001), port `8000/tcp`. Only warning: pip-as-root during build.

**Smoke:** temporary container `adr-docker-smoke` returned `/health` 200 `{"status":"ok"}`, `/ready` 200, `/version` 200; Docker HEALTHCHECK reached `healthy`; `docker exec id` confirmed uid 10001; logs showed clean startup. The temporary container was removed; no other container or volume was modified.

**Status effect:** the previous P7-01/P7-02 limitation "no successful Docker image build" is now closed by evidence. No container image vulnerability scan and no physical-cluster restore have been performed; those remain explicit Phase 2/3 work. No commit, push, PR, registry publish or release was made for these changes.

## 2026-11-22 Addendum — Phase 2 Vulnerability Scans (local, uncommitted)

**Scanners:** `pip-audit` 2.10.1 (via `uvx`, locked runtime requirements exported from `uv.lock`, dev excluded), Trivy 0.76.2 (`aquasec/trivy:latest`, DB refreshed 10:04:15Z and 10:15:27Z), Docker Scout CLI 1.25.0 (cross-check). Full machine-readable reports are in `internal-docs/security-scans/`.

**Dependency scan:** 32 locked runtime dependencies, zero known vulnerabilities in both initial and final scans.

**Initial image scan:** `agentic-deep-research:main-85041af` had 1 Critical (`uv 0.11.33`, `GHSA-hq85-5cpj-mr62`, fixed in 0.13.4), 56 High, 107 Medium, 86 Low, 7 Unknown (Trivy); Docker Scout reported 117 total findings.

**Remediation:** `Dockerfile` pin changed to `uv==0.13.4` only; `uv lock --check` passed; no application dependency or lockfile change. One rebuild produced `agentic-deep-research:main-85041af-secfix1`, ID/digest `sha256:cb83619c5562731e18db22446ce953fda4a9b54487b486d6e0b9f5d5cc9fa61e`; health smoke returned 200 as uid 10001.

**Final image scan:** 0 Critical in both scanners. Trivy: 56 High, 105 Medium, 88 Low, 7 Unknown; Docker Scout: 109 total. Remaining High findings are Debian OS packages (mostly without fixed versions) plus Python build-layer artifacts not present in the final runtime venv. No safe complete fix is available: the pinned base digest is already the latest `python:3.13-slim`, and a single-package apt pin would not resolve the other unfixed High findings.

**Status:** `VULNERABILITIES_REMAIN_UNRESOLVED`. The Critical issue was remediated; High OS-package findings remain as an explicit blocker. No physical-cluster PostgreSQL restore was attempted in this phase.

## 2026-11-22 Addendum — Delivery, configuration and documentation closeout

**Git delivery:** the five P5–P8 tasks previously recorded as pushed-only are **MERGED into `main`** via PR #19 (merge commit `85041af`); `f3fa547` (`main` = `origin/main`) is the synchronization commit. The stale "not merged / no PR" statements above are superseded; see `internal-docs/TASKS.md` → "Final delivery reconciliation (2026-11-22)".

**Authoritative test result:** **1732 collected, 1674 passed, 58 skipped** (commit `f3fa547`, disposable PostgreSQL 16.15). README was reconciled to those numbers; 1638/1580/58 is retained as a labelled historical row.

**Local security configuration:** the git-ignored local `.env` now uses `RESEARCH_MODE=offline`, binds `127.0.0.1`, carries a generated ≥16-character `DEEP_RESEARCH_CONTROL_TOKEN`, and enables `DEEP_RESEARCH_API_RATE_LIMIT_PER_CLIENT=60` (60 s window). The provider key remains in the ignored file but is no longer active in offline mode. Public deployment must additionally set `DEEP_RESEARCH_DISABLE_DOTENV=1` so that file is never loaded.

**Deployment manifest:** `render.yaml` was added — free Docker web service, offline/no-dotenv defaults, health check `/health`, per-client rate limiting, and `DEEP_RESEARCH_CONTROL_TOKEN` / `ADR_DATABASE_URL` injected as secrets (`sync: false`).

**Documentation corrections:** `docs/DEMO.md` and `docs/API-EXAMPLES.md` curl examples now include the bearer header and database prerequisite (previously returned 401). Sanitized public evidence summaries were added as `docs/SECURITY_SCAN_SUMMARY.md` and `docs/BACKUP_RESTORE_EVIDENCE.md`; raw local-path-bearing evidence remains local-only. The stale `pyproject.toml` placeholder note above is corrected.

**Not fixed (explicit, do not claim otherwise):** 4 PARTIAL and 7 NOT_STARTED P5–P8 tasks remain; 56 High image findings have no available fix (51 OS packages at current base digest, 5 build-layer artifacts absent from the runtime venv); physical/WAL/PITR restore is not validated; `/ready` intentionally returns 200 by contract (`test_readiness_snapshot.py`) and the rate-limit code default intentionally remains 0 (`test_environment_configuration.py`) — both are hardened at the deployment/config layer instead.

## 2026-11-22 Addendum — All remaining P5–P8 tasks implemented (owner authorization)

The owner authorised the 11 outstanding tasks and all were implemented, tested and integrated. `internal-docs/TASKS.md` → "Final implementation closeout (2026-11-22)" is the authoritative per-task evidence table; the counts below supersede the historical 17/28 figure.

- **All 28 authoritative P5–P8 task IDs are IMPLEMENTED AND TESTED** (5 previously merged via PR #19, 23 delivered in this integration). Capability register: 26/40 → **40/40 addressed**.
- New capabilities: cooperative run cancellation + optional hard cost cap (`P8-06`), multiple scoped API tokens (`P7-05`), live-search reliability layer (`P6-01`), deterministic fallback with recorded reasons and per-provider isolation (`P6-04`, `P6-06`), contradiction report section (`P5-03`), bounded sub-task contracts (`P8-01`), gap-triggered adaptive iterations (`P8-05`), opt-in keyless SEC connector (`P6-02`), clean-environment rebuild evidence (`P7-01`), evaluated distroless image (archived, unsupported; `P7-02`), and an opt-in WAL/PITR helper.
- **Authoritative full-suite result:** **1732 collected, 1674 passed, 58 skipped, 0 failed** on a disposable PostgreSQL 16.15 container; Ruff clean; MyPy strict `src` clean (178 files) on both Linux default and `--platform win32`; `git diff --check` clean. No live network, paid API or credential was used in mandatory tests.
- **Honest residuals:** the distroless experiment (archived, unsupported) was rejected (2 Critical / 119 High vs 0 Critical / 56 High on the default image), so the 56 High OS findings stay documented with compensating controls; WAL replay is operator-only; cost cap, cancellation, adaptive loop, SEC connector and provider-recovery layers are opt-in. `/ready` and the rate-limit default remain unchanged by contract and are hardened at config/deployment level.

## 2026-11-25 Addendum — Engineering follow-up to the independent audit

The independent audit (`internal-docs/AUDIT_2026-11-25.md`) found that the 2026-11-24 hardening existed only in an uncommitted tree, and identified nine engineering-side defects. All nine were fixed with regression tests: forwarded-header trust, untrusted-content delimiter escaping, external-API budget classification for live web tools, wiring of the adaptive-iteration setting, a hard `SearchReliability` deadline, conservative token charging when provider usage is absent, LRU cache eviction, two strengthened test assertions, and a bounded decision log. `uv.lock` was regenerated for `defusedxml`, so the CI lock gate passes. Ruff and strict MyPy are green. No commit, push, PR or deployment was performed. Remaining engineering work and owner-side actions are listed in the audit report; they are not claimed complete. A public URL still requires deploying `render.yaml` with hosted secrets and PostgreSQL.
