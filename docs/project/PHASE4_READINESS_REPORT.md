# Phase 4 Readiness Report — F5, F6, and F8

> **Scope revision — U-5 APPROVED 2026-12-04 (applied).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status: P0 tenant context, RLS and existing RBAC are merged on main and unit-verified (FV-01/02/03); removed enterprise features have no active code. PostgreSQL remains the only supported database.

**Status:** Preparation only. No implementation authorized or performed.  
**Branch snapshot:** `adr-completion-integration` at `e6d78cc` (2026-12-01).  
**Primary session ownership:** F7 Multi-Tenant Isolation. This report does not modify F7 or any shared implementation file.  
**Architecture constraints:** PostgreSQL only; provider-neutral architecture; exact vector retrieval preserved; ArtifactStore abstraction preserved; tenant isolation preserved; HNSW not default without benchmark evidence; no mandatory Redis without justification.

## 1. Current capability assessment

| Feature | Classification | Readiness | Notes |
|---|---|---|---|
| F5 Advanced HNSW Vector Retrieval | Implemented (FV-04/06/07) | PASS WITH LIMITATIONS | Exact cosine search remains the default; optional partial HNSW index (Alembic 0007) verified on real PostgreSQL; deterministic and real-world benchmarks exist. |
| F6 Dedicated NAS Adapter | Not implemented | PASS WITH LIMITATIONS | `ArtifactStore` abstraction exists; local/S3 implementations exist; mounted volumes can use local store. |
| F8 Multimodal Completion | Partially implemented | PASS WITH LIMITATIONS | OCR, video frames, STT, vision, and media pipeline exist but are optional and environment-dependent. |

## 2. Existing implementation evidence

### F5

- `src/deep_research/memory/vector_store.py`: exact cosine search with cached norms and heap top-k.
- `src/deep_research/rag/index.py`: exact dot-product search; optional FAISS `IndexFlatIP` and NumPy; pgvector exact `<=>`.
- `src/deep_research/rag/pg_store.py`: migration-backed pgvector exact cosine search with dimension and session filters.
- `alembic/versions/0002_grounded_rag_chunks.py`: additive pgvector table, no ANN index.
- `src/deep_research/persistence/schema.py`: RAG table and index, no HNSW/IVFFLAT.
- `scripts/benchmark_pgvector.py`: exact cosine benchmark with median/p95 and recall statement.
- `src/deep_research/performance/benchmark.py`: deterministic offline benchmark harness.

### F6

- `src/deep_research/scale/storage.py`: `ArtifactStore` Protocol, `LocalArtifactStore`, `S3ArtifactStore`, `build_artifact_store`, `safe_key`, `save_export`.
- `src/deep_research/scale/config.py`: scale settings and secret handling.
- `src/deep_research/control/api.py`: artifact save/list/download endpoints.
- `tests/unit/test_scale_storage.py`, `tests/unit/test_phase6_edge_cases.py`: storage tests.

### F8

- `src/deep_research/tools/ocr.py`: OCR engine probe and text extraction.
- `src/deep_research/media/frames.py`: ffmpeg/PyAV frame extraction and audio extraction.
- `src/deep_research/media/transcribe.py`: local and API STT.
- `src/deep_research/media/pipeline.py`: end-to-end media analysis.
- `src/deep_research/tools/media_tool.py`: timestamped media evidence.
- `src/deep_research/scale/jobs.py`, `queue.py`, `worker.py`: research job execution.
- `docs/architecture/MULTIMODAL_ARCHITECTURE.md`: async job contract and resource limits.
- `docs/SCALE.md`: media configuration and limitations.

## 3. Missing components

### F5
- HNSW/IVFFLAT migration and index.
- ANN query mode and tuning.
- Recall@k evaluation dataset and measurement.
- HNSW latency comparison.
- Tenant-filtered ANN integration.

### F6
- `NASArtifactStore`.
- NAS-specific retry, integrity, locking, and health checks.
- Tenant path scoping.
- Real-mount integration test strategy.

### F8
- Real engine validation in CI.
- Multimodal async job persistence and state machine.
- Retry/dead-letter handling for media jobs.
- Per-tenant job ownership and artifact permissions.
- Resource accounting and enforcement.
- Citation validation integration.

