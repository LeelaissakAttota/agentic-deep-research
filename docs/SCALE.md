# Scaling Agentic Deep Research (Phase 6): optional backends

PostgreSQL is **mandatory** for research-session persistence: set `ADR_DATABASE_URL` before starting the app or
the control API. All other backends below are optional and off by default. With no other `ADR_*` variables set,
exports are only downloaded (or saved to a local folder on request), research runs in the control API process,
no tracing, no experiments, and a knowledge graph built locally in memory. There is no other database or in-memory
persistence fallback.

The dashboard shows the real state of each backend under **Tools & Integration → Scale backends**
(probed live, cached 60 s): `not configured` (using the default), `configured`/`connected`, or clearly
marked `unavailable` (missing Python extra), `unreachable` (service down) or `invalid config`. Status rows
never contain passwords, keys or URLs with credentials.

| # | Feature | Enable with | Python extra | Default without it |
|---|---|---|---|---|
| 1 | Background job queue (RQ on Redis) | `ADR_REDIS_URL` | `queue` | in-process runs |
| 2 | Session database (PostgreSQL, mandatory) | `ADR_DATABASE_URL` | bundled (core dependency) | none — startup fails closed |
| 3 | Artifact storage (MinIO / S3) | `ADR_S3_BUCKET` (+ `ADR_S3_*`) | `s3` | `data/artifacts/` folder |
| 4 | Tracing (OpenTelemetry) | `ADR_OTEL_EXPORTER=console\|otlp`, `ADR_TRACE_STORE=postgres\|jsonl` | `tracing` | off |
| 5 | A/B experiments | `ADR_AB_CONFIG` | – | default prompts |
| 6 | Knowledge graph sync (Neo4j) + GraphRAG | `ADR_NEO4J_URI`, `ADR_GRAPH_RAG`, `ADR_GRAPH_AUTO_SYNC` | `graph` | local graph only |
| 7 | Chrome extension | load `extensions/agentic-deep-research-chrome` | – | – |

Install extras as needed, e.g. `pip install -e ".[dashboard,queue,s3,tracing,graph]"`. PostgreSQL drivers (`sqlalchemy`, `psycopg`) are core dependencies; the `postgres` extra is a no-op alias for compatibility.

## Local services: docker-compose

`docker-compose.yml` starts free local services, all bound to `127.0.0.1`:

```bash
docker compose up -d                   # redis :6379, postgres :5433, minio/Silo :9000 (console :9001), otel-collector :4318
docker compose --profile graph up -d   # + neo4j :7474/:7687
```

Host ports are configurable (always bound to `127.0.0.1`). Postgres uses host port **5433** by default so it
does not clash with a locally installed PostgreSQL on 5432 (common on Windows with Docker Desktop). Set any of
these in your shell or in the `.env` next to `docker-compose.yml`, and change the matching `ADR_*` URL below:

| Variable | Default | Service |
|---|---|---|
| `ADR_PG_PORT` | 5433 | Postgres |
| `ADR_REDIS_PORT` | 6379 | Redis |
| `ADR_MINIO_PORT` / `ADR_MINIO_CONSOLE_PORT` | 9000 / 9001 | MinIO API / console |
| `ADR_OTEL_PORT` | 4318 | OTLP/HTTP collector |
| `ADR_NEO4J_HTTP_PORT` / `ADR_NEO4J_BOLT_PORT` | 7474 / 7687 | Neo4j browser / Bolt |

PowerShell example: `$env:ADR_PG_PORT=5434; docker compose up -d`, then use `...@localhost:5434/adr`.

**Object storage image.** The upstream `minio/minio` / `minio/mc` images (Docker Hub and quay.io) are no longer
published, so `docker compose` uses **Silo** (`docker.io/pgsty/silo`), the community-maintained MinIO fork with the
same S3 API, `MINIO_*` variables, ports 9000/9001 and on-disk format, plus `docker.io/pgsty/mc` for bucket setup. Both
are pinned to `RELEASE.2026-10-18T00-00-00Z` with a multi-arch (amd64/arm64) digest. Any S3-compatible endpoint
works instead: point `ADR_S3_ENDPOINT` at it.

