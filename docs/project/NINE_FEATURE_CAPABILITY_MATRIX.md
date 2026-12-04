# Nine-Feature Capability Matrix (F1–F9)

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Baseline: `e6d78cc` · Integration branch: `adr-completion-integration` · Date: 2026-12-01. Read-only assessment for the Dual-Deployment Program. Reuses prior evidence; no implementation started.

Classification legend: IMPLEMENTED AND VERIFIED / IMPLEMENTED BUT NEEDS VALIDATION / PARTIALLY IMPLEMENTED / NOT IMPLEMENTED / BLOCKED BY ENVIRONMENT OR PROVIDER.

## F1 — Native OpenAI API
- **NOT IMPLEMENTED.** No OpenAI SDK/adapter/settings. (Local OpenAI-compatible gateway exists for self-hosted endpoints only.)
- Policy: User/Organization-Controlled Provider Selection and Spending Policy finalized (free/paid/local/self-hosted all supported; paid requires consent + budget).

## F2 — Native Anthropic API
- **NOT IMPLEMENTED.** No adapter/settings. Same provider-selection policy applies.

## F3 — Native Gemini API
- **NOT IMPLEMENTED.** No adapter/settings. Same provider-selection policy applies.

## F4 — Subscription integrations
- **NOT IMPLEMENTED.** No subscription connectors. Consumer subscriptions ≠ API access. Document as unsupported unless official path exists. No session scraping.

## F5 — Advanced pgvector HNSW
- **NOT IMPLEMENTED.** Exact cosine search only (`<=>`, sequential scan). No HNSW/IVFFLAT index or migration. Memory subsystem uses Chroma HNSW separately.
- Needs: benchmark harness (exists: `scripts/benchmark_pgvector.py`), recall ≥0.95 evidence, safe migration.

## F6 — Dedicated NAS storage adapter
- **NOT IMPLEMENTED.** No `NASArtifactStore`. Local FS can target mounted NFS/SMB (operator-managed). S3/MinIO adapter exists.

## F7 — Multi-tenant isolation (core isolation kept; OIDC SSO/RBAC expansion and Audit & Compliance expansion removed, U-5)
- **EXISTS — UNCOMMITTED; pending independent review + owner acceptance (Phase 3; previously labelled PARTIALLY IMPLEMENTED).** Tenant/user/membership/role/audit models + migration 0003 (tenant tables, tenant_id columns, RLS policies). TenantContext (contextvars), RBAC (Owner/Admin/Researcher/Viewer roles; permissions research.create/read/delete, tenant.read, provider.configure), audit service, tenant provisioning, tenant-aware RAG retrieval + artifact storage paths. Cross-tenant unit + integration tests. App-role RLS enforcement remains environment dependent.

## F8 — Live video, OCR & STT
- **PARTIALLY IMPLEMENTED.** OCR (optional engine), video frame extraction (ffmpeg/PyAV), STT (local + free API), vision via guarded gateway, bounded downloads + SSRF. Needs validation (engines/backends not in CI). Async job orchestration and richer timestamp evidence partial.
- Blockers: OCR engines, ffmpeg/PyAV, Whisper, vision keys absent in CI.

## F9 — Public SaaS deployment — REMOVED (U-5, Feature 13)
- **NOT IMPLEMENTED.** Docker self-hosted foundation exists (digest-pinned, non-root). No tenant provisioning, quotas, workers, observability, backup/restore automation, health checks beyond `/health`.

## Summary counts
- NOT IMPLEMENTED: F1, F2, F3, F4, F5, F6 (6); F9 NOT IMPLEMENTED and removed (U-5)
- EXISTS, UNCOMMITTED, pending independent review + owner acceptance: F7
- PARTIALLY IMPLEMENTED: F8 (1)
- IMPLEMENTED AND VERIFIED: none of F1–F9 fully; F8 is the closest (partial).
- BLOCKED BY ENVIRONMENT/PROVIDER: F1/F3 live keys, F8 engines.

## Existing foundation (verified)
PostgreSQL-only persistence, pgvector exact search, provider-neutral gateway (OpenRouter + local), ArtifactStore (local/S3), bounded workflow, SSRF-protected media, Docker, CI/Ruff/MyPy, real-PG integration tests.
