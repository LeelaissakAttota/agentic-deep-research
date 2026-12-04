# Stage 0 — Dependency Audit (Workstream D)

**Scope label:** all findings are **[box copy, not laptop]**. READ-ONLY. Nothing was installed, uninstalled, upgraded, downgraded or locked. No `uv sync`, `pip`, or `pip-audit` was run. The extract has no `.venv`, so **"installed version" = locked version in `uv.lock`**. The installed versions on the laptop are NOT VERIFIED.
**Date:** 2026-12-04 (IST)

## 1. Executive summary
- Manifests: `pyproject.toml` has 14 core deps, 11 extras (`dashboard, export, ocr, memory, queue, postgres(empty alias), s3, tracing, rag, media, graph`) plus a `test` extra, and build requires `setuptools>=61`, `wheel`. There are **no requirements*.txt files** and no `[dependency-groups]`. `uv.lock` (lock v1, rev 3) is **identical** in main and the integration worktree. The wt `pyproject.toml` differs only in MyPy overrides (adds `altair`, `pandas`).
- `uv.lock` pins **183 packages** (186 package-version entries; `networkx`, `numpy` and `scipy` have 2 versions each by Python marker): **39 direct, 144 transitive**. Reachability: 35 in the core closure, 12 reachable only from `test`, 136 reachable only from optional extras.
- **Vulnerabilities (OSV.dev batch query of all 186 pinned package-versions, 2026-12-04):** exactly **one** package has advisories: **`chromadb 1.5.9`**, with 4 unique CVEs (2 CRITICAL, 2 HIGH) and **no fixed version published**. All other 185 entries: no OSV advisory.
- **Owner constraint conflict:** Leela's rule "**no chromadb**" is violated by `pyproject.toml:60` (`memory = ["chromadb>=0.5", …]`), the lock, and code (`memory/vector_store.py:125`). A recent local `data/vector_store/chroma.sqlite3` (mtime 2026-12-02 18:14) shows it was used on the laptop.
- Classification of the 39 direct packages (primary class): **REQUIRED 19** (14 core + 5 test/CI tools) plus 2 build-system tools; **OPTIONAL 20**; **UNUSED — CANDIDATE 0**. Secondary labels: **VULNERABLE 1** (chromadb), **POTENTIALLY REMOVABLE 1** (chromadb), **OUTDATED 17** (minor/patch behind PyPI latest; `av` is intentionally capped `<16`), **NEEDS FURTHER INVESTIGATION 2** (`rapidocr-onnxruntime` maintenance; `youtube-transcript-api` core-vs-optional placement).
- `av>=12.0,<16` is preserved (`pyproject.toml:84`; locked 15.1.0). Do **not** upgrade it to the latest 19.0.2.

## 2. Methodology
1. Parsed `pyproject.toml` and `uv.lock` with Python `tomllib` and computed direct vs transitive dependencies and the reachability per group (core / each extra / test), including dependency extras such as `psycopg[binary]`.
2. Usage evidence for every direct package: static `import`/`from` in `src/`, `tests/`, `scripts/`, `alembic/`; dynamic `importlib.util.find_spec(...)`, `import_module`, `pytest.importorskip(...)`; `pytest_plugins`; console-script entry points (`pyproject.toml:99-106`); the Dockerfile (`uv sync --frozen --no-dev --no-editable`, core only); CI (`quality.yml`: `--extra test --extra dashboard`; wt adds an all-extras job at `:206`). **No package was called unused on a text search alone.** Indirect use was checked too, e.g. `psycopg` is loaded by SQLAlchemy through the `postgresql+psycopg://` URL (`sqlalchemy_repository.py:41-61`).
3. Vulnerabilities: OSV.dev `/v1/querybatch` (free public read), details via `/v1/vulns/{id}`. No paid service.
4. Freshness: PyPI JSON API latest version per direct package (free public read). "OUTDATED" means only "a newer version exists". It is not a defect.