**Pinned images.** Every image is pinned to an exact version plus its multi-arch digest (checked on Docker Hub,
anonymous pull, amd64 + arm64), so `docker compose pull` is reproducible:

| Service | Image |
|---|---|
| redis | `redis:7.4.11-alpine` |
| postgres | `pgvector/pgvector:0.8.7-pg16-bookworm` (PostgreSQL 16.15 + pgvector 0.8.7; stay on major 16 - the `postgres-data` volume is a PG16 cluster) |
| minio | `pgsty/silo:RELEASE.2026-10-18T00-00-00Z` |
| minio-init | `pgsty/mc:RELEASE.2026-10-18T00-00-00Z` |
| otel-collector | `otel/opentelemetry-collector:0.163.2` |
| neo4j | `neo4j:5.26.32-community` |

To upgrade, change tag and digest together (`docker buildx imagetools inspect <image:tag>` prints the digest).

The compose file has no built-in passwords: set `ADR_PG_PASSWORD`, `ADR_MINIO_PASSWORD` (and, for the `graph`
profile, `ADR_NEO4J_PASSWORD`) in `.env` before `docker compose up` (compose stops with a clear message if one is
missing). `<local-password>` below stands for the value you chose. An existing `postgres-data` volume keeps the
password it was created with, so reuse that value. Matching `.env` entries:

```dotenv
ADR_REDIS_URL=redis://localhost:6379/0
ADR_DATABASE_URL=postgresql://adr:<local-password>@localhost:5433/adr
ADR_S3_BUCKET=adr-artifacts
ADR_S3_ENDPOINT=http://localhost:9000
ADR_S3_ACCESS_KEY=adr-local
ADR_S3_SECRET_KEY=<local-password>
ADR_OTEL_EXPORTER=otlp
ADR_OTEL_ENDPOINT=http://localhost:4318/v1/traces
ADR_NEO4J_URI=bolt://localhost:7687
ADR_NEO4J_PASSWORD=<local-password>
```

On Windows without Docker, Redis-compatible **Memurai** (free developer edition) or Redis under WSL work for the
queue, and the PostgreSQL Windows installer works for the database; or simply leave them unset.

## 1. Job queue

With `ADR_REDIS_URL` set, the control API enqueues each research run on the RQ queue `ADR_RQ_QUEUE`
(default `adr`) and follows the job; logs, stop requests and results still appear in the dashboard. Start
one or more workers:

```bash
deep-research-worker            # uses SimpleWorker automatically on Windows (RQ's default worker needs fork)
deep-research-worker --simple   # force SimpleWorker anywhere
deep-research-worker --burst    # drain the queue and exit
```

Notes: approval-mode runs need step-by-step approvals, so they always run in-process. Jobs carry only the
objective, mode, attachments and run id; workers read API keys from their own `.env`/secret store, never from
Redis. If the queue extra is missing or the URL is invalid, the control API keeps running in-process and the
status row explains why. `ADR_JOB_TIMEOUT_SECONDS` (default 1800) and `ADR_JOB_POLL_SECONDS` tune jobs.

## 1b. Multi-worker topology and HA considerations (P4-04)

Research execution can be scaled horizontally by starting more than one `deep-research-worker` against the same Redis
queue and the same PostgreSQL database (`ADR_REDIS_URL`, `ADR_RQ_QUEUE`, `ADR_DATABASE_URL`). No new dependency or
service is required. `tests/unit/test_scale_multiworker.py` verifies that two burst workers drain one queue without
duplicate or lost jobs using fakeredis, and provides an opt-in real-service test gated on `ADR_TEST_REDIS_URL` and
`ADR_TEST_DATABASE_URL` (ADR 022: real PostgreSQL, isolated schemas).

Honest constraints, validated rather than assumed:
- PostgreSQL is **single-writer** here: concurrent checkpoints are serialized by row locks and a bounded pool
  (`docs/ARCHITECTURE.md`). No read replica, partitioning or automatic failover is provided by this project; those
  remain deployment/operator responsibilities.
- PostgreSQL is the authoritative session store, **not** a distributed job queue or cache. The API read cache is
  process-local with TTL + `saved_at` token validation (P3-05), so workers may briefly observe their own copy.
