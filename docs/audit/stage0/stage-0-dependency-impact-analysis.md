# Stage 0 — Dependency Removal Impact Analysis (Workstream E)

**Scope label:** all findings are **[box copy, not laptop]**. READ-ONLY. **Recommendation only.** Nothing was uninstalled, upgraded, downgraded, replaced or re-locked. Any change below needs a **separate explicit approval** from Leela.
**Date:** 2026-12-04 (IST)

## 1. Executive summary
- **Exactly one removal is proposed: `chromadb`** (from the `memory` extra). Three reasons: (a) the owner constraint "no chromadb"; (b) 4 unfixed advisories, 2 CRITICAL and 2 HIGH (OSV, 2026-12-04); (c) it persists data in an embedded **SQLite** file (`chroma.sqlite3`) outside PostgreSQL, which conflicts with "PostgreSQL only, SQLite not permitted".
- The code already contains a non-Chroma fallback, `LocalVectorStore` (JSON), selected automatically when Chroma is missing (`memory/vector_store.py:149-160`). Removal is therefore **technically possible without source changes**. Two edits would still be needed: one test expectation and the docs. Each needs its own approval, and the test change must not weaken anything.
- No other dependency is proposed for removal. Items considered and **not** proposed are listed in §4.

## 2. Methodology
Lock-graph reachability (which packages leave the lock if chromadb is dropped), static call-site analysis (imports, `find_spec`, fallbacks), test and CI usage, Docker image contents, and OSV advisory review. Runtime impact statements are **ASSUMPTIONS** unless marked VERIFIED. No test was run.

