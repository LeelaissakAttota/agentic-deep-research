# Dual-Deployment Architecture

> **Scope revision — U-5 APPROVED 2026-12-04 (applied).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status: P0 tenant context, RLS and existing RBAC are merged on main and unit-verified (FV-01/02/03); removed enterprise features have no active code. PostgreSQL remains the only supported database.

One modular codebase. **Self-Hosted** is the only deployment profile; the Public SaaS profile is removed (U-5, Feature 13). No second application.

## 1. Deployment profiles

- **Self-Hosted:** individual/small-org/enterprise-controlled infra. User-managed credentials, local PostgreSQL, NAS/S3-compatible storage, Docker Compose + native install. Full feature set available; operator owns data and backups.
- Public SaaS profile: removed (U-5, Feature 13). Tenant-bound token mode remains available for self-hosted deployments.

## 2. Core contracts (existing + extensions)

1. `ModelGateway` — provider adapters, capability discovery, normalized errors, streaming, usage metadata. Existing: OpenRouter, local OpenAI-compat. **Missing:** native OpenAI/Anthropic/Gemini (F1–F3).
2. `ArtifactStore` — local FS, S3/MinIO. **Missing:** NAS adapter (F6).
3. `RetrievalEngine` — exact cosine plus a partial HNSW index (Alembic 0007, 256-dimension rows) and deterministic hybrid/GraphRAG evaluation (FV-04/06/07).
4. `TenantContext` — merged on main and enforced by tenant-bound tokens and RBAC (FV-01/02/03).
5. `MultimodalPipeline` — partial (OCR, frames, STT, vision) (F8).
6. `DeploymentProfile` — self-hosted only; SaaS profile (F9) not implemented and removed (U-5).

## 3. Tenant isolation (tenant-bound self-hosted mode; SaaS profile removed, U-5)

Tenant context derived from authenticated identity + authorized membership (never from untrusted headers). PostgreSQL RLS with a non-superuser app role, FORCE RLS where appropriate. Tenant-aware: storage paths, RAG/vector filters, cache keys, background jobs, reports. RBAC: Owner/Admin/Researcher/Viewer (research and provider permissions only). OIDC SSO removed (Feature 14). Audit logs (existing; P0-5 = security events only). Tenant export/deletion removed (Feature 17). (P0 tenant context, RLS and existing RBAC are merged and unit-verified; FV-01/02/03.)

## 4. Storage & data

- Authoritative state: PostgreSQL (mandatory). RAG: pgvector (exact; HNSW optional).
  *(Correction 2026-12-06: the optional HNSW index is the reversible Alembic revision
  `0007_hnsw_rag_embedding`, covering 256-dimension rows; other dimensions stay exact.)*
- Artifacts: `ArtifactStore` (local/S3/NAS). Tenant-scoped paths in self-hosted tenant-bound mode.
- Backups: logical + PITR (verified); full-cluster restore is operator procedure.

## 5. Provider ecosystem

- Free-first policy preserved. Local + OpenRouter today. Native OpenAI/Anthropic/Gemini adapters (F1–F3) and subscription investigation (F4) are pending.
- No silent external fallback; credentials as `SecretStr`; redaction.

## 6. Multimodal pipeline (F8)

OCR (optional engine), video frame extraction (ffmpeg/PyAV), audio transcription (local + free API), vision via guarded gateway, timestamped/page/frame evidence, bounded downloads + SSRF protection, resource limits, async jobs with retry/cancellation.

## 7. Deployment

- Self-hosted: Docker Compose (digest-pinned, non-root) + native install. Env config, secrets, migrations.
- SaaS operations (F9): removed (U-5, Feature 13).

## 8. Implementation status vs. future

See `docs/project/NINE_FEATURE_CAPABILITY_MATRIX.md` and `docs/acceptance/FV18_ACCEPTANCE_MATRIX.md` for current status. SaaS, SSO and org-admin items are removed; self-hosted delivery, HNSW, document/AV ingestion and the fail-closed publication gate are on main.