- Approval-mode runs need step-by-step approvals and therefore always run in-process; they cannot be distributed.
- Workers read API keys from their own environment/secret store, never from Redis. Mandatory validation stays
  offline and $0; the real topology test is skipped unless service URLs are explicitly supplied.

## 2. Postgres session storage

Set `ADR_DATABASE_URL` to a PostgreSQL URL (`postgres://`, `postgresql://` or `postgresql+psycopg://`; an
`asyncpg` URL is normalized to the synchronous psycopg driver). The repository uses SQLAlchemy + psycopg,
row-level locks and a configurable pool. Missing or non-PostgreSQL configuration fails at startup — there is
no fallback. Pool/timeouts: `ADR_DB_POOL_SIZE`, `ADR_DB_MAX_OVERFLOW`, `ADR_DB_POOL_TIMEOUT_SECONDS`,
`ADR_DB_POOL_RECYCLE_SECONDS`, `ADR_DB_CONNECT_TIMEOUT_SECONDS`.

Schema setup is version-controlled and forward-only in `persistence/migrations.py`; it never drops data or
downgrades. Move data between PostgreSQL databases with:

```bash
deep-research-migrate copy --from env --to postgresql://user:password@host:5432/other_db
deep-research-migrate export --from env --out sessions.jsonl
deep-research-migrate import --in sessions.jsonl --to env
```

The assistant store (logical id `data/assistant.db`: chat, notes, reminders, shares) is PostgreSQL-backed, using the same `ADR_DATABASE_URL`.

**pgvector image.** The compose Postgres is `pgvector/pgvector:0.8.7-pg16-bookworm`: the official PostgreSQL
16.15 build plus the `vector` extension, so the existing PG16 `postgres-data` volume opens as-is (same major,
same minor). It replaced `postgres:16.15-alpine`; Alpine (musl) and Debian (glibc) sort non-ASCII text
differently, so after the first start on an existing volume rebuild text indexes once (safe and quick at this
size):

```bash
docker compose exec postgres psql -U adr -d adr -c "REINDEX DATABASE adr" -c "ALTER DATABASE adr REFRESH COLLATION VERSION"
```

RAG creates the extension itself (`CREATE EXTENSION IF NOT EXISTS vector`) on first use; see section 8.

## 3. Artifact storage

Saving a copy of an export (dashboard **Save copy**, or `POST /control/runs/{id}/artifacts?format=pdf`) writes
to `runs/<run_id>/<file>` in the MinIO/S3 bucket when `ADR_S3_BUCKET` is set (path-style addressing,
`ADR_S3_ENDPOINT` for MinIO, `ADR_S3_PREFIX` default `adr`), otherwise to `ADR_ARTIFACTS_DIR`
(default `data/artifacts`). Nothing is written unless you ask for it. `GET /control/artifacts?run_id=` lists
saved copies; `GET /control/artifacts/{key}` downloads one.

## 4. Tracing

`ADR_OTEL_EXPORTER=console` prints spans to stdout; `otlp` sends them over OTLP/HTTP to
`ADR_OTEL_ENDPOINT` (the compose collector prints them; point it at Jaeger for a UI). Spans:

* `adr.run` – mode, agentic flag, objective length (not the text), attachment kinds, status, iterations
* `adr.agent` – planning, research, analysis, evaluation, reporting (+ task tool/section for research)
* `adr.tool` – tool name, parameter **names** only, success

No objective text, prompts, parameter values, keys or tokens are put in spans; attributes go through a
redactor that drops sensitive keys and strips URL credentials, tokens and key-like strings. Exceptions are
recorded by type only.

## 5. A/B experiments

```dotenv
ADR_AB_CONFIG={"name":"planner-style","variants":[{"name":"control"},{"name":"broad","overrides":{"agent_plan_style":"broad","agent_max_plan_tasks":5}}]}
```

(or a path to a JSON file). Each control-API run is assigned a variant from `sha256(experiment:run_id)`, so the
same run always gets the same variant, also on a queue worker. Overrides are limited to research settings
(`agent_plan_style` default/broad/focused, `agent_max_plan_tasks`, `agent_tool_steps`, `agent_mode`,
`max_research_iterations`, `live_max_search_results`, `live_max_fetch_pages`, `openrouter_model`) and are
validated; keys can never be overridden. The run log and the result's `experiment` field record the variant.
Compare variants with the existing evaluation suite on saved run JSON files:

