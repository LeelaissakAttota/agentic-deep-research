# Multimodal Architecture (F8)

## 1. Existing pipeline (partial)

- Image ingestion + understanding: `tools/image_tool.py` (base64 data-URL, 10 MiB cap, PIL validation, decompression-bomb/pixel caps, MIME mismatch check, optional free vision model, OCR merge, metadata-only fallback).
- OCR: `tools/ocr.py` (rapidocr → pytesseract probe, off switch, 25 MP cap, reading-order grouping).
- Video frames: `media/frames.py` (ffmpeg/PyAV backends, bounded even-spaced timestamps, JPEG 640px, audio extraction).
- Transcripts: `media/remote.py` (caption-first json3/VTT parsing + dedupe), `media/transcribe.py` (faster-whisper optional, free/local API STT), `tools/youtube_tool.py` (transcript-api + timedtext fallback).
- Audio transcription tool: `tools/audio_transcription_tool.py` (strict data-URL/MIME/size, no fabricated provenance).
- Bounded downloads + SSRF: `media/remote.py:33-217`, `tools/web_tools.py:158-223`, `tools/media_tool.py`.
- Pipeline: `media/pipeline.py` (caption frames via vision, keyframes 0–60, youtube_frames opt-in, timeout/cancel, bounded 2-thread pool).

## 2. Required additions (F8)

- PDF page OCR integration (already partial via `pdf_tool.py:298-303`).
- Video/audio summaries; vision understanding via compatible models.
- Timestamped transcript segments; page/frame/time-based evidence references.
- Async processing jobs with retry, cancellation, failure states.
- File-size, duration, memory, CPU, processing-time limits (partially present).
- Privacy: never send private media to external providers without explicit config + authorization.

## 3. Evidence traceability

Evidence objects must carry source_url, page/frame/timecode, kind, and (for RAG) session/run ids. Reports must reference these. Advisory only — never rewrites evidence.

## 4. Resource limits

Bounded downloads (max_download_mb), frame caps, pixel caps, timeouts, thread pool caps, emergency stop. Extend to async job queue with cancellation.

## 5. Status

IMPLEMENTED BUT NEEDS VALIDATION (real engines/backends skipped in CI). Async job orchestration and richer timestamp evidence are partial.

## 6. Multimodal async job contract (F8)

### 6.1 Lifecycle states

QUEUED → ACCEPTED → RUNNING → (RETRY_WAIT → RUNNING) → SUCCEEDED | FAILED | CANCELLED | EXPIRED

Terminal states: SUCCEEDED, FAILED, CANCELLED, EXPIRED. No transitions out of terminal states.

### 6.2 Job contract

Fields: `job_id` (UUID), `tenant_id`/`owner_id` (nullable until F7), `operation` (ocr/video/stt/vision/summary), `input_artifact_refs`, `provider`/`model` selection, `status`, `progress` (0–100), `result_artifact_refs`, `error_class` + `error_message` (sanitized), `created_at`, `started_at`, `updated_at`, `completed_at`, `correlation_id`, `audit_id`.

### 6.3 Execution architecture

- Queue abstraction over PostgreSQL (no mandatory Redis; if Redis is introduced, document justification and alternatives).
- PostgreSQL is the only supported database; job rows persisted in PG.
- Worker responsibilities: dequeue, establish trusted tenant context, execute within resource limits, persist progress/results, handle retry/cancel.
- Retry policy: exponential backoff, `max_attempts` (configurable), timeouts per operation.
- Idempotency: idempotency key on job creation; duplicate delivery returns existing job.
- Crash recovery: jobs stuck in RUNNING beyond timeout are requeued (at-most-once result commit via status guard).
- Dead-letter: jobs exceeding max attempts move to FAILED with error class; no silent drop.
- Resource limits: file size, duration, memory, CPU, processing time; enforced before and during processing.
- Concurrency controls: per-worker and per-tenant caps.

### 6.4 Tenant isolation (pre-F7 safe)

- Job contract includes tenant/owner fields from the start.
- No cross-tenant job lookup or cancellation.
- Workers establish trusted tenant context (never from untrusted headers).
- Artifact references validated against tenant ownership; no bypass via artifact refs.
- Authorization checks on status/result retrieval.

### 6.5 Observability and privacy

- Structured job logs (no secrets/private content).
- Metrics: queue depth, processing time, success/failure rates, retry counts.
- Tracing: correlation IDs propagated.
- Retention policies for jobs/artifacts.
- External provider consent required before sending private media.
- Failure reporting sanitizes secrets and private content.

### 6.6 Testing requirements

- Unit: state transitions, retry, idempotency, cancellation, timeout, duplicate delivery, resource limits.
- PostgreSQL integration: persistence, crash recovery, tenant isolation, artifact access control.
- Environment-dependent: real OCR/video/STT/vision engines (engine-gated).
