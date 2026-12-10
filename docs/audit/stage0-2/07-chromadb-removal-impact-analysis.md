# Stage 0.2 — Task 0.2-05: chromadb Controlled-Removal Impact Analysis & Implementation Plan

**Scope label:** box copy, not laptop. **Decision D-03: APPROVED FOR CONTROLLED REMOVAL PLANNING ONLY.** This document is a plan. Nothing was removed, edited, installed or re-locked.
**Hard preservation rule:** `data/vector_store/chroma.sqlite3` and the HNSW segment directory `data/vector_store/fa89fb16-f719-4805-a1a5-7b8f892de843/` must **not be opened, moved, modified or deleted**. In this audit they were identified only by `stat` and a 15-byte header read (Stage 0).
**Gate status:** backup verified on the box (03): VERIFIED. Laptop backup: BLOCKED. Reference/dependency audit (this doc): VERIFIED (static). **Implementation still needs the laptop backup plus a separate go-ahead.**

## 1. Executive summary
- chromadb has **one runtime import** (`memory/vector_store.py:125`), **two `find_spec` probes** (`memory/factory.py:23`, `dashboard/core.py:764`), one dependency declaration (`pyproject.toml:60`), one MyPy override (`pyproject.toml:139`), and 6 test files. It has **no** API route, entry point, Docker, compose, `.env.example` or migration reference. CI installs it only through `--extra memory` (wt `quality.yml:206`).
- `LocalVectorStore` implements the same `VectorStore` protocol and is already the automatic fallback. Removal is **interface-compatible**. Behaviour differs in persistence, durability, concurrency, scale and score semantics (§4), so a parity test gate is required.
- **Transitive packages:** the lock graph proves that all **29** packages (chromadb + 28 transitive) are reachable **only** through chromadb, so **29/29 are removable per `uv.lock` (VERIFIED, static)**. A further 57 packages in chromadb's closure **stay** because core or other extras need them. Final confirmation needs the approved re-lock (`uv lock`) diff: **NOT VERIFIED** until then.
- **Finding CH-05 (new):** a **stale JSON store already exists**: main `data/vector_store/research_memory.json` (7,768,606 bytes, mtime 2026-11-29 19:32 as stored in the zip). After removal, `LocalVectorStore` would load that old index. Hits may then be stale relative to the Chroma index. Hydration via PostgreSQL limits harm, but retrieval parity is not guaranteed. The plan re-indexes into a **new** file name to avoid touching or reusing it.

## 2. Reference audit (integration worktree; main is identical except where noted)
| Location | Reference | Kind | Class |
|---|---|---|---|
| `pyproject.toml:59-62` | `memory = ["chromadb>=0.5", "sentence-transformers>=2.7"]` | dependency declaration | VERIFIED |
| `pyproject.toml:139` | MyPy `ignore_missing_imports` list includes `chromadb` | tooling | VERIFIED |
| `uv.lock` | 9 lines mention chroma (package + dependants) | lock | VERIFIED |
| `src/deep_research/memory/vector_store.py:1,117-147` | `ChromaVectorStore`, `import chromadb` (`:125`), `PersistentClient` (`:128`), `{"hnsw:space": "cosine"}` (`:129-130`) | runtime import (lazy) | VERIFIED |
| `src/deep_research/memory/vector_store.py:150-160` | `get_vector_store(prefer_chroma=True)` tries Chroma, catches any exception, falls back to `LocalVectorStore` | dynamic selection | VERIFIED |
| `src/deep_research/memory/factory.py:20-23` | `semantic_extra_available()` = chromadb **or** sentence_transformers | dynamic probe | VERIFIED |
| `src/deep_research/memory/factory.py:144` | `SemanticResearchMemory(..., store=get_vector_store(base / "vector_store"))` | wiring | VERIFIED |
| `src/deep_research/dashboard/core.py:764,769` | status label "Chroma (local)" vs "local JSON (fallback)" | UI probe | VERIFIED |
| `src/deep_research/core/config.py:202` | comment describing `auto` memory mode | comment | VERIFIED |
| entry points `pyproject.toml:99-106` | none | — | VERIFIED |
| `Dockerfile`, `Dockerfile.distroless` (archived, unsupported), `docker-compose.yml`, `render.yaml`, `.env.example`, `config/` | none | — | VERIFIED |
| CI | wt `quality.yml:206` `--extra memory`; main CI installs `test`+`dashboard` only (`main:quality.yml:63`) | install | VERIFIED |
| tests | `test_memory_vector_store.py:6,51-67` (fake client and fake module); `test_optional_features.py:18` (`"memory": ["chromadb"]`, wt only); `test_dashboard_memory.py:42`, `test_memory_wiring.py:45`, `test_phase3_fix_edge_cases.py:22`, `test_phase3_edge_cases.py:42` (block/patch imports) | tests | VERIFIED (presence); results NOT VERIFIED |
| docs | `README.md:103` badge; `docs/DASHBOARD_GUIDE_TELUGU.md:39`; `docs/project/OPTIONAL_FEATURE_CI_COVERAGE.md:10`; `docs/A07_CI_OPTIONAL_FEATURE_COVERAGE_ASSESSMENT.md:25`; HNSW mentions in `FULL_CODEBASE_AUDIT_REPORT.md:83,313,436`, `PHASE4_F5_IMPLEMENTATION_SPEC.md:19`, `PHASE4_READINESS_REPORT.md:12`, `NINE_FEATURE_CAPABILITY_MATRIX.md:21`, `CAPABILITY_MATRIX.md:31`, `PHASE1_*` | docs (historical ones stay) | VERIFIED |
| runtime data (main, git-ignored) | `data/vector_store/chroma.sqlite3` (1,929,216 B), segment dir `fa89fb16-…/` (4 `.bin` files), `data/vector_store/research_memory.json` (7,768,606 B) | data, **preserve** | VERIFIED (stat only) |