```bash
deep-research-eval data/dashboard_runs/*.json --by-variant
```

## 6. Knowledge graph

**Knowledge Base → Graph** builds a graph from every finished report: report → claim (`makes`), claim →
source (`supported_by`), report → source (`cites`), source → site domain (`hosted_on`). Claims are merged
across runs by normalized text and sources by URL (credentials, query tokens and fragments removed). It is
rendered with Graphviz in the browser; `networkx` (graph extra) is used for analysis when installed. With
`ADR_NEO4J_URI` (+ `ADR_NEO4J_USER`, `ADR_NEO4J_PASSWORD`) a **Sync graph to Neo4j** button MERGEs the
graph as `:AdrNode` nodes and `:REL` relationships (idempotent).

## 7. Chrome extension

See [extensions/agentic-deep-research-chrome/README.md](../extensions/agentic-deep-research-chrome/README.md). It sends the current page or
selection to the local control API as a new research (`POST /control/runs`) or as a source
(`POST /control/clips`, shown under **Sources → Clipped from browser**). Host permissions are limited to
`127.0.0.1`/`localhost`, the token lives only in `chrome.storage.local` and is never logged, and the clip
endpoints also refuse non-loopback clients.

## 8. Report RAG (hybrid retrieval)

Off by default. `ADR_RAG_ENABLED=true` makes the report follow-up chat and the Knowledge Base memory search
use hybrid retrieval: Okapi BM25 over chunk text plus vector similarity, fused with reciprocal rank fusion
(RRF, k = 60). Answers keep the report's `[n]` citations, and a question is answered only when a cited chunk
is close enough (`ADR_RAG_MIN_SIMILARITY`) or shares enough terms with it; otherwise the chat refuses.

| Variable | Default | Meaning |
|---|---|---|
| `ADR_RAG_ENABLED` | `false` | turn RAG on (off = the original word-overlap retrieval) |
| `ADR_RAG_EMBEDDINGS` | `local` | `local` (sentence-transformers) or `api` (OpenAI-compatible `/embeddings`) |
| `ADR_RAG_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | local model (free, runs on CPU) |
| `ADR_RAG_API_BASE` | `https://openrouter.ai/api/v1` | API endpoint; `http://localhost:11434/v1` for Ollama |
| `ADR_RAG_API_MODEL` | `nvidia/nemotron-3-embed-1b:free` | must end in `:free` unless the endpoint is on localhost |
| `ADR_RAG_API_KEY` | (OpenRouter key) | defaults to `DEEP_RESEARCH_OPENROUTER_API_KEY` for openrouter.ai |
| `ADR_RAG_INDEX` | `auto` | `auto` = pgvector when `ADR_DATABASE_URL` is set and the extension exists, else local; `local`; `pgvector` |
| `ADR_RAG_INDEX_DIR` | `data/rag` | local store (one `chunks.jsonl` per embedding model) |
| `ADR_RAG_CHUNK_WORDS` / `ADR_RAG_OVERLAP_WORDS` | `120` / `30` | chunk window and carried-over context |
| `ADR_RAG_TOP_K` | `6` | chunks retrieved per question |
| `ADR_RAG_MIN_SIMILARITY` | `0.35` | cosine needed to treat a chunk as supporting |

Install `pip install -e ".[rag]"` (sentence-transformers, faiss-cpu, numpy); add `postgres` for pgvector.
Without the embeddings dependencies (or with a non-free API model, or no key) everything falls back to word
overlap and the Knowledge Base shows why.

**Chunking.** Report body: split at headings (the Sources/References list is dropped), then sentences are
packed into windows of at most `CHUNK_WORDS` words (a hard cap: text without sentence breaks, e.g. lowercase or
Telugu, is cut into overlapping word windows), carrying whole trailing sentences up to `OVERLAP_WORDS` into the next one.
Each claim is one chunk; each citation's title + excerpt is windowed the same way and tagged with its number.
Only citation numbers present in the report are kept. A report is re-embedded only when its content, claims
or citations change (hash).

