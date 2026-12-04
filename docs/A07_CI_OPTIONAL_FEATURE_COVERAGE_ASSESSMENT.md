# A-07 — CI Optional-Feature Coverage Assessment

Status: investigation only. No workflow or test changes were made.

## Scope
Assess whether optional dependencies and optional functionality are adequately exercised in CI, identify false positives and missing environments, and propose a prioritized remediation plan for owner approval.

## Evidence examined
- `.github/workflows/quality.yml` (integration branch, jobs `validate`, `dependency-audit`, `optional-features`).
- `pyproject.toml` `[project.optional-dependencies]` and `[tool.pytest.ini_options]`.
- `tests/conftest.py`, `tests/pg_gate.py`, `docs/KNOWN_LIMITATIONS.md`, `docs/FINAL_VALIDATION_REPORT.md`.
- Test sources using `pytest.importorskip`, `@pytest.mark.skipif`, and `ADR_TEST_*` gates.
- Existing execution evidence: full suite 2075 passed / 9 skipped (2026-12-01 Phase 4 report); A-01…A-06 full suite 2072 passed / 9 skipped; focused DB-blocked rerun 8 passed.

## Exact findings — coverage matrix

| Optional feature | Dependency / extra | CI job | Test coverage | Gap |
|---|---|---|---|---|
| PostgreSQL + pgvector | core (`sqlalchemy`, `psycopg`, pinned pgvector image) | `validate`, `optional-features` | Full suite; extension probe; `alembic upgrade head`; `ADR_REQUIRE_PG=1` converts skips to failures | No material gap; strongest gate in CI |
| Dashboard | `dashboard` (streamlit) | `validate`, `optional-features` | `tests/unit/test_dashboard*.py` in full suite | Browser/UI execution unverified (documented limitation) |
| RAG | `rag` (sentence-transformers, faiss-cpu, numpy) | `optional-features` (installs extra, runs 5 RAG unit files) | Integration migration test also runs in `validate` with hashing embedder | `optional-features` list omits `tests/integration/test_rag_grounding_migration.py`; only Python 3.12 |
| Media | `media` (faster-whisper, yt-dlp, `av>=12.0,<16`) | `optional-features` | `test_media.py`, `test_media_fixes.py`, `test_media_edge_cases.py`, `test_youtube_tool.py`, `test_audio_transcription_tool.py` | ffmpeg/ffprobe-dependent and real provider/network paths still skip; only Python 3.12 |
| OCR | `ocr` (rapidocr-onnxruntime, pytesseract) | `optional-features` | `test_ocr.py` (3 tests gated on `HAVE_OCR`) | `KNOWN_LIMITATIONS.md` still says OCR unverified; CI does not record whether `HAVE_OCR` was true |
| S3 storage | `s3` (boto3) | extra installed in `optional-features`, but no S3 test step | `test_scale_storage.py` uses `pytest.importorskip("boto3")` in `validate` (extra absent) | **False positive:** CI can pass without exercising the S3 adapter; live MinIO tests need `ADR_TEST_S3_*` |
| Memory backends | `memory` (chromadb, sentence-transformers) | extra installed in `optional-features`, no memory test step | `tests/unit/test_memory*.py` in `validate` without extra | **Gap:** optional backend imports may skip silently; no evidence record |
| Queue | `queue` (rq, redis) | **not installed in any job** | `test_scale_queue.py` calls `pytest.importorskip("rq")` | **Gap:** queue adapter tests skip in CI; real Redis gated by `ADR_TEST_REDIS_URL` |
| Tracing | `tracing` (opentelemetry) | **not installed in any job** | `test_scale_tracing.py` calls `pytest.importorskip("opentelemetry.sdk")` at module level | **Gap:** whole module can be skipped; CI still green |
| GraphRAG | `graph` (networkx, neo4j) | **not installed in any job** | `test_graphrag.py` calls `pytest.importorskip("neo4j")` for live paths | **Gap:** no CI coverage of real Neo4j paths; live tests need `ADR_TEST_NEO4J_URI` |
| Export | `export` (fpdf2, python-docx, python-pptx) | **not installed in any job** | `test_ocr.py` and export tests use `importorskip("fpdf")` etc. | **Gap:** export adapters unverified in CI |
| Native/local providers | no extra (new Phase 4 code) | `validate` full suite | `test_local_provider.py`, `test_native_providers.py` | Adequate at unit level; live provider calls intentionally out of scope |
| Python matrix | — | `validate`: 3.11 / 3.12 / 3.13; `optional-features`: **3.12 only** | Core paths on all supported versions | **Gap:** optional extras validated only on 3.12 |

## Risk assessment
- **Confirmed gaps:** queue, tracing, graph and export extras are never installed in CI; their tests can skip silently. S3/memory extras are installed but their tests are not run in that job. Optional features are tested on one Python version only.
- **False positives:** `ADR_REQUIRE_PG=1` correctly prevents silent PostgreSQL skips, but no equivalent gate exists for `pytest.importorskip` of optional extras. A green `validate` job therefore does not prove those adapters work.
- **Adequate coverage:** PostgreSQL/pgvector path (pinned image, extension check, migrations, mandatory-PG gate), RAG/media unit paths on 3.12, dashboard unit tests, A-01…A-06 regressions.
- **Environment-only skips** (real Redis/S3/Neo4j, live media/network, ffmpeg binary, browser) are legitimate limitations but must be reported separately from dependency skips.

## Recommended actions (prioritized, NOT implemented)
1. **P1** — Add an explicit "required optional feature" gate so import-based skips for features CI claims to cover become failures (analogous to `ADR_REQUIRE_PG=1`).
2. **P2** — Install `queue`, `tracing`, `graph`, `export` extras in `optional-features` and run `test_scale_queue.py`, `test_scale_tracing.py`, `test_graphrag.py`, and export/OCR tests; add S3 and memory test steps using the already-installed extras.
3. **P3** — Run at least RAG/media optional tests on Python 3.11 and 3.13, or document explicitly that optional extras are certified on 3.12 only.
4. **P4** — Emit `pytest -rs` skip reasons as job evidence and assert that no "required feature" test skipped.
5. **P5** — Reconcile `KNOWN_LIMITATIONS.md` with actual CI (OCR/media statements) after P1–P3.

## Implementation dependencies
- Requires workflow and possibly test-marker changes (explicitly out of scope here).
- Optional services (Redis/MinIO/Neo4j) can stay opt-in; only import-level coverage should become mandatory.
- Must preserve mandatory `validate` job's offline, $0, PostgreSQL-only baseline.

## Open questions
- Which optional features are release-critical: queue, tracing, graph and export, or only RAG/media/dashboard?
- Should real-service tests remain permanently opt-in, or gain dedicated service containers?
- Is 3.12-only optional coverage acceptable for the stated Python 3.11–3.13 support?

## Owner decisions required
- Approve the P1–P5 implementation scope and the set of "required" optional features.
- Approve any matrix expansion (CI cost) and any new service containers.

**Verdict: READY FOR APPROVAL** (assessment complete; implementation explicitly not authorized).
