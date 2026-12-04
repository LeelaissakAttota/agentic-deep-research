# ADR Implementation Gap Plan

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Baseline `e6d78cc` · Integration branch `adr-completion-integration`.  
Source: `CAPABILITY_MATRIX.md` + code inspection. No broad implementation has been started in Session 1.

## 1. Guiding rules

- Preserve the existing PostgreSQL-only persistence policy; no SQLite.
- Do not rewrite working implementations for style.
- Do not claim unsupported features complete.
- If a feature cannot be implemented safely tonight, classify as DEFERRED with a concrete next step.
- All changes land in the integration worktree; main is untouched; no commits/pushes/PRs.

## 2. Stream ownership and file boundaries

| Stream | Scope | Primary files (exclusive ownership) | Depends on |
|---|---|---|---|
| **A — AI provider abstraction & config** | Document + narrow implementation of provider contract; add OpenAI-compatible local chat gateway behind opt-in config; update docs | `models/providers/*`, `core/config.py`, `core/provider_wiring.py`, `docs/*PROVIDER*` | none |
| **B — Storage abstraction & config** | Verify/document MinIO/S3 + local FS; add NAS/external-drive guidance; config docs | `scale/storage.py`, `scale/config.py`, docs | none |
| **C — Security, CI, dependency quality** | A-07 CI optional coverage, A-08 Docker security reassessment doc, A-09 altair mypy, A-11 dependency policy + gate, A-10 pgvector benchmark script | `.github/workflows/quality.yml`, `pyproject.toml`, `scripts/*`, `docs/policies/*`, `docs/SECURITY_*` | none |
| **D — RAG/media/dashboard gaps** | CI optional feature coverage for RAG/media (shared with C), media backend validation notes, export extras guidance | `tests/*`, `docs/*` | C for CI changes |

Integration owner reconciles shared files (`.github/workflows/quality.yml`, `pyproject.toml`, docs index) sequentially after streams.

## 3. Gap list (priority-ordered)

### P0 — Core / correctness / security (mostly already implemented; verify only)

| ID | Gap | Status | Action | Scope |
|---|---|---|---|---|
| G-01 | Core research workflow | IMPLEMENTED AND VERIFIED | None; verify in final validation | 0 |
| G-02 | PostgreSQL persistence | IMPLEMENTED AND VERIFIED | None | 0 |
| G-03 | RAG correctness (exact search, grounding) | IMPLEMENTED AND VERIFIED | None; keep exact search | 0 |
| G-04 | Citation reliability | IMPLEMENTED AND VERIFIED (integration worktree adds fail-closed) | Preserve | 0 |
| G-05 | Image/media processing | IMPLEMENTED BUT NEEDS VALIDATION | Document optional backends; add CI coverage (A-07) | S |
| G-06 | Media security | IMPLEMENTED AND VERIFIED | None | 0 |
| G-07 | Dashboard/report functionality | IMPLEMENTED AND VERIFIED (code-level) | None | 0 |
| G-08 | Installation reliability | IMPLEMENTED BUT NEEDS VALIDATION | Smoke-test Docker Compose locally if time | M |
| G-09 | Secrets & auth protections | IMPLEMENTED AND VERIFIED | None | 0 |

### P1 — Provider/storage/config

| ID | Gap | Status | Action | Scope |
|---|---|---|---|---|
| G-10 | Local AI provider integrations (chat) | NOT IMPLEMENTED | Implement opt-in OpenAI-compatible local chat gateway (Ollama/LM Studio/llama.cpp) behind `DEEP_RESEARCH_LOCAL_BASE_URL` + model; free/local guard; tests with MockTransport. Direct adapters for OpenAI/Anthropic/Gemini remain DEFERRED. | M |
| G-11 | External API provider integrations | NOT IMPLEMENTED (OpenRouter only) | Defer direct OpenAI/Anthropic/Gemini adapters; document unsupported. Only implement if time permits after G-10. | L (deferred) |
| G-12 | Subscription integrations | NOT IMPLEMENTED | Document as unsupported (no scraping/bypass). | S (docs only) |
| G-13 | Configurable file/object storage adapters | IMPLEMENTED BUT NEEDS VALIDATION | Document MinIO/S3/local FS usage; no code change | S |
| G-14 | Remote PostgreSQL configuration | IMPLEMENTED AND VERIFIED | Document | S |
| G-15 | Observability/ops | IMPLEMENTED BUT NEEDS VALIDATION | None (OTLP opt-in) | 0 |

