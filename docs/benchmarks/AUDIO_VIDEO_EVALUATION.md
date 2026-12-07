# FV-09 — Audio/video understanding evaluation

**Status:** Executed offline on synthetic fixtures. All numbers below are
**measured** from [`results/audio_video.json`](results/audio_video.json), not
estimates. Real-world speech/vision accuracy is **not** claimed; human-authored
transcripts and annotated video are pending owner data.

## 1. Method

* **Harness:** `scripts/bench_av.py` (offline, deterministic, no network,
  no installs, no paid/live calls, no model-weight downloads).
* **Fixtures:** synthetic WAV generated in-process by `wave` + `struct`
  (`seed = 11`); MP3/M4A/MP4 generated with a local `ffmpeg` binary. Each fixture
  is under 1 MB, total under 5 MB, regenerable via `uv run python scripts/bench_av.py`.
  The manifest `tests/fixtures/av_ingest/ground_truth.json` labels every fixture
  `synthetic: true`.
* **Ingestion:** the FV-09 modules in `deep_research.audio_video_ingest` additively,
  reusing FV-08 OCR/image adapters and the FV-08 `Block` model without editing
  `document_ingest/**` or `verification/**`.
* **Environment:** Windows-11 (`10.0.26300`), Python 3.12.10, ffmpeg available.
* **Run command:** `uv run python scripts/bench_av.py`
* **Reproduce without regenerating:** `uv run python scripts/bench_av.py --no-generate`
* **Test suite:** `tests/unit/test_fv09_audio_video.py` (48 tests).

### Metric definitions

| Metric | Definition |
|---|---|
| `duration_abs_error_seconds` | `abs(ffprobe duration - expected)` for each synthetic fixture. |
| `suffix_classification` | 1.0 if the file extension maps to audio/video, else 0.0. |
| `status_correct` | 1.0 if `probe_media` returns the expected corrupt/unsupported status. |
| `missing_audio_track_detected` | 1.0 if a video with no audio stream raises `missing_audio_track` and surfaces the warning. |
| `asr_status_honest` / `unavailable_never_fakes_text` | 1.0 if no engine means `asr_unavailable`, empty segments and no chunks. |
| `speaker_turns_applied` | 1.0 if a scripted diarization adapter's speakers reach the timeline. |
| `sampled_count` / `not_every_frame` | number of sampled frames and whether it is capped below source-frame count. |
| `coverage` | fraction of recording duration spanned by sampled frames (not semantic accuracy). |
| `chunk_traceability` | fraction of chunks carrying `recording_id`, exact timestamps, `source_file`, engine and citation. |
| `exact_timestamps_kept` | 1.0 if every chunk has `end >= start`, exact provenance and a citation. |
| `wer` | word error rate, only emitted when a reference transcript exists. |

## 2. Results

**35 measured, 8 skipped.** Every measured structural metric returned `1.0`
(or, for error metrics, `0.0`); the two non-trivial measured values are
`frame coverage = 0.8733` and `synthetic WER = 0.3333`.

| Capability | Measured | Detail |
|---|---:|---|
| probe (duration) | 10 | absolute error 0.0 s for WAV/MP3/M4A/MP4, short and long |
| formats | 11 | suffix classification 1.0 for every supported fixture |
| probe (status) | 3 | corrupt WAV/MP4 and unsupported extension classified correctly |
| audio | 2 | `missing_audio_track` detected; `asr_unavailable` honest |
| ASR | 1 | unavailable adapter never fakes text |
| diarization | 1 | scripted speakers reach the timeline |
| frames | 3 | 8 samples (capped), not-every-frame 1.0, coverage 0.8733 |
| timeline | 2 | chunk traceability 1.0, exact timestamps kept 1.0 |
| WER | 1 | synthetic reference check 0.3333 |

Skipped entries (value `null`, reason recorded in the JSON):

| Metric | Reason |
|---|---|
| `wer` (no reference) | no human reference transcript; synthetic fixture is not real speech |
| `asr.language_id` | no speech engine installed; no language can be identified |
| `diarization.installed_engine_accuracy` | no diarization engine installed; scripted adapter only proves wiring |
| `frames.alignment_error_seconds` | no human-annotated frame timestamps |
| `visual.description_accuracy` | `NullImageUnderstandingAdapter` by default; no semantic claim |
| `human.real_speech_wer` | pending owner-provided human transcripts; synthetic fixtures are not real speech |
| `human.visual_description_accuracy` | pending owner-provided annotated video and a visual adapter |

## 3. Honest interpretation (EVIDENCE vs ASSUMPTION)

* **EVIDENCE:** on these synthetic fixtures the pipeline probes metadata/duration
  correctly, fails closed on corrupt and audio-less media, never invents transcript
  text or speakers without an engine, keeps exact timestamps through the unified
  timeline and retrieval chunks, and samples a bounded number of frames.
* **CAVEAT:** the "speech" fixtures are synthetic tones, not human speech. No
  speech, diarization or visual engine is installed. The scripted adapters prove
  wiring only; they are not accuracy measurements. The measured WER of 0.3333 is
  against a *synthetic* reference and must not be quoted as recognition quality.
* **ASSUMPTION untested:** real ASR quality (faster-whisper, if installed locally),
  real diarization, and real slide OCR / visual description are not measured.
* **PENDING:** owner-provided human transcripts and annotated video, plus local
  optional engines, would be needed for real accuracy numbers. No dependency was
  added and no model weights were downloaded.

## 4. Coverage vs the requested fixture matrix

| Requested fixture | Present | Notes |
|---|---|---|
| silent video | ✅ `silent_video.mp4` | no audio stream; fail-closed extraction |
| audio-only | ✅ `speech.wav` / `speech.mp3` / `speech.m4a` | metadata + duration |
| speech | ✅ `speech.wav` | synthetic tone; scripted transcript only |
| multi-speaker | ✅ `multi_speaker.wav` | scripted diarization turns |
| noise | ✅ `noise.wav` | deterministic pseudo-noise |
| unsupported language | ✅ test | honest `unsupported_language` status path |
| corrupt media | ✅ `corrupt.wav` / `corrupt.mp4` | `corrupt_media` status |
| short + long | ✅ `short.wav` / `long.wav` | 0.8 s and 24 s |
| missing audio track | ✅ `missing_audio_track.mp4` | `missing_audio_track` warning |
| large file | ✅ test | `max_bytes` guard ⇒ `media_too_large` |
| no-ffmpeg | ✅ tests | skip-gated + monkeypatched fail-closed checks |

## 5. No dependency change

This feature is additive and optional: no new required dependency, no `uv.lock`
change, no migration/DDL, no PostgreSQL schema change. The optional `media`
extra (`faster-whisper`, `av`) remains optional and is never downloaded by the
feature itself.