## 3. Transitive dependency verification
### 3.1 The 29 packages that leave the lock graph (each checked against every other root: core, all extras, test)
| # | Package | Locked | Required by (lock graph) | Other path that keeps it? | Class |
|---|---|---|---|---|---|
| 1 | aiohappyeyeballs | 2.7.1 | aiohttp | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 2 | aiohttp | 3.14.5 | aiohttp-retry, kubernetes | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 3 | aiohttp-retry | 2.9.1 | kubernetes | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 4 | aiosignal | 1.4.0 | aiohttp | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 5 | bcrypt | 5.0.0 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 6 | build | 1.6.1 | chromadb | none in uv.lock — chromadb runtime dep; not the PEP 517 build backend (setuptools/wheel are separate) | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 7 | chromadb | 1.5.9 | agentic-deep-research[memory] | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 8 | durationpy | 0.11 | kubernetes | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 9 | frozenlist | 1.8.0 | aiohttp, aiosignal | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 10 | grpcio | 1.85.3 | chromadb, opentelemetry-exporter-otlp-proto-grpc | none in uv.lock — chromadb + otlp-proto-grpc (itself only via chromadb); the tracing extra uses proto-**http** | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 11 | httptools | 0.9.0 | uvicorn[standard] | none in uv.lock — pulled by `uvicorn[standard]`, which only chromadb requests; core `uvicorn` is plain (`pyproject.toml:37`) | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 12 | importlib-resources | 7.1.0 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 13 | kubernetes | 37.0.1 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 14 | mmh3 | 5.3.1 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 15 | multidict | 7.2.1 | aiohttp, yarl | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 16 | oauthlib | 4.0.1 | requests-oauthlib | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 17 | opentelemetry-exporter-otlp-proto-grpc | 1.45.2 | chromadb | none in uv.lock — only chromadb; ADR uses `otlp.proto.http` (`scale/tracing.py:115`) | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 18 | orjson | 3.13.0 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 19 | overrides | 7.7.0 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 20 | propcache | 0.5.4 | aiohttp, yarl | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 21 | pybase64 | 1.5.2 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 22 | pypika | 0.51.1 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 23 | pyproject-hooks | 1.3.3 | build | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 24 | requests-oauthlib | 2.0.0 | kubernetes | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 25 | tenacity | 9.2.1 | chromadb | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 26 | uvloop | 0.23.0 | uvicorn[standard] | none in uv.lock — same as httptools (non-Windows marker) | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 27 | watchfiles | 1.3.0 | uvicorn[standard] | none in uv.lock — same as httptools | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 28 | websocket-client | 1.9.2 | kubernetes | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |
| 29 | yarl | 1.25.1 | aiohttp | none in uv.lock | REMOVABLE per lock graph: VERIFIED (static); final: NOT VERIFIED until re-lock |

Result: **29 of 29 removable per the lock graph** (chromadb itself + 28 transitive). Caveats (all NOT VERIFIED until the approved re-lock):
1. `uv lock` may re-resolve shared packages to different versions. Review the lock diff line by line.
2. Environments that installed `--extra memory` also had `uvicorn[standard]` speed-ups (`uvloop`, `httptools`, `watchfiles`) via chromadb. Removing them reverts uvicorn to pure-Python loop/parser in those envs. Docker/core never had them.
3. `onnxruntime`, `tokenizers`, `numpy`, `opentelemetry-api/sdk` are **not** in the 29; they stay (3.2).