## 3. Proposed removal: `chromadb` (`pyproject.toml:60`, locked 1.5.9)
| Field | Analysis |
|---|---|
| **Why removal is proposed** | Owner constraint "no chromadb"; OSV: GHSA-f4j7-r4q5-qw2c (CRITICAL), GHSA-36p7-vc44-83pf (CRITICAL), GHSA-2wm9-hf6c-p5cr (HIGH), GHSA-xph7-9rjv-w5fr (HIGH), none fixed (`last_affected 1.5.9`). Embedded SQLite persistence (`data/vector_store/chroma.sqlite3` exists, SQLite magic header, 1.9 MB, mtime 2026-12-02 18:14; git-ignored by `.gitignore:104,106,127`; contents not opened) |
| **Modules that depend on it** | `memory/vector_store.py:117-147` `ChromaVectorStore` (lazy `import chromadb` at `:125`); `memory/vector_store.py:149-160` `get_vector_store(prefer_chroma=True)`; `memory/factory.py:20-23` `semantic_extra_available()` (chromadb **or** sentence_transformers); `dashboard/core.py:764,769` status label "Chroma (local)"; `core/config.py:202` comment. No API route, migration, tenancy or security module imports it (VERIFIED, `rg`) |
| **Direct & transitive effects** | Dropping chromadb removes **29 packages** from the lock graph (VERIFIED by reachability): aiohappyeyeballs, aiohttp, aiohttp-retry, aiosignal, bcrypt, build, chromadb, durationpy, frozenlist, grpcio, httptools, importlib-resources, kubernetes, mmh3, multidict, oauthlib, opentelemetry-exporter-otlp-proto-grpc, orjson, overrides, propcache, pybase64, pypika, pyproject-hooks, requests-oauthlib, tenacity, uvloop, watchfiles, websocket-client, yarl. Shared packages stay (numpy, onnxruntime, tokenizers, opentelemetry-sdk/api, pydantic, uvicorn, httpx, …). Core closure unchanged |
| **Runtime impact** | ASSUMPTION (code-read): with `long_term_memory=auto` and sentence-transformers still installed (memory/rag extra), mode stays `semantic` (`factory.py:38-44`). `get_vector_store` catches the import error and returns `LocalVectorStore` (JSON at `<memory_dir>/vector_store/research_memory.json`). Without sentence-transformers, mode becomes `lexical` (PostgreSQL-backed `list_sessions`). Existing Chroma index data would **no longer be read**, and semantic memory would need re-indexing (`SemanticResearchMemory.index_existing`, `research_memory.py:191-194`). Exact-search performance of the JSON store on large histories is NOT VERIFIED |
| **API impact** | None. No FastAPI or Control route references Chroma (VERIFIED). Dashboard status text changes from "Chroma (local)" to "local JSON (fallback)" (`dashboard/core.py:769`) |
| **Security impact** | Positive: removes 4 unfixed advisories and 29 transitive packages (smaller attack surface; grpc/kubernetes/aiohttp stack gone); removes a non-PostgreSQL SQLite store. Neutral for tenant isolation: the JSON store is also untenanted (security report S-08), and hydration stays owner-checked. **No security control depends on chromadb** (VERIFIED) |
| **Testing impact** | Tests stub chromadb with a fake module (`tests/unit/test_memory_vector_store.py:64`), so they are unaffected. `tests/unit/test_optional_features.py:18` maps `"memory": ["chromadb"]` and would need a matching update. Changing it requires separate approval and must not weaken the check. Tests probing `find_spec("chromadb")` (`test_dashboard_memory.py:42`, `test_phase3_fix_edge_cases.py:22`, `test_memory_wiring.py:45`) monkeypatch both names and are expected to keep passing (ASSUMPTION, not run). wt CI all-extras job installs `--extra memory` (`quality.yml:206`). The lockfile check `uv lock --check` (`quality.yml:61`) requires a re-lock in the same approved change |
| **PostgreSQL integration impact** | None negative. chromadb never touches PostgreSQL. Removal moves the repo closer to "PostgreSQL only". A future pgvector-backed memory store would be a **new implementation** and is **not** proposed here |
| **Replacement requirements** | None mandatory (`LocalVectorStore` already exists). Optional future: memory on pgvector (separate design and approval) |
| **Rollback considerations** | Re-add `"chromadb>=0.5"` to `memory` and re-lock. The Chroma data dir remains on disk (do not delete it, per owner rule). Rollback re-introduces the advisories |
| **Recommended action** | **REMOVE from the `memory` extra, pending explicit owner approval**, as one isolated change: `pyproject.toml` + `uv.lock` + `test_optional_features.py:18` mapping + docs. Before that change, do not install `--extra memory` anywhere shared. Keep `sentence-transformers`. Keep `data/vector_store/` untouched |

## 4. Considered and NOT proposed for removal
| Package / item | Reason kept |
|---|---|
| `av` | owner rule: keep `av>=12.0,<16` (`pyproject.toml:84`, faster-whisper 1.2 compatibility) |
| `streamlit` | serves the existing dashboard (not Feature 18) |
| `youtube-transcript-api` (core) | used by `tools/youtube_tool.py:168`. Moving it to an extra is possible (NEEDS FURTHER INVESTIGATION) but is not a removal and is not proposed |
| `rapidocr-onnxruntime` | used by OCR. The maintenance concern (last release 2025-01-17) needs investigation, not removal |
| duplicate `httpx` in `test`, duplicate `sentence-transformers` in memory/rag | harmless declarations. Not worth a lock change |
| empty `postgres = []` extra | backward-compatible alias (`pyproject.toml:67-68`) |
| any package tied to Features 13/14/17/18 | none exists (DEP-05) |

## 5. Verified vs unverified
VERIFIED: dependants, lock-graph effect (29 packages), test/CI references, absence of security/API coupling, OSV advisories. ASSUMPTION / NOT VERIFIED: runtime fallback behaviour, performance, advisory reachability in embedded mode, test outcomes.

## 6. Blockers
B-E1: owner approval needed for any dependency change. B-E2: a re-lock needs network and `uv lock`, which is outside this READ-ONLY stage.