**Index schema.** pgvector table `adr_rag_chunks(model, chunk_id, run_id, kind, ord, text, citations JSON,
title, section, doc_hash, embedding vector, created_at)`, primary key `(model, chunk_id)`, index
`(model, run_id)`, plus `adr_rag_docs(model, run_id, doc_hash, chunks, updated_at)` so reports with no chunks are
remembered too; exact cosine search with `<=>`. The local store keeps the same per-report hashes in `docs.json`. The local store uses FAISS `IndexFlatIP` when installed,
else numpy, over unit vectors.

**Backfill** existing reports (saved under `dashboard_runs/`):

```bash
deep-research rag-backfill                      # or --runs-dir PATH, --force to re-embed everything
```

New reports are indexed the first time you ask about them or search the Knowledge Base.

## 9. Audio, video and YouTube analysis

Off by default. `ADR_MEDIA_ENABLED=true` plus `pip install -e ".[media]"` (faster-whisper, yt-dlp, PyAV)
turns on the `media_analyzer` tool. The dashboard, CLI (`--file talk.mp3`, `--file https://youtu.be/...`) and
API (`{"kind": "media", "data": "data:audio/...;base64,..." | "https://..."}`) accept audio/video files (up to
20 MB inline) and YouTube/Vimeo or direct media links. When it is off or a dependency is missing, the attachment
task fails with a message that names the missing piece and the install command; nothing is invented.

Pipeline:
1. **YouTube / links:** yt-dlp reads the metadata. With `ADR_MEDIA_PREFER_CAPTIONS=true` (default) manual
   subtitles are used first, then the original-language auto captions (never machine translations), parsed from
   json3/VTT with rolling duplicates removed. With no captions, yt-dlp downloads the audio (size cap
   `ADR_MEDIA_MAX_DOWNLOAD_MB`) and it is transcribed.
2. **Transcription:** `ADR_MEDIA_TRANSCRIBER=local` (default) runs faster-whisper (`ADR_MEDIA_WHISPER_MODEL`,
   default `base`; it decodes audio and video containers itself, ffmpeg not needed). `api` posts to an
   OpenAI-compatible `/audio/transcriptions` (`verbose_json`) at `ADR_MEDIA_API_BASE`; only localhost/`.local`
   servers (e.g. faster-whisper-server / speaches), or `:free` models on OpenRouter (`openrouter.ai`), are
   accepted. The `:free` suffix counts on no other host. With ffmpeg on PATH the
   audio is first reduced to 16 kHz mono MP3.
3. **Keyframes (video):** `ADR_MEDIA_KEYFRAMES` (default 6) evenly spaced frames are grabbed with
   ffmpeg/ffprobe, or PyAV when ffmpeg is missing, and captioned by the configured free vision model. Without a
   vision model the frames are skipped with a note. For YouTube this needs `ADR_MEDIA_YOUTUBE_FRAMES=true`
   (downloads a <=360p video).
4. **Evidence:** speech is grouped into `ADR_MEDIA_WINDOW_SECONDS` (default 60) windows, each frame caption
   is its own entry; every entry is labelled `mm:ss` (`h:mm:ss` past an hour). Sources are cited as
   `Title (attached video, at 01:15)`, YouTube citations deep-link with `&t=75s`, and the excerpts
   (`[01:15-02:10] ...`) go into the report, so report RAG (section 8) indexes them with their timestamps.