### 3.2 Packages in chromadb's closure that must STAY (57)
| Package | Locked | Still reached via | Other dependants (sample) |
|---|---|---|---|
| annotated-doc | 0.0.7 | core, memory, rag | fastapi, typer |
| annotated-types | 0.8.0 | core, memory, rag | pydantic |
| anyio | 4.16.0 | core, dashboard, media, memory, rag, test | fastapi, httpx, httpx2, starlette, streamlit |
| attrs | 26.1.0 | dashboard | jsonschema, referencing |
| certifi | 2026.10.23 | core, dashboard, test, tracing | httpcore, httpx, requests |
| charset-normalizer | 3.5.2 | core, dashboard, tracing | requests |
| click | 8.5.1 | core, dashboard, media, memory, queue, rag | huggingface-hub, rq, streamlit, uvicorn |
| colorama | 0.4.6 | media, memory, ocr, rag, test | pytest, tqdm, typer |
| filelock | 4.2.12 | media, memory, rag | huggingface-hub, torch |
| flatbuffers | 25.12.19 | media, ocr | onnxruntime |
| fsspec | 2026.9.0 | media, memory, rag | huggingface-hub, torch |
| googleapis-common-protos | 1.76.0 | tracing | opentelemetry-exporter-otlp-proto-http |
| h11 | 0.16.0 | core, dashboard, media, memory, rag, test | httpcore, httpcore2, uvicorn |
| hf-xet | 1.8.0 | media, memory, rag | huggingface-hub |
| httpcore | 1.0.9 | core, test | httpx |
| httpcore2 | 2.16.2 | media, memory, rag | httpx2 |
| httpx | 0.28.1 | core, test | agentic-deep-research, agentic-deep-research[test] |
| httpx2 | 2.16.2 | media, memory, rag | huggingface-hub |
| httpx2-jsfetch | 1.0 | media, memory, rag | httpx2 |
| huggingface-hub | 2.4.0 | media, memory, rag | faster-whisper, sentence-transformers, tokenizers, transformers |
| idna | 3.20 | core, dashboard, media, memory, rag, test, tracing | anyio, httpx, httpx2, requests |
| jsonschema | 4.26.0 | dashboard | altair |
| jsonschema-specifications | 2025.9.1 | dashboard | jsonschema |
| markdown-it-py | 4.3.0 | memory, rag | rich |
| mdurl | 0.1.2 | memory, rag | markdown-it-py |
| numpy | 2.5.5 | dashboard, media, memory, ocr, rag | agentic-deep-research[rag], ctranslate2, faiss-cpu, onnxruntime, opencv-python, pandas |
| onnxruntime | 1.32.0 | media, ocr | faster-whisper, rapidocr-onnxruntime |
| opentelemetry-api | 1.45.2 | core, tracing | fastapi, opentelemetry-exporter-http-transport, opentelemetry-exporter-otlp-proto-http, opentelemetry-sdk, opentelemetry-semantic-conventions |
| opentelemetry-exporter-otlp-common | 0.66b2 | tracing | opentelemetry-exporter-otlp-proto-http |
| opentelemetry-exporter-otlp-proto-common | 1.45.2 | tracing | opentelemetry-exporter-otlp-proto-http |
| opentelemetry-proto | 1.45.2 | tracing | opentelemetry-exporter-otlp-proto-common, opentelemetry-exporter-otlp-proto-http |
| opentelemetry-sdk | 1.45.2 | tracing | agentic-deep-research[tracing], opentelemetry-exporter-otlp-common, opentelemetry-exporter-otlp-proto-http |
| opentelemetry-semantic-conventions | 0.66b2 | tracing | opentelemetry-sdk |
| packaging | 26.3 | dashboard, media, memory, ocr, rag, test | altair, faiss-cpu, huggingface-hub, onnxruntime, pytesseract, pytest |
| protobuf | 7.36.2 | dashboard, media, ocr, tracing | googleapis-common-protos, onnxruntime, opentelemetry-proto, streamlit |
| pydantic | 2.14.3 | core, memory, rag | agentic-deep-research, fastapi, pydantic-settings, typer |
| pydantic-core | 2.50.4 | core, memory, rag | pydantic |
| pydantic-settings | 2.16.3 | core | agentic-deep-research |
| pygments | 2.21.0 | memory, rag, test | pytest, rich |
| python-dateutil | 2.9.0.post0 | dashboard, queue, s3 | botocore, croniter, pandas |
| python-dotenv | 1.2.4 | core | pydantic-settings, uvicorn[standard] |
| pyyaml | 6.0.3 | core, media, memory, ocr, rag | agentic-deep-research, ctranslate2, huggingface-hub, rapidocr-onnxruntime, transformers, uvicorn[standard] |
| referencing | 0.37.0 | dashboard | jsonschema, jsonschema-specifications |
| requests | 2.34.2 | core, dashboard, tracing | opentelemetry-exporter-http-transport[requests], opentelemetry-exporter-otlp-proto-http, streamlit, youtube-transcript-api |
| rich | 15.0.0 | memory, rag | typer |
| rpds-py | 2026.9.1 | dashboard | jsonschema, referencing |
| shellingham | 1.5.4 | memory, rag | typer |
| six | 1.17.0 | dashboard, ocr, queue, s3 | python-dateutil, rapidocr-onnxruntime |
| tokenizers | 0.23.3 | media, memory, rag | faster-whisper, sentence-transformers, transformers |
| tqdm | 4.70.1 | media, memory, ocr, rag | faster-whisper, huggingface-hub, rapidocr-onnxruntime, sentence-transformers, transformers |
| truststore | 0.10.5 | media, memory, rag | httpcore2, httpx2 |
| typer | 0.29.2 | memory, rag | transformers |
| typing-extensions | 4.16.0 | core, dashboard, export, media, memory, rag, test, tracing | alembic, altair, anyio, fastapi, httpx2, huggingface-hub |
| typing-inspection | 0.4.5 | core, memory, rag | fastapi, pydantic, pydantic-settings |
| urllib3 | 2.8.0 | core, dashboard, s3, tracing | botocore, requests |
| uvicorn | 0.54.0 | core, dashboard | agentic-deep-research, streamlit |
| websockets | 17.4 | dashboard | streamlit, uvicorn[standard] |

