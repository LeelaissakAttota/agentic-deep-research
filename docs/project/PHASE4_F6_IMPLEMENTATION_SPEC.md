# Phase 4 — F6 Implementation Specification: Dedicated NAS Adapter

**Status:** Preparation only. No implementation authorized or performed.  
**Branch snapshot:** `adr-completion-integration` at `e6d78cc` (2026-12-01).  
**Primary dependency:** F7 for tenant path scoping in tenant-bound deployments; self-hosted can use operator-managed mounts.  
**Readiness conclusion:** PASS WITH LIMITATIONS.

## 1. Objective

Evaluate and, if approved, implement a dedicated `NASArtifactStore` for mounted NFS/SMB volumes while preserving the existing `ArtifactStore` abstraction, safe path handling, atomic writes, integrity checks, retries, and tenant isolation.

No NAS implementation is authorized by this document.

## 2. Current capability assessment

### 2.1 Existing ArtifactStore contract

| Component | File | Evidence |
|---|---|---|
| Protocol | `src/deep_research/scale/storage.py` | `ArtifactStore` Protocol defines `put`, `get`, `list`. |
| Local store | `src/deep_research/scale/storage.py` | `LocalArtifactStore` writes under `root`, validates keys via `safe_key`, uses temp file + `replace`, enforces `MAX_ARTIFACT_BYTES`. |
| S3 store | `src/deep_research/scale/storage.py` | `S3ArtifactStore` supports MinIO/S3, fallback to local, bounded retries via boto config, size cap. |
| Factory | `src/deep_research/scale/storage.py` | `build_artifact_store()` selects S3 when configured, otherwise local. |
| Save export | `src/deep_research/scale/storage.py` | `save_export()` renders report and stores at `runs/<run_id>/<filename>`. |
| Config | `src/deep_research/scale/config.py` | `ScaleSettings` and secret handling. |
| Control API | `src/deep_research/control/api.py` | Artifact save/list/download endpoints. |
| Tests | `tests/unit/test_scale_storage.py`, `tests/unit/test_phase6_edge_cases.py` | Storage behavior and edge cases. |

### 2.2 Mounted NFS/SMB support today

Mounted NFS/SMB volumes can already be targeted by `LocalArtifactStore` if the mount point is supplied as `ADR_ARTIFACTS_DIR`. This is operator-managed and not a dedicated NAS adapter. It lacks NAS-specific retry, integrity, locking, and tenant scoping.

### 2.3 What is missing

- No `NASArtifactStore` implementation.
- No NAS-specific connection/health checks.
- No checksum/integrity verification after write.
- No retry/backoff for transient network failures.
- No file locking or conflict handling.
- No tenant namespace isolation in storage paths.
- No NAS integration test strategy with real or simulated mounts.
- No configuration for NAS mount path, share, credentials, or timeout.
- No documented safe handling for stale handles, partial writes, or mount remounts.

## 3. Recommended implementation order

1. Document operator-managed mounted-volume usage (no code change).
2. Define NAS adapter interface and configuration proposal.
3. Implement path safety and integrity checks.
4. Add retry and failure classification.
5. Add tenant scoping after F7.
6. Add integration tests with a temporary directory or test mount.
7. Evaluate whether a dedicated adapter is justified versus `LocalArtifactStore`.

## 4. Technical architecture

### 4.1 Proposed adapter

`NASArtifactStore` should implement `ArtifactStore` and wrap a mounted volume root:

- Root path validation at construction.
- Key validation through existing `safe_key`.
- Resolved path containment check.
- Atomic write via temp file + rename.
- Optional checksum computation (SHA-256) and verification on read.
- Retry classification for `OSError`, `TimeoutError`, and permission errors.
- Optional fallback to local store or explicit failure, depending on policy.

### 4.2 Path safety

- Reject absolute keys, `..`, backslashes, empty segments, and overlong names.
- Resolve root and target paths and verify containment.
- Handle Windows and POSIX path semantics.
- Prevent symlink escape if required by policy.

### 4.3 Atomic writes and integrity

- Current `LocalArtifactStore.put` writes `.part` and replaces. This is good for local filesystems but may not be atomic on all NAS clients.
- NAS adapter should document `fsync` limitations.
- Checksums should be stored alongside data or in metadata.
- `get` should optionally verify checksum and fail closed on mismatch.

### 4.4 Retry and network failure handling

- Bounded retries with exponential backoff.
- Distinguish transient errors (timeout, stale handle, temporary I/O) from permanent errors (permission denied, invalid path).
- No infinite retry.
- Respect emergency stop and cancellation where applicable.

### 4.5 Tenant namespace isolation

- Tenant ID must be part of the storage path or key prefix.
- No cross-tenant listing or access.
- F7 dependency for authenticated tenant context.
- Self-hosted single-tenant mode may use a default tenant.

## 5. Database and migration requirements

- No new database tables required for basic NAS adapter.
- If checksums or metadata are persisted, use PostgreSQL only.
- Artifact metadata should follow existing artifact endpoints.
- Tenant scoping requires F7 tenant columns/metadata.

## 6. Security considerations

- Mounted volumes may contain sensitive data; root path must be validated.
- No secrets in logs.
- Tenant path traversal prevention.
- Checksum verification to detect corruption.
- Permission and ACL considerations are operator-managed.
- Avoid automatic mounting or privilege escalation.
- Audit logging for artifact operations when F7 is available.

## 7. Test strategy

- Unit tests with temporary directories simulating NAS.
- Path traversal and invalid key tests.
- Atomic write and partial failure tests.
- Checksum mismatch tests.
- Retry classification tests with fake filesystem errors.
- Tenant isolation tests after F7.
- Optional real-mount integration tests gated by environment variables.
- Full quality gates after implementation.

## 8. Acceptance criteria

- `NASArtifactStore` implements `ArtifactStore`.
- Safe path handling equivalent to or stronger than `LocalArtifactStore`.
- Atomic write behavior documented and tested.
- Checksums implemented if approved.
- Retry policy bounded and tested.
- Tenant isolation verified when F7 is available.
- No regression in existing storage tests.
- No new mandatory dependency unless approved.

## 9. Risks and blockers

- NFS/SMB semantics vary by client and server.
- Atomic rename and `fsync` may not guarantee durability on all mounts.
- Real NAS integration tests require environment access.
- Tenant scoping depends on F7.
- A dedicated adapter may add complexity without benefit if operator-managed mounts suffice.
- Permission and locking behavior may differ across platforms.

## 10. Dependencies

- Existing `ArtifactStore` contract.
- F7 tenant context for tenant-bound deployments.
- Configuration and control API.
- Optional test mount environment.

## 11. Estimated complexity

- Medium (M): interface and retry logic are moderate; real-mount validation and tenant scoping add scope.
- Can be deferred if operator-managed `LocalArtifactStore` meets requirements.
- Should not start before F7 if tenant isolation is required.
