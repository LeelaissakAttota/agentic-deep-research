# Supported media formats (FV-09)

FV-09 adds additive, self-hosted audio/video ingestion to the unified research
timeline. It uses local `ffprobe`/`ffmpeg` (or PyAV as a fallback for frame
reading) and never downloads model weights or calls a remote service.

## Required audio formats

| Extension | Probe | Audio extraction | Notes |
|---|---|---|---|
| `.wav` | ✅ | ✅ | PCM; primary test fixture format |
| `.mp3` | ✅ | ✅ | local ffmpeg decode |
| `.m4a` | ✅ | ✅ | AAC-in-MP4; some `.m4a` may carry a video stream |

## Video formats

`.mp4`, `.m4v`, `.mov`, `.mkv`, `.webm`, `.avi`, `.mpg`, `.mpeg`, `.ogv`, `.ts`.

Video frames are sampled on a **configurable policy** (`FrameSamplingPolicy`),
never every frame by default. Each sampled frame carries an exact timestamp.
Slide text uses the FV-08 OCR adapter; visual description uses the FV-08 Null
image-understanding adapter unless a local adapter is injected.

## Additional audio conveniences

`.wave`, `.aac`, `.flac`, `.ogg`, `.oga`, `.opus`, `.weba`. Extension support is
conservative and does not guarantee that every codec inside a container decodes;
`ffprobe` is the source of truth for stream presence and duration.

## Honest degradation

| Condition | Result |
|---|---|
| No speech engine installed | `asr_unavailable`, empty segments — never fake text |
| No diarization engine | `diarization_unavailable` / `not_requested` — no invented speakers |
| Video with no audio stream | `missing_audio_track`; audio extraction fails closed |
| Unsupported extension | `unsupported_media` |
| Corrupt/unreadable file | `corrupt_media` |
| File above `max_bytes` | `media_too_large` |
| ffmpeg/ffprobe absent | frame extraction skipped with `frames_unavailable`; audio extraction raises `MediaUnavailable` |

## Timeline and retrieval

Every timeline entry and retrieval chunk carries `recording_id`, `segment`,
`start`/`end` (exact to the millisecond in citations), optional `speaker`,
`frame_ts`, `visual_description`, `source_file`, `engine` and `engine_version`.
Timestamps survive the conversion to FV-08 `Block` objects for retrieval.

## Evaluation

See [`docs/benchmarks/AUDIO_VIDEO_EVALUATION.md`](benchmarks/AUDIO_VIDEO_EVALUATION.md)
and the machine-readable results in
[`docs/benchmarks/results/audio_video.json`](benchmarks/results/audio_video.json).
All fixtures are synthetic and labelled as such; real speech/vision accuracy is
not claimed. No new dependencies are required — the optional `media` extra remains optional.