## 4. LocalVectorStore compatibility analysis
| Aspect | ChromaVectorStore | LocalVectorStore | Impact | Class |
|---|---|---|---|---|
| Interface | `backend`, `upsert`, `search`, `count` (`vector_store.py:117-147`) | same protocol (`:42-53,56-114`), `backend="local-json"` | drop-in | VERIFIED |
| Search | Chroma HNSW (approximate), score `1 - cosine distance` (`:143`) | exact brute-force cosine over all items (`:84-111`), score in [-1,1] | exact ⊇ ANN recall; ranking can differ slightly; slower on large sets (O(n) Python loop) | VERIFIED (code) / performance NOT VERIFIED |
| Persistence | embedded SQLite + HNSW segment files under `data/vector_store/` | one JSON file `<dir>/<collection>.json`, **entire file rewritten on every upsert** (`:80-82`) | write amplification; non-atomic `write_text`; a crash mid-write leaves a truncated file, and the loader then logs and **starts empty** (`:66-73`) | VERIFIED (code) |
| Concurrency | SQLite locking | no locking; concurrent writers (API + dashboard + worker) can clobber the file | risk if several processes index | VERIFIED (code) / effect NOT VERIFIED |
| Dimension mismatch | Chroma raises | skips the item and warns (`:95-97,109-110`) | silent drop vs error | VERIFIED |
| Metadata | Chroma restricts types | any JSON value | more permissive | VERIFIED |
| Data migration | — | **no importer from Chroma**. Rebuild via `SemanticResearchMemory.index_existing(max_sessions=100)` (`research_memory.py:191-194`), capped at 100 sessions per call | history beyond 100 sessions needs repeated or larger runs | VERIFIED (code) |
| Existing file | — | `data/vector_store/research_memory.json` already exists (stale, 2026-11-29) and would be loaded | CH-05: use a new collection name for the rebuilt index | VERIFIED (stat) |
| Tenant handling | none | none (S-08) | unchanged; hydration stays owner-checked | VERIFIED |
| Mode selection | `auto` → `semantic` if chromadb **or** sentence_transformers | unchanged with sentence-transformers present; else `lexical` (PostgreSQL) | `memory` extra keeps sentence-transformers | VERIFIED |