## 3. Direct dependency inventory (39)
| Package | Locked | Latest (PyPI) | Group | Usage evidence (file:line) | Classification |
|---|---|---|---|---|---|
| pydantic | 2.14.3 | 2.14.4 | core | 54 src files (models, settings) | REQUIRED · OUTDATED(patch) |
| pydantic-settings | 2.16.3 | 2.16.4 | core | 7 src files (`core/config.py`, `scale/config.py`, `rag/config.py`) | REQUIRED · OUTDATED(patch) |
| fastapi | 0.164.0 | 0.165.1 | core | `api/main.py`, `control/api.py`, `api/error_handlers.py` | REQUIRED · OUTDATED(minor) |
| uvicorn | 0.54.0 | 0.55.0 | core | `control/server.py:7`; Docker CMD `Dockerfile:50` | REQUIRED · OUTDATED(minor) |
| httpx | 0.28.1 | 0.29.0 | core + test | 23 src files (tools, gateways) | REQUIRED · OUTDATED(minor) |
| pillow | 13.0.0 | = | core | 3 src files (image tools) | REQUIRED |
| pypdf | 7.1.1 | 7.2.0 | core | `tools/pdf_tool.py:18-19` | REQUIRED · OUTDATED(minor) |
| pyyaml | 6.0.3 | 6.0.4 | core | 1 src file + `config/agent_identity.yaml` loader | REQUIRED · OUTDATED(patch) |
| defusedxml | 0.7.1 | = (last release 2021-03) | core | `tools/document_tool.py:18` (XML-bomb protection, **a security control**) | REQUIRED (security) |
| structlog | 26.1.0 | = | core | `observability/logging.py:7` | REQUIRED |
| youtube-transcript-api | 1.2.5 | 1.2.6 | core | lazy import `tools/youtube_tool.py:168` | REQUIRED · OUTDATED(patch) · NEEDS FURTHER INVESTIGATION (could be an extra) |
| sqlalchemy | 2.1.9 | = | core | 11 src files; `alembic/env.py` | REQUIRED (PostgreSQL layer, RLS transactions) |
| psycopg[binary] | 3.3.9 | = | core | driver via URL `postgresql+psycopg://` (`sqlalchemy_repository.py:41-61`); `find_spec` guards `tenancy/db.py:23`, `rag/pg_store.py:180`; `scripts/benchmark_pgvector.py:22` | REQUIRED (no static import in src, used dynamically) |
| alembic | 1.20.1 | = | core | `alembic/env.py:16`, all 6 migrations; console `deep-research-migrate` | REQUIRED |
| streamlit | 1.67.0 | 1.68.0 | dashboard | `dashboard/app.py:20`; tests via `importorskip("streamlit.testing.v1")` | OPTIONAL · OUTDATED(minor) |
| fpdf2 | 2.9.0 | = | export | `export/__init__.py:472` (lazy) | OPTIONAL |
| python-docx | 1.2.0 | = | export | `find_spec("docx")` `dashboard/core.py:752`; export module | OPTIONAL |
| python-pptx | 1.0.2 | = | export | same as above | OPTIONAL |
| rapidocr-onnxruntime | 1.4.4 | = (last release 2025-01-17) | ocr | `tools/ocr.py:47` | OPTIONAL · NEEDS FURTHER INVESTIGATION (maintenance cadence) |
| pytesseract | 0.3.13 | = | ocr | `tools/ocr.py:54` | OPTIONAL |
| **chromadb** | **1.5.9** | = (no fix) | memory | `memory/vector_store.py:125-128` (`PersistentClient`); `find_spec` `memory/factory.py:23`, `dashboard/core.py:764` | OPTIONAL · **VULNERABLE** · **POTENTIALLY REMOVABLE** (owner rule "no chromadb") |
| sentence-transformers | 6.3.0 | = | memory + rag | `memory/embeddings.py:91`, `memory/reranker.py:42`, `rag/embedders.py:55` | OPTIONAL |
| rq | 3.0.0 | 3.0.1 | queue | `scale/queue.py:85-112` | OPTIONAL · OUTDATED(patch) |
| redis | 8.1.0 | 8.2.0 | queue | `scale/queue.py:70` | OPTIONAL · OUTDATED(minor) |
| boto3 | 1.44.5 | 1.44.18 | s3 | `scale/storage.py:111` | OPTIONAL · OUTDATED(patch) |
| opentelemetry-sdk | 1.45.2 | 1.45.3 | tracing | `scale/tracing.py:99-101`, `scale/spanstore.py:177` | OPTIONAL · OUTDATED(patch) |
| opentelemetry-exporter-otlp-proto-http | 1.45.2 | 1.45.3 | tracing | `scale/tracing.py:115` | OPTIONAL · OUTDATED(patch) |
| faiss-cpu | 1.16.0 | = | rag | `rag/index.py:61,150` | OPTIONAL |
| numpy | 2.5.5 / 2.4.6 | 2.5.5 | rag | `rag/index.py:144`; also `tools/ocr.py:114` (OCR relies on numpy via rapidocr's deps, not declared in `ocr`) | OPTIONAL |
| faster-whisper | 1.2.1 | = | media | `media/transcribe.py:59` | OPTIONAL |
| yt-dlp | 2026.10.26 | 2026.11.23 | media | `media/remote.py:133` | OPTIONAL · OUTDATED (site extractors age quickly) |
| av | 15.1.0 | 19.0.2 | media | `media/frames.py:56,91`; cap `<16` reason at `pyproject.toml:84` | OPTIONAL · OUTDATED **by design (keep `<16`)** |
| networkx | 3.7 / 3.6.1 | 3.7 | graph | `scale/graph.py:143` | OPTIONAL |
| neo4j | 6.4.1 | = | graph | `scale/graph.py:237` | OPTIONAL |
| pytest | 9.2.0 | = | test | 141 test files | REQUIRED (test) |
| pytest-asyncio | 1.5.0 | = | test | `tests/conftest.py:18` `pytest_plugins = ["pytest_asyncio"]` | REQUIRED (test; plugin registration, no import) |
| mypy | 2.4.1 | = | test | CI `quality.yml:91` | REQUIRED (CI tool, no import) |
| ruff | 0.17.5 | 0.17.6 | test | CI `quality.yml:89`; enforces the sqlite3 ban `pyproject.toml:124-127` | REQUIRED (CI tool) · OUTDATED(patch) |
| fakeredis | 2.41.0 | = | test | `tests/unit/test_scale_queue.py:96`, `test_scale_multiworker.py:13` (`importorskip`) | REQUIRED (test) |
| *build:* setuptools>=61, wheel | n/a (not in lock) | | build-system | `pyproject.toml:2-3` | REQUIRED (build) |
| *extra* `postgres = []` | — | | alias | `pyproject.toml:67-68` (back-compat, empty) | not a package. Keep |

Counting notes: `httpx` appears in core **and** test (redundant but harmless). `sentence-transformers` is in memory **and** rag. Totals by primary class: REQUIRED 19 (14 core + 5 test) plus 2 build tools; OPTIONAL 20 incl. chromadb (19 excluding it).

## 4. Transitive dependencies (144)
- Full per-package table: **Appendix A** below (183 rows: version, direct/transitive, declaring group, reaching groups, OSV result).
- Packages reachable **only** through one group: memory 29 (all exclusive to chromadb), test 12, core 10, dashboard 8, export 6, ocr 5, media 4, s3 4, queue 2, graph 2, tracing 2, rag 1.
- Transitive classification: REQUIRED-by-closure for the 35 core-closure packages; OPTIONAL for the 136 extras-only packages; no transitive package is a removal candidate on its own (removal happens only through its parent).
- Docker image = core closure only (`Dockerfile:32` `--no-dev`, no extras). chromadb is **not** in the image.

## 5. Vulnerability results (OSV.dev, 2026-12-04)
| Package | ID (aliases) | Severity | Fixed | Applicability (ASSUMPTION) |
|---|---|---|---|---|
| chromadb 1.5.9 | GHSA-f4j7-r4q5-qw2c (CVE-2026-45829, PYSEC-2026-311) | CRITICAL | none (`last_affected 1.5.9`) | pre-auth code injection via the **server** collections endpoint + `trust_remote_code`. ADR uses the embedded client, so likely not reachable |
| chromadb 1.5.9 | GHSA-36p7-vc44-83pf (CVE-2026-45833, PYSEC-2026-3814) | CRITICAL | none | authenticated code injection, server endpoint |
| chromadb 1.5.9 | GHSA-2wm9-hf6c-p5cr (CVE-2026-45830, PYSEC-2026-3813) | HIGH | none | cross-tenant collection access in the Chroma server |
| chromadb 1.5.9 | GHSA-xph7-9rjv-w5fr (CVE-2026-45831, PYSEC-2026-3815) | HIGH | none | `SimpleRBACAuthorizationProvider` scope check (server) |
Other 185 package-versions: no OSV record. This is **not** a guarantee: OSV coverage is limited, and OS-level image findings are separate (A-08: 53 High / 0 Critical recorded in `Dockerfile:16-20`, not re-scanned).

## 6. Findings
| ID | Severity | Finding | Verified? |
|---|---|---|---|
| DEP-01 | HIGH | chromadb is present against the owner's "no chromadb" rule and carries 2 CRITICAL + 2 HIGH unfixed advisories | VERIFIED (pyproject, lock, code, OSV) |
| DEP-02 | MEDIUM | The CI dependency gate (wt `quality.yml:126,151`) audits only the no-extras closure. Extras such as chromadb are never gated, although the wt all-extras job installs them (`:206`) | VERIFIED |
| DEP-03 | LOW | `tools/ocr.py:114` imports numpy, which is not declared in the `ocr` extra (works transitively via rapidocr deps) | VERIFIED (static) |
| DEP-04 | LOW | 17 direct packages are behind PyPI latest (all minor/patch except `av`, which is capped on purpose). Dependabot weekly grouping is configured (`.github/dependabot.yml`) | VERIFIED |
| DEP-05 | INFO | No dependency serves only Features 13/14/17/18. No OIDC/JWT/SAML library exists | VERIFIED |
| DEP-06 | INFO | No SQLite driver package in the lock (`aiosqlite` absent). `sqlite3` is ruff-banned (`pyproject.toml:126-127`) | VERIFIED |

## 7. Verified vs unverified
VERIFIED: manifests, lock graph, import/dynamic-use evidence, OSV and PyPI lookups. NOT VERIFIED: installed versions on the laptop, `pip-audit` output, whether chromadb's advisories are reachable in ADR's embedded mode, and licences (not reviewed in this stage).

## 8. Recommendations (recommendation only; each change needs separate explicit approval)
1. Owner decision on chromadb removal (see the impact analysis). Until then, do not install `--extra memory` in shared environments.
2. Extend the A-11 gate to extras, or document that extras are unaudited.
3. Keep `av>=12.0,<16`. Do not apply Dependabot PRs that lift it.

## 9. Blockers
B-D1: no installed environment, so installed versions and `pip-audit` are NOT VERIFIED. B-D2: the laptop is offline.

---
## Appendix A — full `uv.lock` inventory (generated from `uv.lock` + OSV batch, 2026-12-04)
| # | Package | Locked version | Direct/Transitive | Declared in | Reached via (groups) | OSV (2026-12-04) |
|---|---|---|---|---|---|---|
| 1 | aiohappyeyeballs | 2.7.1 | transitive | — | memory | none |
| 2 | aiohttp | 3.14.5 | transitive | — | memory | none |
| 3 | aiohttp-retry | 2.9.1 | transitive | — | memory | none |
| 4 | aiosignal | 1.4.0 | transitive | — | memory | none |
| 5 | alembic | 1.20.1 | DIRECT | core | core | none |
| 6 | altair | 6.3.0 | transitive | — | dashboard | none |
| 7 | annotated-doc | 0.0.7 | transitive | — | core, memory, rag | none |
| 8 | annotated-types | 0.8.0 | transitive | — | core, memory, rag | none |
| 9 | anyio | 4.16.0 | transitive | — | core, dashboard, media, memory, rag, test | none |
| 10 | ast-serialize | 0.13.1 | transitive | — | test | none |
| 11 | async-timeout | 5.0.1 | transitive | — | queue, test | none |
| 12 | attrs | 26.1.0 | transitive | — | dashboard, memory | none |
| 13 | av | 15.1.0 | DIRECT | media | media | none |
| 14 | bcrypt | 5.0.0 | transitive | — | memory | none |
| 15 | boto3 | 1.44.5 | DIRECT | s3 | s3 | none |
| 16 | botocore | 1.44.5 | transitive | — | s3 | none |
| 17 | build | 1.6.1 | transitive | — | memory | none |
| 18 | certifi | 2026.10.23 | transitive | — | core, dashboard, memory, test, tracing | none |
| 19 | charset-normalizer | 3.5.2 | transitive | — | core, dashboard, memory, tracing | none |
| 20 | chromadb | 1.5.9 | DIRECT | memory | memory | **8 IDs** |
| 21 | click | 8.5.1 | transitive | — | core, dashboard, media, memory, queue, rag | none |
| 22 | cloudpickle | 3.1.3 | transitive | — | memory, rag | none |
| 23 | colorama | 0.4.6 | transitive | — | media, memory, ocr, rag, test | none |
| 24 | croniter | 7.0.0 | transitive | — | queue | none |
| 25 | ctranslate2 | 4.9.0 | transitive | — | media | none |
| 26 | cuda-bindings | 13.5.0 | transitive | — | memory, rag | none |
| 27 | cuda-pathfinder | 1.9.0 | transitive | — | memory, rag | none |
| 28 | cuda-toolkit | 13.2.2 | transitive | — | memory, rag | none |
| 29 | defusedxml | 0.7.1 | DIRECT | core | core | none |
| 30 | durationpy | 0.11 | transitive | — | memory | none |
| 31 | faiss-cpu | 1.16.0 | DIRECT | rag | rag | none |
| 32 | fakeredis | 2.41.0 | DIRECT | test | test | none |
| 33 | fastapi | 0.164.0 | DIRECT | core | core | none |
| 34 | faster-whisper | 1.2.1 | DIRECT | media | media | none |
| 35 | filelock | 4.2.12 | transitive | — | media, memory, rag | none |
| 36 | flatbuffers | 25.12.19 | transitive | — | media, memory, ocr | none |
| 37 | fonttools | 4.68.0 | transitive | — | export | none |
| 38 | fpdf2 | 2.9.0 | DIRECT | export | export | none |
| 39 | frozenlist | 1.8.0 | transitive | — | memory | none |
| 40 | fsspec | 2026.9.0 | transitive | — | media, memory, rag | none |
| 41 | googleapis-common-protos | 1.76.0 | transitive | — | memory, tracing | none |
| 42 | grpcio | 1.85.3 | transitive | — | memory | none |
| 43 | h11 | 0.16.0 | transitive | — | core, dashboard, media, memory, rag, test | none |
| 44 | hf-xet | 1.8.0 | transitive | — | media, memory, rag | none |
| 45 | httpcore | 1.0.9 | transitive | — | core, memory, test | none |
| 46 | httpcore2 | 2.16.2 | transitive | — | media, memory, rag | none |
| 47 | httptools | 0.9.0 | transitive | — | memory | none |
| 48 | httpx | 0.28.1 | DIRECT | core, test | core, memory, test | none |
| 49 | httpx2 | 2.16.2 | transitive | — | media, memory, rag | none |
| 50 | httpx2-jsfetch | 1.0 | transitive | — | media, memory, rag | none |
| 51 | huggingface-hub | 2.4.0 | transitive | — | media, memory, rag | none |
| 52 | idna | 3.20 | transitive | — | core, dashboard, media, memory, rag, test, tracing | none |
| 53 | importlib-resources | 7.1.0 | transitive | — | memory | none |
| 54 | iniconfig | 2.3.1 | transitive | — | test | none |
| 55 | itsdangerous | 2.2.0 | transitive | — | dashboard | none |
| 56 | jinja2 | 3.1.6 | transitive | — | dashboard, memory, rag | none |
| 57 | jmespath | 1.1.0 | transitive | — | s3 | none |
| 58 | joblib | 1.6.0 | transitive | — | memory, rag | none |
| 59 | jsonschema | 4.26.0 | transitive | — | dashboard, memory | none |
| 60 | jsonschema-specifications | 2025.9.1 | transitive | — | dashboard, memory | none |
| 61 | kubernetes | 37.0.1 | transitive | — | memory | none |
| 62 | librt | 0.16.0 | transitive | — | test | none |
| 63 | lxml | 6.1.3 | transitive | — | export | none |
| 64 | mako | 1.4.3 | transitive | — | core | none |
| 65 | markdown-it-py | 4.3.0 | transitive | — | memory, rag | none |
| 66 | markupsafe | 3.0.4 | transitive | — | core, dashboard, memory, rag | none |
| 67 | mdurl | 0.1.2 | transitive | — | memory, rag | none |
| 68 | mmh3 | 5.3.1 | transitive | — | memory | none |
| 69 | mpmath | 1.3.0 | transitive | — | memory, rag | none |
| 70 | multidict | 7.2.1 | transitive | — | memory | none |
| 71 | mypy | 2.4.1 | DIRECT | test | test | none |
| 72 | mypy-extensions | 1.2.0 | transitive | — | test | none |
| 73 | narwhals | 2.29.0 | transitive | — | dashboard, memory, rag | none |
| 74 | neo4j | 6.4.1 | DIRECT | graph | graph | none |
| 75 | networkx | 3.7 | DIRECT | graph | graph, memory, rag | none |
| 76 | numpy | 2.5.5 | DIRECT | rag | dashboard, media, memory, ocr, rag | none |
| 77 | nvidia-cublas | 13.4.1.3 | transitive | — | memory, rag | none |
| 78 | nvidia-cuda-cccl | 13.3.5.0.6 | transitive | — | memory, rag | none |
| 79 | nvidia-cuda-cupti | 13.2.86 | transitive | — | memory, rag | none |
| 80 | nvidia-cuda-nvrtc | 13.2.86 | transitive | — | memory, rag | none |
| 81 | nvidia-cuda-runtime | 13.2.86 | transitive | — | memory, rag | none |
| 82 | nvidia-cudnn-cu13 | 9.26.0.51 | transitive | — | memory, rag | none |
| 83 | nvidia-cufft | 12.2.0.57 | transitive | — | memory, rag | none |
| 84 | nvidia-cufile | 1.17.1.22 | transitive | — | memory, rag | none |
| 85 | nvidia-cusolver | 12.2.0.11 | transitive | — | memory, rag | none |
| 86 | nvidia-cusparse | 12.7.10.12 | transitive | — | memory, rag | none |
| 87 | nvidia-cusparselt-cu13 | 0.8.1 | transitive | — | memory, rag | none |
| 88 | nvidia-nccl-cu13 | 2.30.7 | transitive | — | memory, rag | none |
| 89 | nvidia-nvjitlink | 13.5.37 | transitive | — | memory, rag | none |
| 90 | nvidia-nvshmem-cu13 | 3.7.2 | transitive | — | memory, rag | none |
| 91 | nvidia-nvtx | 13.2.86 | transitive | — | memory, rag | none |
| 92 | oauthlib | 4.0.1 | transitive | — | memory | none |
| 93 | onnxruntime | 1.32.0 | transitive | — | media, memory, ocr | none |
| 94 | opencv-python | 5.1.0.95 | transitive | — | ocr | none |
| 95 | opentelemetry-api | 1.45.2 | transitive | — | core, memory, tracing | none |
| 96 | opentelemetry-exporter-http-transport | 0.66b2 | transitive | — | tracing | none |
| 97 | opentelemetry-exporter-otlp-common | 0.66b2 | transitive | — | memory, tracing | none |
| 98 | opentelemetry-exporter-otlp-proto-common | 1.45.2 | transitive | — | memory, tracing | none |
| 99 | opentelemetry-exporter-otlp-proto-grpc | 1.45.2 | transitive | — | memory | none |
| 100 | opentelemetry-exporter-otlp-proto-http | 1.45.2 | DIRECT | tracing | tracing | none |
| 101 | opentelemetry-proto | 1.45.2 | transitive | — | memory, tracing | none |
| 102 | opentelemetry-sdk | 1.45.2 | DIRECT | tracing | memory, tracing | none |
| 103 | opentelemetry-semantic-conventions | 0.66b2 | transitive | — | memory, tracing | none |
| 104 | orjson | 3.13.0 | transitive | — | memory | none |
| 105 | overrides | 7.7.0 | transitive | — | memory | none |
| 106 | packaging | 26.3 | transitive | — | dashboard, media, memory, ocr, rag, test | none |
| 107 | pandas | 3.1.1 | transitive | — | dashboard | none |
| 108 | pathspec | 1.1.1 | transitive | — | test | none |
| 109 | pillow | 13.0.0 | DIRECT | core | core, dashboard, export, ocr | none |
| 110 | pluggy | 1.7.0 | transitive | — | test | none |
| 111 | propcache | 0.5.4 | transitive | — | memory | none |
| 112 | protobuf | 7.36.2 | transitive | — | dashboard, media, memory, ocr, tracing | none |
| 113 | psycopg | 3.3.9 | DIRECT | core | core | none |
| 114 | psycopg-binary | 3.3.9 | transitive | — | core | none |
| 115 | pyarrow | 26.0.1 | transitive | — | dashboard | none |
| 116 | pybase64 | 1.5.2 | transitive | — | memory | none |
| 117 | pyclipper | 1.4.0 | transitive | — | ocr | none |
| 118 | pydantic | 2.14.3 | DIRECT | core | core, memory, rag | none |
| 119 | pydantic-core | 2.50.4 | transitive | — | core, memory, rag | none |
| 120 | pydantic-settings | 2.16.3 | DIRECT | core | core, memory | none |
| 121 | pydeck | 0.9.3 | transitive | — | dashboard | none |
| 122 | pygments | 2.21.0 | transitive | — | memory, rag, test | none |
| 123 | pypdf | 7.1.1 | DIRECT | core | core | none |
| 124 | pypika | 0.51.1 | transitive | — | memory | none |
| 125 | pyproject-hooks | 1.3.3 | transitive | — | memory | none |
| 126 | pytesseract | 0.3.13 | DIRECT | ocr | ocr | none |
| 127 | pytest | 9.2.0 | DIRECT | test | test | none |
| 128 | pytest-asyncio | 1.5.0 | DIRECT | test | test | none |
| 129 | python-dateutil | 2.9.0.post0 | transitive | — | dashboard, memory, queue, s3 | none |
| 130 | python-docx | 1.2.0 | DIRECT | export | export | none |
| 131 | python-dotenv | 1.2.4 | transitive | — | core, memory | none |
| 132 | python-multipart | 0.0.34 | transitive | — | dashboard | none |
| 133 | python-pptx | 1.0.2 | DIRECT | export | export | none |
| 134 | pytz | 2026.6 | transitive | — | graph | none |
| 135 | pyyaml | 6.0.3 | DIRECT | core | core, media, memory, ocr, rag | none |
| 136 | rapidocr-onnxruntime | 1.4.4 | DIRECT | ocr | ocr | none |
| 137 | redis | 8.1.0 | DIRECT | queue | queue, test | none |
| 138 | referencing | 0.37.0 | transitive | — | dashboard, memory | none |
| 139 | regex | 2026.11.18 | transitive | — | memory, rag | none |
| 140 | requests | 2.34.2 | transitive | — | core, dashboard, memory, tracing | none |
| 141 | requests-oauthlib | 2.0.0 | transitive | — | memory | none |
| 142 | rich | 15.0.0 | transitive | — | memory, rag | none |
| 143 | rpds-py | 2026.9.1 | transitive | — | dashboard, memory | none |
| 144 | rq | 3.0.0 | DIRECT | queue | queue | none |
| 145 | ruff | 0.17.5 | DIRECT | test | test | none |
| 146 | s3transfer | 0.19.3 | transitive | — | s3 | none |
| 147 | safetensors | 0.8.0 | transitive | — | memory, rag | none |
| 148 | scikit-learn | 1.9.1 | transitive | — | memory, rag | none |
| 149 | scipy | 1.18.1 | transitive | — | memory, rag | none |
| 150 | sentence-transformers | 6.3.0 | DIRECT | memory, rag | memory, rag | none |
| 151 | setuptools | 84.2.1 | transitive | — | memory, rag | none |
| 152 | shapely | 2.2.0 | transitive | — | ocr | none |
| 153 | shellingham | 1.5.4 | transitive | — | memory, rag | none |
| 154 | six | 1.17.0 | transitive | — | dashboard, memory, ocr, queue, s3 | none |
| 155 | sortedcontainers | 2.4.0 | transitive | — | test | none |
| 156 | sqlalchemy | 2.1.9 | DIRECT | core | core | none |
| 157 | starlette | 1.10.0 | transitive | — | core, dashboard | none |
| 158 | streamlit | 1.67.0 | DIRECT | dashboard | dashboard | none |
| 159 | structlog | 26.1.0 | DIRECT | core | core | none |
| 160 | sympy | 1.14.0 | transitive | — | memory, rag | none |
| 161 | tenacity | 9.2.1 | transitive | — | memory | none |
| 162 | threadpoolctl | 3.8.0 | transitive | — | memory, rag | none |
| 163 | tokenizers | 0.23.3 | transitive | — | media, memory, rag | none |
| 164 | torch | 2.15.0 | transitive | — | memory, rag | none |
| 165 | tqdm | 4.70.1 | transitive | — | media, memory, ocr, rag | none |
| 166 | transformers | 5.23.0 | transitive | — | memory, rag | none |
| 167 | triton | 3.9.0 | transitive | — | memory, rag | none |
| 168 | truststore | 0.10.5 | transitive | — | media, memory, rag | none |
| 169 | typer | 0.29.2 | transitive | — | memory, rag | none |
| 170 | typing-extensions | 4.16.0 | transitive | — | core, dashboard, export, media, memory, rag, test, tracing | none |
| 171 | typing-inspection | 0.4.5 | transitive | — | core, memory, rag | none |
| 172 | tzdata | 2026.6 | transitive | — | core, dashboard | none |
| 173 | urllib3 | 2.8.0 | transitive | — | core, dashboard, memory, s3, tracing | none |
| 174 | uvicorn | 0.54.0 | DIRECT | core | core, dashboard, memory | none |
| 175 | uvloop | 0.23.0 | transitive | — | memory | none |
| 176 | watchdog | 7.1.0 | transitive | — | dashboard | none |
| 177 | watchfiles | 1.3.0 | transitive | — | memory | none |
| 178 | websocket-client | 1.9.2 | transitive | — | memory | none |
| 179 | websockets | 17.4 | transitive | — | dashboard, memory | none |
| 180 | xlsxwriter | 3.3.1 | transitive | — | export | none |
| 181 | yarl | 1.25.1 | transitive | — | memory | none |
| 182 | youtube-transcript-api | 1.2.5 | DIRECT | core | core | none |
| 183 | yt-dlp | 2026.10.26 | DIRECT | media | media | none |
