# Stage 0 — Repository & Architecture Baseline Audit (Workstream A)

**Scope label:** every finding in this report is **[box copy, not laptop]** — evidence comes from the read-only box extract `/workspace/adr-scope-audit` of `C:\Users\leela\Desktop\My Projects\agentic-deep-research`. The laptop was offline; Leela approved auditing this copy.
**Date:** 2026-12-04 (IST) · **Mode:** READ-ONLY · **Auditor:** Grok Bot (independent)
**Proposed report — not written into the repository.**

## 1. Executive summary
- The repository root is verified and unambiguous: `.git/` is a real directory, `.git/HEAD` = `ref: refs/heads/main`, `main` = `ba974cf8387a292926fb1290809ff26a2a6223f0`.
- There are 9 worktrees under `.worktrees/`. Their `.git` files point to Windows paths (`gitdir: C:/Users/leela/...`), so `git status` cannot run inside them on the box. State was reconstructed read-only by comparing file hashes against the branch commit (`git hash-object` without `-w`, `git rev-parse <commit>:<path>`). No worktree repair was run.
- All 9 branches point to `e6d78cc`. `main` = `e6d78cc` + 1 docs-only commit (`ba974cf`, 4 `PHASE4_*` spec files, +648 lines).
- **Committed `main` has no multi-tenant (F7) code.** It has migrations 0001–0002 only. All F7 tenancy code, migrations 0003–0006, native provider gateways and the P0 fixes exist **only as uncommitted files** in `adr-completion-integration` (40 modified tracked files + 77 untracked files).
- Core platform components (orchestrator, 5 agent roles, hybrid RAG, evidence/citation/H5 verification, HITL, PostgreSQL persistence, API/CLI/dashboard/MCP) are **present in code**. No test was executed in this audit, so "IMPLEMENTED" means *code present and wired by static reading*, not *runtime-verified*.

## 2. Methodology
1. Verified the root first (directory listing, `.git/HEAD`, `.git/refs/heads/main`, `.git/worktrees/*/HEAD`, worktree `.git` files).
2. Took a file-list snapshot of the whole tree (path, size, mtime) before and after the audit to prove nothing changed.
3. Reconstructed worktree status per file: tracked files of `e6d78cc` compared by blob hash; untracked files = files on disk not in the tree, minus files ignored by `.gitignore` (`git check-ignore --no-index`).
4. Static reading of source with `rg`/`sed`. No tests, no installs, no DB, no `uv sync`, no alembic.
5. Prior box work in `/workspace/adr-scope-plan/` was re-checked against the files, not copied blindly.

## 3. Repository baseline (EVIDENCE)
| Item | Value | Evidence |
|---|---|---|
| Root | `/workspace/adr-scope-audit` (box copy) | `ls -la`; `.git/` directory present |
| HEAD | `main` @ `ba974cf` "docs: add Phase 4 implementation specs and readiness report" | `.git/HEAD`, `.git/refs/heads/main` |
| main vs `e6d78cc` | +4 docs files only (`docs/project/PHASE4_F5/F6/F8_IMPLEMENTATION_SPEC.md`, `PHASE4_READINESS_REPORT.md`) | `git diff --stat e6d78cc ba974cf` |
| Python | `requires-python = ">=3.11,<3.14"`; Docker base `python:3.13-slim-trixie@sha256:7249…` | `pyproject.toml:10`; `Dockerfile:5` |
| Package | `agentic_deep_research` 1.2.0, `src/deep_research` (191 `.py` files on main) | `pyproject.toml:6-7` |
| Entry points | 7 console scripts | `pyproject.toml:99-106` |
| Migrations on main | `0001_baseline`, `0002_grounded_rag_chunks` | `alembic/versions/` |

