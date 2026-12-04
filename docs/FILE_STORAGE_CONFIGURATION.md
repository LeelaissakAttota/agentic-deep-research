# File and Object Storage Configuration

ADR stores authoritative research state in PostgreSQL. Artifacts (exports, attachments, media) use an `ArtifactStore` abstraction.

## 1. Storage backends

### Local filesystem (default)
- `LocalArtifactStore` (`scale/storage.py:41-84`).
- Artifacts written under a local directory; can target a mounted external drive or NAS path (operator-managed mount).
- No extra dependency.

### S3-compatible object storage
- `S3ArtifactStore` (`scale/storage.py:86-179`) via boto3 (`s3` extra).
- Supports Amazon S3 and MinIO (set `ADR_S3_ENDPOINT`).
- Selection: set `ADR_S3_BUCKET`; `build_artifact_store` switches to S3 when boto3 is installed.

## 2. Configuration variables

- `ADR_S3_BUCKET` — bucket name (enables S3 backend).
- `ADR_S3_ENDPOINT` — endpoint URL (MinIO or other S3-compatible).
- `ADR_S3_REGION` — region.
- `ADR_S3_ACCESS_KEY` / `ADR_S3_SECRET_KEY` — credentials (via `ScaleSettings.secret()`).
- `ADR_S3_PREFIX` — key prefix.

## 3. Selection logic

`build_artifact_store(scale)` (`scale/storage.py:181-188`):
- If `ADR_S3_BUCKET` is set and boto3 is installed → S3 backend.
- Otherwise → local filesystem.
- If bucket is set but boto3 is missing → warning + local fallback (reported, not silent).

## 4. Not implemented

- Dedicated NAS adapter (use a mounted local path).
- Dedicated external-drive management (operator-managed mount).
- Multi-backend replication.

## 5. Security

- Keys are resolved via `ScaleSettings.secret()` (never logged).
- Object keys are sanitized (`safe_key`).
- No raw credentials in artifact metadata.
