# Project Status

## Current Phase

Phase 8 (P2) — Performance and Scalability (APPROVED). P2-01 baseline, P2-02 HTTP pooling, P2-03 vector search and P2-04 RAG reranking are complete with recorded evidence; P2-05 and P2-06 remain NOT STARTED. Phase 0–7 remains complete and the P1 PostgreSQL migration is published.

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

Approved roadmap contract in `internal-docs/ROADMAP.md`; six registered tasks P2-01 through P2-06 in `internal-docs/TASKS.md`. **P2-01 COMPLETE** (offline harness, 5 tests, baseline JSON with median/p95 at 1000 vectors / dimension 64). **P2-02 COMPLETE** (managed shared HTTP client with bounded limits; 6 pooling tests + 24 STT tests; no latency claim because P2-01 has no HTTP scenario). P2-03 COMPLETE: exact-score/heap top-k optimization; 10 parity tests; vector retrieval median 26.8175 → 4.5923 ms and RAG retrieval 29.0865 → 18.084 ms (25-rep benchmark). P2-04 COMPLETE: optional reranking behind `ADR_RAG_RERANK` (default off), lexical fallback, safe failure handling, 8 tests including offline Precision@K/Recall@K/MRR evaluation. Final suite: **1317 passed, 57 skipped** on disposable PostgreSQL; Ruff, MyPy src/win32 and lock check pass. P2-05/P2-06 remain NOT STARTED. Git delivery preparation only: no commit/push without separate approval.

## Next Phase

Phase 8 (P2) — next proposed first task: **P2-01 Performance Benchmark Baseline** (deterministic offline measurement; median and p95). Earlier Phase 8 candidates (live-mode integration/eval runs, OCR for scanned PDFs, video input, persistent API sessions) remain deferred and are outside the approved P2 scope.

## Blockers

- None blocking the approved documentation roadmap. P2 implementation is gated by separate owner authorization for each task; P2-01 has not been authorized for implementation.
- Live research and paid API paths remain opt-in and are not part of mandatory validation (`ADR_LIVE_TESTS` unset by default); this is an intentional cost/safety boundary, not a P2 blocker.

## Last Updated

2026-11-20