### 3.1 Worktrees (all branch heads = `e6d78cc`)
| Worktree | Modified tracked | Untracked (not ignored) | Content |
|---|---|---|---|
| `adr-completion-integration` | **40** | **77 files** | F7 `tenancy/` (10 files, 964 lines), migrations 0003–0006, native providers (`models/providers/{anthropic,gemini,openai,openai_compat}_gateway.py`, `models/capabilities.py`), P0-1 fixes, P0-2 Steps 0–1, 16 new test files, ~40 docs |
| `adr-p0-3-f09` | 1 (`api/error_handlers.py`) | 3 (`P0-3_F09_IMPLEMENTATION_REPORT.md`, `PROJECT_CONTINUATION_CHECKPOINT.md`, `tests/unit/test_api_permission_error_status.py`) | P0-3 / F-09 403 handler |
| `adr-p0-4-f03` | 0 | 2 docs (`PROJECT_CONTINUATION_CHECKPOINT.md`, `docs/project/P04_F03_IMPLEMENTATION_REPORT.md`) | docs only |
| `adr-opencode-a03` | 2 | 1 test | secret-metadata detection |
| `adr-opencode-a05` | 5 | 1 test | external request budget |
| `adr-opencode-a06` | 4 | 1 test | RAG backend policy |
| `adr-hermes-h1-media` | 2 | 0 | media remote |
| `adr-hermes-h2-citations` | 2 | 0 | citation verification |
| `adr-hermes-h3-devops` | 0 | 0 | clean |

**Conflicting record (not resolved):** the laptop-side records say `adr-completion-integration` has **86** `git status` entries (P0-2 notes `docs/project/P0-2_WORKING_NOTES.md:4,16` say 83 before Steps 0–1). This box count is **40 modified + 77 untracked files**. `git status --porcelain` collapses untracked directories (for example, `src/deep_research/tenancy/` is one entry), so the two counts measure different things. `git status` cannot be run here to reconcile them.

## 4. Component classification
Status legend: IMPLEMENTED (code present and wired, static) · PARTIALLY IMPLEMENTED · MISSING · BROKEN · NOT VERIFIED. "main" = committed; "wt" = integration worktree (uncommitted).

| # | Component | Status | Evidence (file:line) | Notes |
|---|---|---|---|---|
| A1 | FastAPI app layer | IMPLEMENTED | `api/main.py:505` `/health`, `:514` `/ready`, `:540` `/version`, `:556` `/metrics`, `:582` `POST /research`, `:617` `GET /research/{session_id}`; bearer dependency `require_research_token` | Docker CMD `uvicorn deep_research.api.main:app` (`Dockerfile:50`) |
| A2 | Control API (operator/HITL) | IMPLEMENTED | `control/api.py:150-443` (30 routes), `require_token` → `SCOPE_ADMIN` (`control/api.py:113-118`), docs/openapi disabled (`:141`) | `/share/{share_id}` is public by design, gated by share token (`:443-460`) |
| A3 | Agent orchestration engine | IMPLEMENTED | `core/orchestration/master_research_orchestrator.py:124`; `parallel.py`, `supervisor.py`, `step_gate.py` | |
| A4 | Planning / Research / Analysis / Evaluation / Report agents | IMPLEMENTED | `planning_agent.py:63,89`; `research_agent.py:11`, `live_research_agent.py:65`; `analysis_agent.py:13,43`, `live_analysis_agent.py:110`; `evaluation_agent.py:38,112`, `llm_agents.py:220`; `report_agent.py:32,78` | Deterministic + LLM variants |
| A5 | Hybrid RAG | IMPLEMENTED (default **off**) | BM25 + RRF `rag/hybrid.py:21,41`; pgvector store `rag/pg_store.py`; `RagSettings.enabled=False` `rag/config.py:20`; index policy `auto/local/pgvector` `rag/config.py:27` | `auto` silently uses a local index when PG is unavailable (`rag/pg_store.py:228`), see security report S-07 |
| A6 | Evidence & citation engine | IMPLEMENTED | `evidence/{citation,claim,evidence,scoring,source}.py`; `verification/citation_verification.py:142-196`; H5 policy `verification/claim_verification_policy.py:1,36` | H5 is fail-closed (heuristic verdicts never count as verified) |
| A7 | HITL workflows | IMPLEMENTED | `core/orchestration/step_gate.py:1,11`; approve/reject/retry `control/api.py:237-245`; approvals list `:279` | One shared admin scope; operator name is a self-asserted header (`control/api.py:94-96`) |
| A8 | PostgreSQL persistence | IMPLEMENTED (main); tenant wiring PARTIALLY IMPLEMENTED (wt) | fail-closed factory `persistence/factory.py:18-43`; URL normalisation `sqlalchemy_repository.py:41-64`; pooling `:232-275`; wt tenant transactions `sqlalchemy_repository.py:346-476` | See the PostgreSQL report |
| A9 | Migrations | IMPLEMENTED (main 0001–0002); wt 0003–0006 **NOT VERIFIED** (0006 has no record of being applied anywhere) | chain `0001→0002→0003→0004→0005→0006` (`alembic/versions/*: revision/down_revision`); wt `persistence/migrations.py:68` requires head `0006` | |
| A10 | Multi-tenancy (F7) | PARTIALLY IMPLEMENTED, uncommitted (wt only) | `tenancy/` 10 files; RBAC 0 callers; audit 0 callers | Wording per U-2: *exists, uncommitted, pending independent review + owner acceptance* |
| A11 | CLI | IMPLEMENTED | `cli.py:86-104` (run, rag-backfill, setup-rag, rag-eval, graph-sync), `:223` | operator-only (D5) |
| A12 | Streamlit dashboard | IMPLEMENTED (optional extra) | `dashboard/app.py:20`; RAG unscoped `dashboard/app.py:250-255` (F-17) | loopback (`docker-compose.yml`, `127.0.0.1` binds) |
| A13 | MCP server | IMPLEMENTED | `mcp_server.py:106`; no auth layer (stdio, operator-only per D5) | |
| A14 | Worker / queue / scale | IMPLEMENTED (optional) | `scale/worker.py`, `scale/queue.py:70-128` (rq/redis), `scale/storage.py:111` (S3) | |
| A15 | Config & env management | IMPLEMENTED | `core/config.py` (pydantic-settings, 10 `SecretStr` fields), `scale/config.py` (8 `SecretStr`), `.env.example` | no `.env` present in the extract (not read) |
| A16 | Native providers F1–F3 | PARTIALLY IMPLEMENTED (wt only) | `core/provider_wiring.py:58-61,90,115`; F-10: `agentic` path depends on OpenRouter key | |
| A17 | Long-term memory | IMPLEMENTED (optional) | `memory/factory.py:20-44`; Chroma `memory/vector_store.py:117-160` | not tenant-partitioned (security report S-08) |

