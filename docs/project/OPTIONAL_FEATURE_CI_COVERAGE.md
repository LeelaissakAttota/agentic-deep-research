# Optional Feature CI Coverage (A-07)

## Feature-to-dependency inventory

| Feature | Extra | Key packages | Test modules | External services | CI job |
|---|---|---|---|---|---|
| Dashboard | `dashboard` | streamlit, altair, pandas | `test_dashboard*.py` | none | validate + optional-features |
| Export | `export` | fpdf2, python-docx, python-pptx | `test_export.py` | none | optional-features |
| OCR | `ocr` | rapidocr-onnxruntime, pytesseract | `test_ocr.py` | OCR engine (env-gated) | optional-features |
| Memory | `memory` | chromadb, sentence-transformers | `test_memory_*.py` | none (embedded) | optional-features |
| Queue | `queue` | rq, redis | `test_scale_queue.py`, `test_scale_multiworker.py` | Redis (mocked via fakeredis if available) | optional-features |
| PostgreSQL | core | sqlalchemy, psycopg | `test_postgres_persistence.py` | PostgreSQL + pgvector | validate + optional-features |
| S3 | `s3` | boto3 | `test_scale_storage.py`, S3 tests | S3/MinIO (mocked) | optional-features |
| Tracing | `tracing` | opentelemetry-sdk, exporter | `test_observability_metrics.py`, `test_scale_tracing.py` | none (in-memory) | optional-features |
| RAG | `rag` | sentence-transformers, faiss-cpu, numpy | `test_rag*.py`, `test_evidence_coverage.py` | PostgreSQL + pgvector | optional-features |
| Media | `media` | faster-whisper, yt-dlp, av | `test_media*.py`, `test_multimodal_tools.py`, `test_youtube_tool.py`, `test_audio_transcription_tool.py` | network (mocked) | optional-features |
| Graph | `graph` | networkx, neo4j | `test_graphrag*.py`, `test_scale_graph.py` | Neo4j (env-gated) | optional-features |
| Test | `test` | pytest, ruff, mypy, httpx, fakeredis | all | none | all jobs |

## Installation

`optional-features` installs: `--extra test --extra dashboard --extra export --extra rag --extra media --extra ocr --extra s3 --extra memory --extra queue --extra tracing --extra graph`.

## Enforcement

- `tests/unit/test_optional_features.py` asserts each required package is importable; a missing package fails (no `importorskip`).
- External-service-dependent tests may skip only when the service is unavailable (`ADR_TEST_*` unset), and those skips are reported explicitly.
- `ADR_REQUIRE_PG=1` is set in both `validate` and `optional-features`; mandatory PostgreSQL tests cannot silently skip.
- Python matrix: `validate` runs 3.11/3.12/3.13; `optional-features` runs 3.12 and 3.13 where supported extras are available.

## Known limitations

- Real OCR engines, ffmpeg/PyAV, Whisper, Neo4j, Redis and S3/MinIO live services are not available in CI; engine/service-dependent tests are skipped with explicit reasons.
- Live provider API tests remain opt-in (require credentials).