### P2 — Security/quality (A-07..A-11)

| ID | Gap | Action | Scope |
|---|---|---|---|
| G-16 (A-07) | CI optional feature coverage | Add CI job/install for RAG+media extras with honest reporting; keep main job isolated. | M |
| G-17 (A-08) | Docker security reassessment | Reassess 53 High Trivy findings from existing evidence; document package/CVE/severity/exploitability/reachability/fix; no blind upgrades. trivy not installed locally → reuse docs evidence. | S |
| G-18 (A-09) | MyPy altair | Add `altair` (and `pandas`) to ignore_missing_imports override list (targeted, optional-module-specific; not broadening). Verify `mypy src` still clean. | S |
| G-19 (A-10) | pgvector tuning | Preserve exact search. Add benchmark script measuring recall/median/p95 for exact cosine on representative workloads (optional, env-gated). No HNSW migration without evidence. Document. | M |
| G-20 (A-11) | Dependency security policy | Create `docs/policies/DEPENDENCY_SECURITY_POLICY.md` with severity-based policy, blocking criteria, time-limited exceptions. Add CI step (advisory→blocking for critical) where feasible. | M |
| G-21 (PR #29) | av constraint | Leave unmerged; preserve `av>=12.0,<16`. | 0 |

### P3 — Deferred / future

| ID | Gap | Reason | Next step |
|---|---|---|---|
| G-22 | HNSW/approximate retrieval | No recall/latency evidence; exact search proven | Benchmark G-19, then decide migration |
| G-23 | NAS/external-drive dedicated adapters | Operator-managed paths suffice | Add if demand |
| G-24 | Advanced enterprise features (multi-tenant, SSO) | Removed 2026-12-04 (U-5) (Features 13/14/17/18): enterprise-only code removed, core tenant isolation kept | Not planned |
| G-25 | Direct OpenAI/Anthropic/Gemini adapters | No live keys; free-only policy; risk | Implement behind opt-in after provider contract tests |
| G-26 | Paid API usage | Policy decision required | Owner approval |

## 4. Genuine product decisions (none blocking; continue independent work)

- Whether to support paid providers at all (free-only policy currently). Default: keep free-only; document paid as opt-in future.
- Whether to default-enable human gate/supervisor in public deployments. Default: keep opt-in (backward compatible).

## 5. Parallelization plan (Session 2)

Independent streams (no shared files):
- **Stream A (provider)** owns `models/providers/*`, `core/config.py`, `core/provider_wiring.py` + provider docs.
- **Stream B (storage)** owns `scale/storage.py`, `scale/config.py` + storage docs.
- **Stream C (security/CI/quality)** owns `.github/workflows/quality.yml`, `pyproject.toml`, `scripts/*`, `docs/policies/DEPENDENCY_SECURITY_POLICY.md`, Docker reassessment doc.
- **Stream D (RAG/media/dashboard)** owns tests + RAG/media docs; coordinates CI optional coverage with Stream C.

Shared files (`.github/workflows/quality.yml`, `pyproject.toml`, docs index) are reconciled by the integration owner after streams complete.

Task dependency graph:
- G-10 (local chat gateway) depends on provider contract only → can start immediately.
- G-16 (CI optional coverage) depends on knowing which extras to install → can start immediately (RAG + media).
- G-18 (altair mypy) independent.
- G-19 (pgvector benchmark) independent.
- G-20 (dependency policy doc) independent.
- G-12 (subscription docs) independent.

## 6. Estimated scope summary

- S (small, <1 day): G-05 docs, G-12, G-13, G-14, G-17, G-18.
- M (1-3 days): G-08, G-10, G-16, G-19, G-20.
- L (deferred): G-11, G-22, G-24, G-25, G-26.

## 7. Features deferred (explicit)

Direct OpenAI/Anthropic/Gemini adapters, paid API usage, subscription integrations, HNSW/approximate retrieval, NAS/external-drive dedicated adapters, multi-tenant/SSO (removed (U-5) 2026-12-04: enterprise-only code removed, core tenant isolation kept), physical full-cluster restore, public deployment.

## 8. Success criteria for tonight

- Session 1 deliverables complete (done after this file).
- A-07..A-11 each has a documented status and, where safe, a code/doc change with targeted tests.
- Final validation: ruff + mypy clean; targeted pytest green; full suite run once at the end; Docker build if affected.
- No commits, pushes, PRs, merges, deploys, releases, or main modifications.
- Final report distinguishes implemented-and-verified / implemented-but-unverified / partial / deferred / blocked.