## 5. Implementation plan (for a later, separately approved step; not executed)
**Pre-gates:** (G1) laptop backup verified (prompt in 03 §6); (G2) owner go-ahead for implementation; (G3) baseline parity run (§6) captured **before** any change, with chromadb still installed.
1. **Branch/worktree:** work in the integration worktree after P0 integration order is agreed, or in a new dedicated worktree from the agreed base. No commit without approval.
2. `pyproject.toml`: `memory = ["sentence-transformers>=2.7"]` (remove `chromadb>=0.5`). Remove `chromadb` from the MyPy override list (optional; harmless if kept).
3. `uv lock` (approved network step) → review the lock diff: expect exactly the 29 packages removed and no version changes elsewhere. Any other change: stop and report.
4. Source: **no change required** for correctness (fallback exists). Optional, separately approved hardening:
   - `get_vector_store` default `prefer_chroma=False`, or delete `ChromaVectorStore` **only after** the owner explicitly approves code deletion (D-03 covers dependency removal planning, not code deletion).
   - Atomic JSON write (temp file + `os.replace`) and a file lock.
   - Dashboard label text.
5. **Data:** set the memory collection for the rebuilt index to a new name (e.g. `research_memory_v2`) so the old `research_memory.json` is neither read nor overwritten. Leave `chroma.sqlite3` and the segment dir untouched. Document them as legacy local data.
6. Tests: update `test_optional_features.py:18` to `"memory": ["sentence_transformers"]` (same check, new module; not weaker). Keep `test_memory_vector_store.py` Chroma tests (they use a fake client) unless code deletion is approved.
7. CI: wt `quality.yml:206` keeps `--extra memory` (now without chromadb).
8. Docs: README badge, `DASHBOARD_GUIDE_TELUGU.md:39`, `OPTIONAL_FEATURE_CI_COVERAGE.md:10`, `A07_…:25` (proposed; historical audit docs unchanged).

## 6. Retrieval-parity & regression test plan
| ID | Test | Method | Pass criterion |
|---|---|---|---|
| T1 | Baseline capture (before) | With chromadb installed, fixed query set (≥30 queries from saved report objectives), record top-10 `session_id`/`evidence_id` + scores from `SemanticResearchMemory.query` against a **copy** of the data dir | file saved; no write to the original data dir |
| T2 | Rebuild | after removal, `index_existing` into the new collection (copy of the PG DB or read-only repo) | count == number of evidence items indexed before (± skipped dims, logged) |
| T3 | Parity | compare T1 vs post-removal results | recall@10 vs Chroma ≥ 0.95, top-1 agreement ≥ 0.90 (proposed thresholds; owner to confirm). Exact search should be ≥ ANN |
| T4 | Mode resolution | `resolve_memory_mode("auto")` with and without sentence-transformers | `semantic` / `lexical` as in §4 |
| T5 | Fallback safety | corrupt JSON file in a temp dir | starts empty, logs a warning, no crash (existing behaviour); flag for hardening |
| T6 | Tenant hydration | two tenants, memory hit from B under A context | hit dropped (owner check) |
| T7 | Unit/regression suite | `pytest -q tests/unit/test_memory_*.py tests/unit/test_dashboard_memory.py tests/unit/test_phase3_*edge_cases.py tests/unit/test_optional_features.py` + full suite | 0 failed; no test weakened or deleted |
| T8 | Dependency checks | `uv lock --check --offline`; `uv tree --frozen --all-extras` shows no chromadb; pip-audit over `--all-extras` | clean |
| T9 | Data preservation | `sha256sum data/vector_store/chroma.sqlite3` + segment files before and after | identical |

## 7. Rollback plan
1. Revert `pyproject.toml` and `uv.lock` to the pre-change versions (from the verified backup or a git diff; no history rewrite).
2. `uv sync --extra memory` (approved) brings chromadb 1.5.9 back. **Rollback re-introduces the 4 advisories.**
3. Point the collection back to the default name. `chroma.sqlite3` was never touched, so Chroma resumes with its old index.
4. Verify with T7 and T9.

## 8. Findings
| ID | Severity | Finding | Class |
|---|---|---|---|
| CH-01 | HIGH | chromadb 1.5.9: 2 CRITICAL + 2 HIGH OSV advisories, no fix; owner rule "no chromadb" | VERIFIED |
| CH-02 | INFO | 29/29 packages removable per lock graph | VERIFIED (static) / NOT VERIFIED (re-lock) |
| CH-03 | MEDIUM | `LocalVectorStore` durability/concurrency weaker (full rewrite, non-atomic, no lock) | VERIFIED (code) |
| CH-04 | MEDIUM | no Chroma→JSON migration; rebuild capped at 100 sessions per call | VERIFIED (code) |
| CH-05 | MEDIUM | stale `research_memory.json` would be auto-loaded | VERIFIED (stat) |
| CH-06 | LOW | memory remains untenanted (S-08), unchanged by removal | VERIFIED |
| CH-07 | — | laptop env and data state unknown | BLOCKED |