| Variable | Default | Meaning |
|---|---|---|
| `ADR_MEDIA_ENABLED` | `false` | master switch |
| `ADR_MEDIA_TRANSCRIBER` | `local` | `local` (faster-whisper) or `api` |
| `ADR_MEDIA_WHISPER_MODEL` | `base` | faster-whisper model name or local path |
| `ADR_MEDIA_WHISPER_DEVICE` | `auto` | `auto`, `cpu` or `cuda` |
| `ADR_MEDIA_WHISPER_COMPUTE_TYPE` | `int8` | CTranslate2 compute type (`int8`, `float16`, `int8_float16`, ...) |
| `ADR_MEDIA_LANGUAGE` | auto | ISO language for transcription and caption choice |
| `ADR_MEDIA_API_BASE` | `http://127.0.0.1:8000/v1` | OpenAI-compatible transcription server (local, or OpenRouter) |
| `ADR_MEDIA_API_MODEL` | `whisper-1` | model sent to that server; must end in `:free` on OpenRouter |
| `ADR_MEDIA_API_KEY` | none | optional bearer token for that server (never logged) |
| `ADR_MEDIA_PREFER_CAPTIONS` | `true` | YouTube captions before transcription |
| `ADR_MEDIA_KEYFRAMES` | `6` | frames per video (0 = none) |
| `ADR_MEDIA_YOUTUBE_FRAMES` | `false` | download low-res YouTube video for keyframes |
| `ADR_MEDIA_WINDOW_SECONDS` | `60` | transcript seconds per cited chunk |
| `ADR_MEDIA_MAX_DURATION_SECONDS` | `10800` | longer media is refused |
| `ADR_MEDIA_MAX_DOWNLOAD_MB` | `200` | yt-dlp download cap |
| `ADR_MEDIA_TIMEOUT_SECONDS` | `600` | transcription timeout (also each HTTP phase of the API call) |

Notes: PyAV is pinned `<16` because faster-whisper 1.2 calls `av.open(metadata_errors=...)`, which PyAV 16
removed. YouTube may answer "Sign in to confirm you're not a bot" from datacenter IPs; the error is shown as-is
(captions-only requests are lighter and usually still work). Links go through the same public-address SSRF check
as web pages, and so does every request yt-dlp makes (extractor pages, caption URLs from the video info, the
chosen media format URLs before download, and the final URL after redirects, checked before any body is read).
yt-dlp's native downloaders are forced so ffmpeg never fetches URLs. Known gap: an intermediate redirect hop is
requested before it can be inspected; its response body is never used.

**Timeouts.** On `ADR_MEDIA_TIMEOUT_SECONDS` the run fails with `transcription_timeout` and the worker is told
to stop: faster-whisper decodes lazily, so it stops at the next segment; the API transcriber stops before its
request, and an in-flight request is capped by the same httpx timeout per phase. Transcription runs on a
dedicated 2-thread pool, so stragglers never pile up as unbounded threads. Not interruptible: a faster-whisper
model load/download and the current segment, which finish in the background (still within the 2 threads).

## 10. GraphRAG (Neo4j)

The knowledge graph (section 6) now also has **entity** nodes (acronyms and capitalised multi-word names,
extracted without a model; claim → entity `mentions`) and claim → claim `contradicts` edges from the report's
contradiction check. Each report is one `report` node (= one run); every node keeps the list of runs it
appears in.

| Variable | Default | Meaning |
|---|---|---|
| `ADR_GRAPH_RAG` | `false` | expand the report chat's hybrid RAG hits through graph neighbours |
| `ADR_GRAPH_AUTO_SYNC` | `false` | MERGE each finished run into Neo4j (control API runs and queue workers) |
| `ADR_GRAPH_BACKEND` | `auto` | `auto` = Neo4j when configured and reachable, else local; `neo4j`; `local` |
| `ADR_GRAPH_WEIGHT` | `0.5` | neighbour score = weight × seed hit score × relation factor |
| `ADR_GRAPH_MAX_NEIGHBOURS` | `4` | neighbours added per question (0 = none) |
| `ADR_GRAPH_TIMEOUT_SECONDS` | `5` | Neo4j connect timeout before falling back |

**Sync.** `deep-research graph-sync [--runs-dir DIR]` MERGEs every saved run (`:AdrNode {id}` with a uniqueness
constraint, `:REL {type}` relationships). It is idempotent, and a node's `runs` list is unioned, so syncing one
run never removes another run from a shared claim or source. Each relationship carries its own `runs` list.
A sync **replaces** the synced runs' edges in one write transaction:
1. those runs are removed from every edge's list;
2. the current edges are MERGEd back with their runs;
3. edges whose list became empty are deleted (e.g. a contradiction or citation the run no longer has).

Edges of other runs keep their lists and are never deleted. With `ADR_GRAPH_AUTO_SYNC=true` each finished run
is synced as it completes (and before a graph query when the chat uses Neo4j). The dashboard button still works.

