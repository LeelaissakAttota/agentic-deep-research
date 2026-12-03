# Phase 4 — F8 Implementation Specification: Multimodal Completion

**Status:** Preparation only. No implementation authorized or performed.  
**Branch snapshot:** `adr-completion-integration` at `e6d78cc` (2026-12-01).  
**Primary dependencies:** F1–F3 provider gateway, F6 storage, F7 tenant isolation, async job contract.  
**Readiness conclusion:** PASS WITH LIMITATIONS.

## 1. Objective

Complete live video, OCR, and STT support with production-grade validation, async job orchestration, resource limits, timestamped evidence, and tenant-aware artifact permissions. This document does not implement those capabilities.

## 2. Current capability assessment

### 2.1 Implemented or partially implemented

| Capability | File(s) | Status | Evidence |
|---|---|---|---|
| OCR | `src/deep_research/tools/ocr.py` | Implemented but optional | RapidOCR then Tesseract probe; returns `None` when unavailable; reading-order grouping; 25 MP cap. |
| Image tool | `src/deep_research/tools/image_tool.py` | Implemented | PIL validation, optional vision gateway, OCR merge, metadata fallback. |
| PDF OCR | `src/deep_research/tools/pdf_tool.py` | Partial | OCR/vision integration referenced; needs validation. |
| Video frame extraction | `src/deep_research/media/frames.py` | Implemented but optional | ffmpeg/PyAV backends, bounded timestamps, JPEG output, audio extraction. |
| Remote media | `src/deep_research/media/remote.py` | Implemented but optional | yt-dlp captions, SSRF checks, redirect validation. |
| Transcription | `src/deep_research/media/transcribe.py` | Implemented but optional | faster-whisper local, free/local API STT, timeout/cancel handling. |
| Media pipeline | `src/deep_research/media/pipeline.py` | Implemented but optional | Caption-first, keyframes, timeout, bounded 2-thread pool. |
| Media tool | `src/deep_research/tools/media_tool.py` | Implemented but optional | Returns timestamped pages and evidence objects. |
| Audio transcription tool | `src/deep_research/tools/audio_transcription_tool.py` | Implemented but optional | Strict validation, free STT gateway, provenance. |
| Vision gateway | `src/deep_research/core/provider_wiring.py`, `models/free_stt_router.py` | Partial | Free-only guard; provider wiring. |
| Job queue | `src/deep_research/scale/jobs.py`, `queue.py`, `worker.py` | Implemented (research jobs) | RQ or in-process; PostgreSQL-backed sessions; no multimodal-specific job contract. |
| Async job contract | `docs/architecture/MULTIMODAL_ARCHITECTURE.md` | Documented | Lifecycle, fields, execution, tenant isolation, observability. |

### 2.2 What is missing

- OCR engines are not installed in CI; tests skip.
- ffmpeg/PyAV and Whisper are not installed in CI; tests skip or are environment-gated.
- Vision provider keys are absent in CI.
- No dedicated multimodal async job persistence table or state machine.
- No per-tenant job ownership or authorization.
- No retry/dead-letter handling specific to multimodal jobs.
- No resource accounting for CPU/memory/duration in jobs.
- No page/frame/time citation validation in integration tests.
- No real sample I/O tests in mandatory CI.
- No tenant-aware artifact permissions for media artifacts.

## 3. Recommended implementation order

1. Validate existing OCR/video/STT code with optional dependencies in a separate environment.
2. Implement multimodal async job persistence and state machine using PostgreSQL.
3. Add tenant context to jobs and artifacts (F7 dependency).
4. Add retry, cancellation, timeout, and dead-letter handling.
5. Add resource limits and enforcement.
6. Add timestamp/page/frame citation validation.
7. Add integration tests with real or mocked engines.
8. Wire to F6 storage for artifact persistence.

## 4. Technical architecture

### 4.1 Existing pipeline

- OCR: `rapidocr_onnxruntime` then `pytesseract`.
- Video frames: ffmpeg or PyAV.
- Transcripts: captions first, then faster-whisper or free/local API.
- Vision: free vision model via guarded gateway.
- Evidence: timestamped pages and source/evidence objects.

### 4.2 Async job contract

From `docs/architecture/MULTIMODAL_ARCHITECTURE.md`:

Lifecycle:
`QUEUED -> ACCEPTED -> RUNNING -> (RETRY_WAIT -> RUNNING) -> SUCCEEDED | FAILED | CANCELLED | EXPIRED`

Terminal states are final.

Job fields:
- `job_id` (UUID)
- `tenant_id` / `owner_id` (nullable until F7)
- `operation`
- `input_artifact_refs`
- `provider` / `model`
- `status`
- `progress` (0–100)
- `result_artifact_refs`
- `error_class` + sanitized `error_message`
- timestamps
- `correlation_id`
- `audit_id`

### 4.3 Execution architecture

- PostgreSQL is the only database.
- Queue abstraction may use PostgreSQL; Redis remains optional and must be justified.
- Worker establishes trusted tenant context.
- Retry with exponential backoff and `max_attempts`.
- Idempotency key on job creation.
- Crash recovery for stale RUNNING jobs.
- Dead-letter to FAILED after max attempts.
- Resource limits enforced before and during processing.
- Per-worker and per-tenant concurrency caps.

### 4.4 Citation traceability

- Evidence objects must carry source URL, page/frame/timecode, kind, and session/run IDs.
- Reports must reference these citations.
- RAG should index timestamped media chunks.
- Advisory only; never rewrites evidence.

## 5. Database and migration requirements

- PostgreSQL only.
- Add multimodal job table(s) in a forward-only migration after F7 tenant migration.
- Job rows must include tenant/owner fields.
- Artifact references must be validated against tenant ownership.
- No SQLite or in-memory job persistence.

## 6. Security considerations

- No cross-tenant job lookup or cancellation.
- Trusted tenant context only; never from untrusted headers.
- Artifact references validated against ownership.
- External provider consent before sending private media.
- No secrets or private content in logs.
- Redaction of sensitive data in job errors and traces.

## 7. Test strategy

- Unit tests for state transitions, retry, idempotency, cancellation, timeout, duplicate delivery, and resource limits.
- PostgreSQL integration tests for persistence, crash recovery, tenant isolation, and artifact access control.
- Environment-gated tests for real OCR/video/STT/vision engines.
- Citation validation tests.
- Full quality gates after implementation.

## 8. Acceptance criteria

- OCR, video frame extraction, and STT are validated in an environment with optional dependencies.
- Async job contract implemented and persisted in PostgreSQL.
- Retry, cancellation, timeout, and dead-letter behavior tested.
- Resource limits enforced.
- Page/frame/time citations validated.
- Tenant-aware artifact permissions verified when F7 is available.
- No new mandatory dependency unless approved.
- No regression in existing media tests.

## 9. Risks and blockers

- Optional engines/backends are absent in CI.
- Real media tests depend on environment and may be flaky.
- Vision providers require keys and consent.
- Async job persistence adds migration and recovery complexity.
- Tenant isolation depends on F7.
- Resource limits may be difficult to enforce reliably across platforms.
- Large media files and long durations can exhaust worker resources.

## 10. Dependencies

- F1–F3 provider gateway for vision.
- F6 storage for media artifacts.
- F7 tenant isolation.
- Existing media pipeline and OCR.
- PostgreSQL and async job contract.

## 11. Estimated complexity

- Large (L): combines engine validation, job persistence, retry/recovery, resource limits, citation validation, and tenant integration.
- Should be sequenced after F7 and after F6 storage decisions.
- Can validate existing partial implementation earlier without changing defaults.