## 4. Dependencies between the three features

- F5 depends on F7 for tenant-scoped ANN in tenant-bound deployments (SaaS removed, U-5); self-hosted exact search can proceed earlier.
- F6 depends on F7 for tenant path scoping; self-hosted mounted volumes can use `LocalArtifactStore`.
- F8 depends on F1–F3 for vision providers, F6 for media artifact storage, and F7 for tenant isolation.
- F5 and F6 are otherwise independent at the code level.
- F8 is the most dependent and should be sequenced after F6 and F7.

## 5. Recommended implementation order

1. F7 independent review, verification and owner acceptance (existing code; no F7 expansion).
2. F5 exact-search benchmark evidence and opt-in HNSW evaluation.
3. F6 adapter evaluation and, if justified, implementation.
4. F8 validation of existing partial implementation.
5. F8 async job persistence and tenant integration.
6. F9 SaaS deployment: removed (U-5, Feature 13).

## 6. Technical architecture

- PostgreSQL remains the only database.
- Exact vector search remains default.
- HNSW is opt-in and benchmark-gated.
- `ArtifactStore` abstraction remains the storage boundary.
- Media pipeline remains optional and fail-closed.
- Async jobs use PostgreSQL-backed state, with Redis optional and justified.
- Tenant context must be trusted and propagated to DB, storage, RAG, cache, and jobs.

## 7. Database and migration requirements

- F5: new migration after F7 tenant migration; additive HNSW index; no data loss.
- F6: no new tables for basic adapter; tenant metadata follows F7.
- F8: new multimodal job table(s) after F7 tenant migration.
- All migrations must be forward-only and non-destructive.
- Downgrades remain no-op by project policy.

## 8. Security considerations

- No cross-tenant vector, artifact, job, or media access.
- Tenant IDs must never come from untrusted headers.
- RLS policies must be preserved or extended.
- Path traversal prevention for storage.
- Checksum verification for NAS artifacts.
- External provider consent before sending private media.
- Redaction of secrets and private content in logs, metrics, and traces.

## 9. Test strategy

- F5: parity tests, migration tests, tenant isolation tests, environment-gated benchmarks.
- F6: path safety, atomic writes, checksums, retry classification, tenant isolation, optional real-mount tests.
- F8: state transition, retry, idempotency, cancellation, timeout, resource limits, citation validation, engine-gated integration tests.
- All mandatory tests remain offline and $0.
- Full quality gates after implementation.

## 10. Acceptance criteria

### F5
- Recall@k >= 0.95 on representative dataset.
- Measurable HNSW latency improvement.
- Exact search remains available as fallback.
- HNSW not default without benchmark evidence.

### F6
- `NASArtifactStore` implements `ArtifactStore` if implemented.
- Safe path handling and integrity checks.
- Bounded retry behavior.
- Tenant isolation verified when F7 is available.

### F8
- Existing OCR/video/STT validated with optional dependencies.
- Async job contract implemented and persisted in PostgreSQL.
- Retry, cancellation, timeout, and dead-letter behavior tested.
- Resource limits enforced.
- Page/frame/time citations validated.
- Tenant-aware artifact permissions verified when F7 is available.

## 11. Risks and blockers

- F7 core isolation is merged on main (P0-2..P0-5; FV-01/02/03); production-exercised RLS under pooled connections and live tenant provisioning remain unverified.
- Optional engines and providers are absent in CI.
- Real NAS and media tests require environment access.
- HNSW recall may not meet threshold; exact search remains default.
- Async job persistence adds migration and recovery complexity.
- Provider keys and consent requirements may defer F8 validation.

## 12. Estimated implementation complexity

- F5: Medium to large (M-L).
- F6: Medium (M).
- F8: Large (L).
- Total Phase 4 preparation indicates significant scope, with F7 as the release gate for tenant-bound deployments (SaaS removed, U-5).

## Readiness conclusions

- F5: PASS WITH LIMITATIONS.
- F6: PASS WITH LIMITATIONS.
- F8: PASS WITH LIMITATIONS.

No feature is ready for immediate implementation without owner authorization and, for tenant-isolation-grade behavior, F7 independent review and owner acceptance (SaaS removed, U-5).