**Retrieval.** With `ADR_GRAPH_RAG=true` the chat takes the hybrid hits (RRF of BM25 and vectors, section 8) as
seeds: claim hits by their claim node, and every hit by the sources it cites. Neighbours are claims that
contradict a seed (factor 1.0), share a cited source (0.8) or mention the same entity (0.6). They are merged
into the ranking with `weight × seed score × factor` and shown as `graph:<relation>` passages. Only claims of the
**report being asked about** with at least one valid citation are added, so every `[n]` still points into that
report. A neighbour passes the evidence gate only if its seed did. The chat caption then says
`hybrid+graph retrieval` and `graph neo4j: +N` or `graph local: +N`.

**Fallback.** Without `ADR_NEO4J_URI`, without the `neo4j` package, or when Neo4j is unreachable or rejects the
login, the same neighbours are read from the local in-process graph built from the report. Any graph error
leaves the plain hybrid answer unchanged. Errors are logged and shown by exception type only, never with the
URI or the password.

Local Neo4j: `docker compose --profile graph up -d` (5.26 community; the neighbour query needs 5.23+). Without
Docker, the community tarball works too (it needs Java 21).

## 11. Per-run trace timeline

`ADR_TRACE_STORE=postgres|jsonl` (default `off`, `tracing` extra) adds a span processor that writes each
finished span of a run to a PostgreSQL `spans` table (logical id derived from `ADR_TRACE_DIR`, default `data/traces`), or one
`<run_id>.jsonl` per run. The control API passes its run id into the research run, so `adr.run`, `adr.agent`
and `adr.tool` spans (including ones in child tasks and threads) are tagged `adr.run_id`. Spans outside a run
are not stored. The store works on its own or together with `ADR_OTEL_EXPORTER=console|otlp`; with both, the
collector still gets every span.

The report page's **⏱ Trace** tab draws a waterfall: one bar per span, indented by parent, positioned and sized
by its share of the run, with its duration. Errors are shown in red with the exception type. The attributes are
in a table below. Attributes are redacted a second time when written (the same `safe_attributes` redactor as
the exporter), so keys, tokens and URL credentials never reach the store; exception messages are never stored.
Runs recorded by a queue worker show up when the worker shares the same `ADR_TRACE_DIR`. Span names and
error descriptions are redacted too. Failed and stopped runs (no report) show the same timeline on their report
page and at the bottom of the live run view.

**Retention.** Whole runs are pruned when tracing starts and then, at most every
`ADR_TRACE_PRUNE_INTERVAL_SECONDS` (default `3600`, 0 = startup only), on the next write:

| Variable | Default | Meaning |
|---|---|---|
| `ADR_TRACE_MAX_AGE_DAYS` | `14` | drop runs whose last span ended longer ago (0 = no age limit) |
| `ADR_TRACE_MAX_RUNS` | `500` | keep only the newest N runs (0 = no limit) |
| `ADR_TRACE_PRUNE_INTERVAL_SECONDS` | `3600` | how often to re-check while running |

PostgreSQL rows of pruned runs are deleted. In JSONL mode, a run's age is its file's modification time, and the
`<run>.jsonl` file is removed. Other files in the folder are never touched.

## Testing

All features are unit-tested with fakes (fakeredis, an in-memory S3 fake, an in-memory span exporter,
a fake Neo4j driver, node tests for the extension). Persistence integration tests use a real PostgreSQL
instance via `ADR_TEST_DATABASE_URL`; no file-backed or in-memory database substitutes are used. Tests against real services are
skipped unless you point them at one:

```bash
ADR_TEST_REDIS_URL=redis://localhost:6379/15 \
ADR_TEST_DATABASE_URL=postgresql://adr:<local-password>@localhost:5433/adr \
ADR_TEST_S3_BUCKET=adr-test ADR_TEST_S3_ENDPOINT=http://localhost:9000 \
ADR_TEST_S3_ACCESS_KEY=adr-local ADR_TEST_S3_SECRET_KEY=<local-password> \
ADR_TEST_NEO4J_URI=bolt://localhost:7687 ADR_TEST_NEO4J_PASSWORD=<local-password> \
pytest tests/unit/test_scale_*.py tests/unit/test_rag.py   # test_rag's pgvector test needs the extension
```
