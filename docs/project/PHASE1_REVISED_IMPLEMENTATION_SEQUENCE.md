# Phase 1 Revised Implementation Sequence

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

## Corrected order (self-hosted first)

### Phase 2 — AI provider ecosystem (F1–F4)
- Native OpenAI/Anthropic/Gemini adapters (optional SDK deps, mocked tests, opt-in real tests).
- Capability discovery per model; streaming where supported.
- Paid-usage policy + consent + cost controls (owner decision required).
- F4: investigate official subscription access; document unsupported if none.

### Phase 3 — Tenant security foundation (F7) [GATE] — REVISED: preserve + remediate existing code (exists, uncommitted, pending independent review + owner acceptance)
- Tenant models + migrations; TenantContext; RLS + non-superuser role; pool reset verification.
- RBAC (existing roles); tenant-aware storage/RAG/cache; existing audit logging (P0-5 wires security events only). OIDC SSO and tenant export/deletion removed (U-5, Features 14 and 17).
- Cross-tenant isolation test suite (release-blocking).
- F9 is removed (U-5); F7 cross-tenant isolation tests remain release-blocking for any release.

### Phase 4 — Retrieval, storage, multimodal (F5, F6, F8)
- HNSW + benchmarks (recall ≥0.95, exact fallback, safe migration, rollback).
- NASArtifactStore (mounted volumes, path safety, integrity, retries, tenant paths).
- OCR/video/STT/vision completion, timestamped evidence, async jobs, resource limits.

### Phase 5 — Public SaaS deployment (F9) — REMOVED (U-5, Feature 13)

### Phase 6 — Integration & final acceptance
- Integrate streams, run regression + new tests, security/tenant/provider/storage/RAG/media tests, benchmarks, Docker/native validation, docs reconciliation, one consolidated full suite.

## Parallelization (post-interface lock)

- A (F1–F3) and B (F7) can run in parallel after contracts locked.
- C (F6) and D (F5) can run in parallel after B's tenant path contract.
- E (F8) depends on A + C + job contracts.
- F9 removed (U-5, Feature 13); no F9 stream.

## Critical path

F7 (tenant security: preserve + remediate existing code). F9 removed (U-5). F1–F3 and F5/F6 can progress in parallel for self-hosted delivery.