## 5. Findings
| ID | Severity | Finding | Evidence | Verified? |
|---|---|---|---|---|
| ARCH-01 | HIGH | All F7 code, migrations 0003–0006, native providers and every P0 fix exist only as uncommitted files in one worktree, so one accidental clean or reset loses them | file-hash comparison (§3.1) | VERIFIED (box copy) |
| ARCH-02 | MEDIUM | 9 worktrees branch from the same `e6d78cc`, with overlapping edits to the same files: `research_service.py` (wt and a03), `rag/*` (wt and a06), `error_handlers.py` (wt and p0-3), `citation_verification.py` (wt and h2), `media/remote.py` (wt and h1). Integration conflicts are certain | §3.1 | VERIFIED |
| ARCH-03 | MEDIUM | The F-09 403 handler is implemented twice, in wt (`api/error_handlers.py:178`) and in `adr-p0-3-f09` (`:136`). Both return `{"detail":"permission denied"}`, but the names and log keys differ | both files | VERIFIED |
| ARCH-04 | MEDIUM | wt runtime requires Alembic head `0006` (`persistence/migrations.py:68`), but no evidence shows 0006 was ever applied, and the last recorded DB state is `0005` (`P0-2_WORKING_NOTES.md:25`) | | VERIFIED (code) / NOT VERIFIED (DB) |
| ARCH-05 | LOW | Docs disagree on F7 status in 6+ ways (CONFLICTS C1) | `/workspace/adr-scope-plan/review/CONFLICTS.md` | VERIFIED |
| ARCH-06 | INFO | The repo contains no "Feature 13/14/17/18" numbering (see the feature scope report) | `rg` = 0 hits | VERIFIED |

## 6. Verified vs unverified
- VERIFIED (static, box copy): repo root, branch heads, per-file worktree deltas, component presence, call sites.
- NOT VERIFIED: any runtime behaviour, test pass counts (2075 vs 2139 conflict, F-08), migration state of any DB, the laptop tree being identical to this copy.

## 7. Risks & recommendations (recommendations only)
1. Back up the uncommitted worktree, for example with a read-only archive, before any further agent runs (ARCH-01).
2. Integrate in the order D8 requires: P0-3 first. Pick **one** F-09 handler and drop the duplicate only with owner approval (ARCH-03).
3. Before P0-2 claims completion, apply 0006 to a disposable PostgreSQL and record it (ARCH-04).

## 8. Blockers
- B-A1: The laptop is offline, so this baseline cannot prove the laptop repo equals this copy.
- B-A2: `git status` cannot run in the worktrees on the box (Windows gitdir). Entry counts are reconstructed, not native.
