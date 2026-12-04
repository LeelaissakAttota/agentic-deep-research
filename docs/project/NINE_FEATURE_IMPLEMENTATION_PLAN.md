# Nine-Feature Implementation Plan

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Phase 1 (this document) is read-only assessment. Implementation starts only after owner sends `START IMPLEMENTATION — PHASES 2–6`.

## Phase 2 — AI provider ecosystem (F1–F4)
- Implement native OpenAI, Anthropic, Gemini adapters behind `ModelGateway`.
- Capability discovery per model; streaming where supported; embeddings (OpenAI/Gemini).
- Mocked tests (no credentials); opt-in real-provider tests.
- Provider selection follows User/Organization-Controlled Provider Selection and Spending Policy (free/paid/local/self-hosted; consent + budget; no silent paid requests).
- F4: investigate official subscription access; document unsupported if none.

## Phase 3 — Tenant security foundation (F7) — REVISED: preserve + remediate existing code; no F7 expansion
- Preserved (exists, uncommitted, pending independent review + owner acceptance): tenant models + migrations 0003–0006; TenantContext; RLS with non-superuser role; RBAC (existing roles); tenant-aware storage/RAG/cache; existing audit logging; cross-tenant isolation tests; tenant-bound token mode (self-hosted).
- Removed (U-5, Feature 14): OIDC SSO and RBAC expansion. Removed (U-5, Feature 17): audit-and-compliance expansion and tenant export/deletion. The enterprise-only code is deleted; core P0 tenant-security code (tenant context, RLS, existing RBAC roles, security-event audit logging, tenant-bound tokens, resume ownership) is kept.
- Remaining work = P0 security remediation of existing code: P0-1 (F-02, F-04), P0-3 (F-09), P0-2 (F-01), P0-4 (F-03), P0-5 (F-05, security events only: authentication failures, authorization denials, permission violations, tenant-isolation violations, security-sensitive admin actions), P0-6 (E2E + report).

## Phase 4 — Retrieval, storage, multimodal (F5, F6, F8)
- HNSW retrieval + benchmarks (recall ≥0.95, latency evidence, exact fallback, safe migration).
- `NASArtifactStore` (NFS/SMB mounted volumes, path safety, integrity, retries).
- OCR/video/STT/vision pipeline completion, timestamped evidence, async jobs, resource limits.

## Phase 5 — Public SaaS deployment (F9) — REMOVED (U-5, Feature 13)
- Self-hosted operational items (backup/restore, health checks, observability) remain tracked under the existing P7 roadmap tasks (`internal-docs/ROADMAP.md` P7-04, P7-06).

## Phase 6 — Integration & final acceptance
- Integrate streams, run regression + new tests, security/tenant/provider/storage/RAG/media tests, benchmarks, Docker/native validation, docs reconciliation, one consolidated full suite.

## Success criteria
- F1–F3: official API integration, mocked + opt-in real tests, error/timeout/retry/redaction tests.
- F4: official support evidence or documented unsupported.
- F5: recall@k ≥0.95, latency evidence, exact fallback.
- F6: NFS/SMB tests, path safety, integrity, tenant separation.
- F7 (existing code): cross-tenant denial, RLS under a restricted NOBYPASSRLS role, pool isolation, RBAC (existing roles), security-event audit logs (P0-5). OIDC removed (Feature 14).
- F8: real sample I/O tests, timestamp evidence, resource limits, privacy.
- F9: removed (U-5, Feature 13); no F9 acceptance criteria.

## Estimated scope
Large (multi-phase). Self-hosted first; SaaS removed (U-5). Many items depend on environment/credentials and may be deferred with documented next steps.
