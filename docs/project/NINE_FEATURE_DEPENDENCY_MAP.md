# Nine-Feature Dependency Map

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

## Dependency order

1. **F7 (multi-tenant; existing code, exists, uncommitted, pending independent review + owner acceptance)** is the foundation for tenant-aware F5/F6/F8. SaaS (F9) removed (U-5, Feature 13).
2. **F1–F3 (native providers)** extend `ModelGateway`; independent of F7 for self-hosted.
3. **F5 (HNSW)** depends on pgvector schema + tenant filter (F7) for tenant-bound deployments (SaaS removed, U-5); self-hosted can proceed without F7.
4. **F6 (NAS)** depends on `ArtifactStore` contract + tenant path scoping (F7).
5. **F8 (multimodal)** depends on provider (F1–F3), storage (F6), and job contracts (async job contract; F9 removed, U-5).
6. F9 (SaaS deployment): removed (U-5, Feature 13).

## Parallel streams (after interface lock)
- A: OpenAI/Anthropic/Gemini adapters (F1–F3)
- B: Tenant model/RLS/RBAC (F7, existing code; OIDC removed, Feature 14)
- C: NAS adapter + tests (F6)
- D: HNSW + benchmarks (F5)
- E: OCR/video/STT/evidence (F8) — depends on A/C/job contracts

## Shared files (single owner, sequenced)
- `models/model_gateway.py`, `core/provider_wiring.py` (A)
- DB migrations (B, then D/E)
- `scale/storage.py` (C)
- CI workflow (all — integrate last)
- `pyproject.toml` (all — integrate last)

## Risks
- F7 schema migration is the largest risk together with the RLS rollout (NULL-tenant rows are quarantined, never backfilled or assigned to a tenant).
- F1–F3 SDKs as optional deps; lockfile consistency.
- F5 HNSW migration requires recall evidence before default activation.
- F8 real-engine tests depend on environment.
