<div align="center">

# 🔬 Agentic Deep Research

**An agentic research engine that plans, searches, reads PDFs, images, audio and video, writes cited reports, checks its own work, and learns from every run. It uses free models only.**

[![CI](https://img.shields.io/github/actions/workflow/status/LeelaissakAttota/agentic-deep-research/quality.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=CI)](https://github.com/LeelaissakAttota/agentic-deep-research/actions/workflows/quality.yml)
![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-3776AB?style=for-the-badge&logo=python&logoColor=white)
[![Release](https://img.shields.io/badge/Release-v1.3.0-8A2BE2?style=for-the-badge&logo=github)](https://github.com/LeelaissakAttota/agentic-deep-research/releases/tag/v1.3.0)
![Tests](https://img.shields.io/badge/Tests-2660%20passing-2EA44F?style=for-the-badge&logo=pytest&logoColor=white)
![P5–P8](https://img.shields.io/badge/P5--P8-28%2F28%20tasks-1F883D?style=for-the-badge&logo=checkmarx&logoColor=white)
[![License MIT](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](LICENSE)
![Cost](https://img.shields.io/badge/Cost%20to%20run%20tests-%240-success?style=for-the-badge)

[🏗️ Architecture](docs/ARCHITECTURE.md) · [🌐 Live mode](docs/LIVE_MODE.md) · [🎛️ Control API](docs/CONTROL_API.md) · [🎬 Demo guide](docs/DEMO.md) · [🎤 Interview guide](docs/INTERVIEW_GUIDE.md) · [📄 Resume entry](docs/RESUME_PROJECT_ENTRY.md) · [🪟 Windows setup](docs/SETUP_WINDOWS.md) · [📈 Scaling](docs/SCALE.md) · [🐙 GitHub-ready post & skills](docs/GITHUB_REPO_POST.md) · [🔐 Security model](docs/SECURITY_MODEL.md) · [🗺️ Roadmap → code](docs/ROADMAP_TO_CODE.md) · [⚙️ Automation](docs/AUTOMATION.md) · [📊 Load smoke](docs/benchmarks/LOAD_SMOKE.md)

</div>

---

You give it a research question, and optionally PDFs, documents, images, web pages, audio or video. It plans the research, runs the right tools, collects evidence, writes a Markdown report with numbered `[n]` citations, and then judges whether the report is good enough. If it is not, it replans and goes again, within strict budgets. After every run it reflects, stores a few validated lessons, and uses them on the next similar question. Offline mode needs no keys and makes no external network/LLM calls (a local PostgreSQL connection is still required); live mode uses free OpenRouter models and free search sources.

This is a GitHub-only portfolio project for developers who want to see an agentic research pipeline end to end: bounded planning, tool use, cited reports, retrieval, supervised control and repeatable local verification. Start with the highlights and the five-minute quickstart below; the rest of this README and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) hold the detailed evidence.

## ✨ Highlights

- **PostgreSQL + pgvector** — the sole authoritative session, checkpoint and retrieval store, with exact vector search and tenant-scoped RAG chunks (`src/deep_research/persistence/`, `src/deep_research/rag/pg_store.py`).
- **Tenant RLS + RBAC** — restricted `adr_app` runtime role, route-level permissions and generic 403s; see [docs/SECURITY_MODEL.md](docs/SECURITY_MODEL.md).
- **Hybrid retrieval with measured numbers** — BM25, vector and RRF fusion evaluated offline against a graded fixture; GraphRAG tied hybrid and stays opt-in. See [docs/benchmarks/RETRIEVAL_EVAL.md](docs/benchmarks/RETRIEVAL_EVAL.md).
- **OpenAPI contract** — committed schemas for both the research and control apps; route or schema changes fail CI until regenerated. See [docs/api/](docs/api/).
- **Failure-recovery tests** — recovery and audit-write rate-limit coverage in [tests/integration/test_failure_recovery.py](tests/integration/test_failure_recovery.py) and [tests/unit/test_audit_rate_limit.py](tests/unit/test_audit_rate_limit.py).
- **Local health monitor** — loopback `GET /health` and `/ready` checks with JSONL output for an OS scheduler; see [docs/AUTOMATION.md](docs/AUTOMATION.md).
- **Load smoke** — real local loopback GET numbers, not a capacity claim; see [docs/benchmarks/LOAD_SMOKE.md](docs/benchmarks/LOAD_SMOKE.md).

## 🏗️ Architecture

```mermaid
flowchart LR
    Client["FastAPI / CLI / Dashboard"] --> API["API: src/deep_research/api/main.py"]
    API --> Pipeline["Research pipeline: orchestrator + agents"]
    Pipeline --> Retrieval["Retrieval: BM25 + vector -> hybrid RRF"]
    Retrieval --> DB[("PostgreSQL + pgvector")]
    Pipeline --> DB
    Control["Control API: src/deep_research/control/api.py"] --> DB
    Scheduler["scripts/scheduled_research.py"] --> API
    Monitor["scripts/monitor_health.py"] --> API
```

Every box maps to source that exists in this repository: the API (`src/deep_research/api/main.py`), orchestrator (`src/deep_research/core/orchestration/master_research_orchestrator.py`), retrieval (`src/deep_research/rag/`), PostgreSQL layer (`src/deep_research/persistence/`, `src/deep_research/rag/pg_store.py`), control API (`src/deep_research/control/api.py`), scheduler (`scripts/scheduled_research.py`) and monitor (`scripts/monitor_health.py`).

## ⏱️ Quickstart (5 minutes)

Prerequisites: Python 3.11–3.13, `uv`, and Docker with Compose. Offline mode needs no API keys; the placeholder values below are generated locally and never committed.

```bash
git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
cd agentic-deep-research
uv sync --frozen --extra test

# Start PostgreSQL only, then migrate as owner (set a local placeholder first)
# PowerShell: $env:ADR_PG_PASSWORD = "<owner-password>"
# POSIX:      export ADR_PG_PASSWORD="<owner-password>"
docker compose --profile demo up -d postgres
docker compose --profile demo run --rm migrate

uv run pytest -q          # no network/paid calls; DB-backed tests need PostgreSQL (ADR_TEST_DATABASE_URL) and skip without it
uv run deep-research-demo # one offline research run, JSON output (PostgreSQL still required)
```

The full Docker demo (restricted `adr_app` role, seed and role check) is in [docs/DEMO.md](docs/DEMO.md).

## Installation — FV-16 Self-Hosted Profile

### Prerequisites

- Python 3.11–3.13 with `uv`
- Docker Engine 24+ with Compose v2
- PostgreSQL 16 + pgvector 0.8.7 (pinned digest in compose files)

### Install

```bash
git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
cd agentic-deep-research

# Core extras for research, CLI and control API
uv sync --frozen --extra test

# Local environment (never commit .env)
cp .env.example .env
# Edit .env: set ADR_PG_PASSWORD, ADR_DATABASE_URL and DEEP_RESEARCH_CONTROL_TOKEN (16+ chars)

# Self-hosted Docker profile (ports 5441 / 8011, loopback only).
# The installer creates .env.selfhost with placeholder values (never committed):
#   Linux/WSL/macOS: bash scripts/install/install-local.sh
#   Windows PS:      .\scripts\install\install-local.ps1
# Edit .env.selfhost: replace the <generate-*> placeholders for ADR_PG_PASSWORD,
# ADR_DATABASE_URL and DEEP_RESEARCH_CONTROL_TOKEN (16+ chars). The installer writes
# an owner URL with ADR_DB_REQUIRE_RESTRICTED_ROLE=1; see the role caveat below.

# Start PostgreSQL + API (migrate service runs Alembic once)
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost up -d --build

# Health checks
curl -s http://127.0.0.1:8011/health   # API
docker compose -p adr-fv16 -f docker-compose.selfhost.yml --env-file .env.selfhost exec postgres pg_isready -U adr -d adr_selfhost  # DB

# One offline research run
curl -s http://127.0.0.1:8011/research \
  -H "Authorization: Bearer <control-token>" -H "Content-Type: application/json" \
  -d '{"objective":"Local self-hosted smoke test"}'
```

The installer's default owner `ADR_DATABASE_URL` with `ADR_DB_REQUIRE_RESTRICTED_ROLE=1` fails closed on session writes. For the verified local smoke path set `ADR_DB_REQUIRE_RESTRICTED_ROLE=0`; the restricted `adr_app` + tenant-bound-token path is unverified — see [docs/deployment/SELF_HOSTED_DEPLOYMENT.md](docs/deployment/SELF_HOSTED_DEPLOYMENT.md). Replace `<control-token>` with the value from `.env.selfhost`. See [docs/deployment/INSTALLATION_GUIDE.md](docs/deployment/INSTALLATION_GUIDE.md) for VPS, backup/restore and rollback steps.

## 🧠 Skills demonstrated

This repository is a portfolio piece as well as a product. It demonstrates: **agentic architecture** (bounded 9-state workflow, deterministic fallbacks), **tool use** (registry-gated multimodal readers), **RAG & evidence** (hybrid retrieval, claim chunks, citation validation), **reliability** (budgets, retries, cancellation, cache coherence), **product engineering** (FastAPI, scoped tokens, dashboard, Docker/CI), **data engineering** (PostgreSQL sessions, checkpoints, logical restore + opt-in PITR helper, with live replay verified on a disposable instance) and **security** (SSRF guard, redaction, free-model guard, non-root image). The full GitHub-ready description, topics, FAQ and launch post are in [docs/GITHUB_REPO_POST.md](docs/GITHUB_REPO_POST.md). The repository is **public** (verified with `gh repo view`).

## 🎯 The problem it solves

"Deep research" assistants are easy to demo but hard to trust. They can loop without end, make up sources, leak keys into logs, or quietly run up a paid API bill. This project treats research as a bounded, auditable workflow:

- 🔗 every claim links back to evidence, and every piece of evidence links back to a source
- 🧱 every loop has a limit: research iterations, tool and model calls, tokens, time, and retries
- 🆓 every model call goes through a guard that allows only `:free` models
- 🧑‍⚖️ a human can supervise a run step by step and approve or reject each step before it runs

## 📸 See it working

| 🏠 Dashboard | 📝 Report view |
| --- | --- |
| ![Dashboard home with recent researches, sources and capabilities](docs/images/dashboard.png) | ![A finished report with claims, citations and charts](docs/images/dashboard-report.png) |
| Recent runs, sources, capabilities and quick actions. | Report, claims linked to evidence, verification and exports. |

| ➕ New research | 📡 Live run |
| --- | --- |
| ![New research form with question, uploads, URL and step-by-step approval](docs/images/new-research.png) | ![Live run view with pipeline stages and report preview](docs/images/live-run.png) |
| Ask a question, upload files or link a page; optional step-by-step approval. | Every stage (plan → research → analyze → evaluate → report) with its status and the cited sources. |

| 📚 Knowledge base | 🧰 Tools & integration |
| --- | --- |
| ![Knowledge base with reports, claims, sources and fact checks](docs/images/knowledge-base.png) | ![Tools and integration page](docs/images/tools.png) |
| Reports, claims, sources, files, memory and the knowledge graph. | Every tool and optional backend with its real status. |

**🪞 Identity & Learning**

![Identity & Learning page: identity card, average score of completed runs without vs with lessons, run-score chart and learned lessons](docs/images/identity-learning.png)

The agent's fixed identity, the lessons it learned from earlier runs, and the score of completed runs without vs with those lessons (failed runs are listed but not averaged).

<details>
<summary>🔌 REST API screenshots (Swagger UI)</summary>

| Swagger UI | `POST /research` |
| --- | --- |
| ![Swagger UI with the research and monitoring endpoints](docs/images/swagger-ui.png) | ![A completed research run with report title, claims and evidence](docs/images/post-research.png) |

| `GET /research/{session_id}` | Validation (422) |
| --- | --- |
| ![Fetching a finished session](docs/images/get-research.png) | ![Empty objective rejected with 422](docs/images/validation-422.png) |

</details>

## ✨ Features

| | Feature | What it does |
| --- | --- | --- |
| 🤖 | **Agent pipeline** | Five agents (planning, research, analysis, evaluation, report) coordinated by an explicit state machine. The evaluator returns COMPLETE, CONTINUE or FAILED plus the gaps it found; CONTINUE triggers a bounded replan. |
| 🛟 | **LLM agents with deterministic fallback** | `LlmPlanningAgent` and `LlmEvaluationAgent` strictly validate the model's JSON. On a rate limit, timeout, invalid JSON or schema error, the deterministic agent makes that one decision and the decision log records it. |
| 🌐 | **Live research on free sources** | Search with automatic fallback (optional Tavily, DuckDuckGo HTML and Lite, Wikipedia, DuckDuckGo Instant Answer). Pages are fetched with SSRF and size protection. |
| 🎓 | **Public research sources (keyless)** | arXiv / Semantic Scholar / OpenAlex papers, YouTube transcripts, Reddit, Hacker News, Stack Exchange, Bluesky and Wikimedia Commons images, routed by the planner with web-search fallback. |
| 🖼️ | **Multimodal inputs** | PDF, DOCX, PPTX, TXT and Markdown (zip-bomb and XML-entity safe, page/slide citations), local OCR with RapidOCR, image description with a free vision model, web page URLs, and optional audio/video/YouTube analysis cited by `mm:ss`. |
| 🧠 | **RAG & GraphRAG** | Optional hybrid BM25 + vector retrieval (local FAISS/numpy or pgvector) for report chat and the knowledge base; GraphRAG expands hits through contradicting, shared-source and shared-entity claims, with optional Neo4j. |
| 🪞 | **Identity & Learning** | A fixed, human-owned identity plus self-improvement: every run is scored, reflected on, and turned into validated lessons that steer the next runs. |
| 🆓 | **Automatic free-model selection** | Reads the OpenRouter catalog, keeps only `:free` models, probes candidates and caches the fastest; `FreeModelGuard` rejects any model that is not free. |
| ✅ | **Trust signals** | Heuristic source credibility and per-statement confidence (heuristics, not fact checks). |
| 📤 | **Exports & CLI** | PDF, DOCX, PPTX, JSON, Markdown or self-contained HTML; a `deep-research` CLI runs one question end to end. |
| 💬 | **Assistant features** | Grounded follow-up chat on a report, a user profile the planner applies, notes and reminders, revocable read-only share links. |
| 🎛️ | **Supervised control** | Token-protected local API to start, pause, resume and stop runs and approve, reject or retry steps, with an audit log. |
| 📊 | **Dashboard** | Streamlit UI: Dashboard, New Research, My Researches, Knowledge Base, Sources, Tools & Integration, Identity & Learning, Settings. |
| 📈 | **Optional scale backends** | RQ on Redis, Postgres sessions, MinIO/S3 artifacts, OpenTelemetry tracing, A/B experiments, a knowledge graph with Neo4j sync, and a Chrome MV3 extension. All off by default. |
| 🔒 | **Safe operations** | Secret redaction in logs, 422 responses that never echo input, transactional PostgreSQL persistence and recovery, retries, timeouts, budgets and an emergency stop. |

## 🛠️ Tech & skills used

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?style=flat-square&logo=pydantic&logoColor=white)
![Agents](https://img.shields.io/badge/Multi--agent%20state%20machine-custom-6E40C9?style=flat-square)
![OpenRouter](https://img.shields.io/badge/OpenRouter-free%20models-6566F1?style=flat-square)
![RAG](https://img.shields.io/badge/RAG-BM25%20%2B%20vectors-F59E0B?style=flat-square)
![GraphRAG](https://img.shields.io/badge/GraphRAG-knowledge%20graph-10B981?style=flat-square)
![Neo4j](https://img.shields.io/badge/Neo4j-4581C3?style=flat-square&logo=neo4j&logoColor=white)
![FAISS](https://img.shields.io/badge/FAISS-0467DF?style=flat-square&logo=meta&logoColor=white)
![ChromaDB](https://img.shields.io/badge/ChromaDB-FF6F00?style=flat-square)
![sentence-transformers](https://img.shields.io/badge/sentence--transformers-FFD21E?style=flat-square&logo=huggingface&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis%20%2B%20RQ-DC382D?style=flat-square&logo=redis&logoColor=white)
![MinIO](https://img.shields.io/badge/MinIO%20%2F%20S3-C72E49?style=flat-square&logo=minio&logoColor=white)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-000000?style=flat-square&logo=opentelemetry&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)
![faster-whisper](https://img.shields.io/badge/faster--whisper-speech%20to%20text-74AA9C?style=flat-square)
![yt-dlp](https://img.shields.io/badge/yt--dlp-FF0000?style=flat-square&logo=youtube&logoColor=white)
![RapidOCR](https://img.shields.io/badge/RapidOCR-OCR-555555?style=flat-square)
![pytest](https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)
![Ruff](https://img.shields.io/badge/Ruff-D7FF64?style=flat-square&logo=ruff&logoColor=black)
![mypy](https://img.shields.io/badge/mypy-strict-2A6DB2?style=flat-square)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?style=flat-square&logo=githubactions&logoColor=white)

**Skills shown:** agentic system design, multi-agent orchestration with bounded loops, LLM output validation with deterministic fallback, retrieval-augmented generation and GraphRAG, multimodal ingestion (documents, OCR, vision, speech, video), self-improvement through reflection, API design and input hardening, observability and tracing, secure secret handling, and test-driven development with CI.

## ⚙️ How it works

```mermaid
flowchart TD
    Client["🧑 Client / Dashboard / CLI"] --> API["FastAPI + control API"]
    API --> Orch["🎯 Research orchestrator (state machine)"]
    Learn["🪞 Lessons + tool stats (learning.db)"] -. "top-k lessons" .-> Plan
    Orch --> Plan["🗺️ Planning agent (LLM + deterministic fallback)"]
    Orch --> Research["🔎 Research agent"]
    Research --> Tools["🧰 Tools: web, papers, YouTube, PDF/DOCX/PPTX, OCR, image, audio/video"]
    Tools --> Evidence["📎 Evidence + sources (provenance)"]
    Orch --> Analysis["🧠 Analysis agent: claims linked to evidence"]
    Analysis -. "optional" .-> RAG["RAG: BM25 + vector + KG, tenant-scoped pgvector (GraphRAG: Neo4j)"]
    Orch --> Eval["⚖️ Evaluation agent: COMPLETE / CONTINUE / FAILED + gaps"]
    Eval -- "CONTINUE (bounded)" --> Plan
    Orch --> Report["📝 Report agent: Markdown + [n] citations"]
    Report --> Reflect["🔁 Reflection: score run, write lessons"]
    Reflect --> Learn
    Orch -. "optional step gate" .-> Control["🎛️ Control API: approve / reject / audit (file or PostgreSQL)"]
    Plan & Analysis & Eval --> Guard["🆓 Free-model guard + OpenRouter router"]
    Orch --> Harness["⏱️ Harness: budgets, retries, timeouts"]
    Harness --> Ledger["💰 Token ledger: per-agent tokens, cost estimate, run budget"]
    Report -. "LLM mode" .-> CiteGuard["🔒 Citation guard: keep only cited, relevant sentences"]
    Orch --> Store["💾 PostgreSQL session store"]
```

**Step by step**

1. 🗺️ **Plan:** the planning agent splits the question into research tasks, using your profile and the most relevant lessons from earlier runs.
2. 🔎 **Research:** the research agent runs the right tools (independent tasks run concurrently) and collects evidence with full provenance; attachments are cited first.
3. 🧠 **Analyze:** the analysis agent turns evidence into claims, each linked to its evidence IDs.
4. ⚖️ **Evaluate:** the evaluation agent returns COMPLETE, CONTINUE (with gaps, triggering a bounded replan) or FAILED.
5. 📝 **Report:** the report agent writes Markdown with `[n]` citations, source credibility and claim confidence; if the time budget is nearly used up, it reports from the evidence already gathered.
6. 🔁 **Reflect & learn:** the run is scored 0–100 and turned into 1–3 validated lessons that steer the next similar run.

Research iterations, tool retries, model fallback and recovery are separate loops, each with its own limit. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DECISIONS.md](docs/DECISIONS.md).

### ⚖️ Design decisions and tradeoffs

| Decision | Why it helps | Tradeoff |
| --- | --- | --- |
| Free models only, enforced by a guard | Mistakes can never cost money | Free models are slower and rate-limited, so fallback is required |
| Deterministic fallback for every LLM decision | A run always finishes, even when the model fails | Fallback decisions are simpler than LLM ones |
| Hard limits on every loop | No endless loops or surprise bills | Very broad questions may hit the limits |
| Attachments cited before web results | The user's own documents come first | Weak attachments can crowd out better web sources |
| Offline deterministic test suite | Fast, free and reproducible CI | Live behaviour is checked with opt-in live tests, not in CI |

## 🚀 Quick start

> 🪟 **Windows:** see [docs/SETUP_WINDOWS.md](docs/SETUP_WINDOWS.md) for a PowerShell step-by-step guide.

```bash
git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
cd agentic-deep-research
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e ".[test,dashboard]"   # add ,export,ocr for report exports and local OCR
cp .env.example .env          # optional; offline mode needs no keys

# Research submissions require PostgreSQL and a locally generated bearer token (16+ chars).
export ADR_DATABASE_URL="postgresql://adr:***@127.0.0.1:5433/adr_demo"
export DEEP_RESEARCH_CONTROL_TOKEN="<locally-generated-token-16-plus-chars>"
export DEEP_RESEARCH_DISABLE_DOTENV=1   # never let a local .env switch to live mode

deep-research-demo            # offline, deterministic demo (JSON output)
uvicorn deep_research.api.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000/docs
curl -X POST http://127.0.0.1:8000/research \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $DEEP_RESEARCH_CONTROL_TOKEN" \
  -d @examples/sample_request.json

# Dashboard: control API on :8711 + Streamlit UI on :8502 (Windows: scripts\start-dashboard.ps1)
scripts/start-dashboard.sh    # then open http://127.0.0.1:8502
```

### Alembic on Windows (PowerShell)

Alembic does **not** read `.env`; it only reads `ADR_DATABASE_URL` from the process environment. In PowerShell, load that one value first (never print it or commit it), then run Alembic:

```powershell
$env:ADR_DATABASE_URL = ((Get-Content .env | Where-Object { $_ -like 'ADR_DATABASE_URL=*' }) -replace '^ADR_DATABASE_URL=','').Trim()
alembic current
alembic upgrade head
```

If revision `0002` was stamped without pgvector installed, run `alembic downgrade 0001_baseline` and then `alembic upgrade head`. See [docs/MIGRATIONS.md](docs/MIGRATIONS.md).

### Offline is a labelled demo; live is real research

`DEEP_RESEARCH_RESEARCH_MODE=offline` is the **safe default** (Dockerfile, compose, `.env.example`, Render). It is a *synthetic demo*, not research: the only web/document tools are `demo_web_search` and `demo_document_reader` in `deep_research/demo/`, which return `example.com` placeholders and never touch the network. Reports therefore carry `synthetic: true`, `research_mode: "offline"`, start with **DEMO – synthetic data, not real research**, show claims with confidence 0, and mark coverage questions `not answered (demo)`. The API response repeats `synthetic`, `research_mode` and the resolved `agent_mode` at top level.

Before this fix an offline report began:

```markdown
Research Report: ...
Analysis completed. Found 4 claims ...
```

Now it begins:

```markdown
**DEMO – synthetic data, not real research**

Research Report: ...
DEMO ANALYSIS (synthetic, confidence 0): ...
```

`DEEP_RESEARCH_RESEARCH_MODE=live` uses real search/fetch and never registers or calls the demo tools. `agent_mode` (auto/llm/deterministic) controls only LLM decision-making on live runs; the API reports the resolved mode (`llm_with_fallback` or `deterministic`) rather than a hard-coded label. Run the real-web interview demo with:

```bash
docker compose --profile demo-live up --build api-demo-live   # http://127.0.0.1:8001
```

That profile is opt-in and pins `DEEP_RESEARCH_RESEARCH_MODE=live`; tests/CI and the plain `api` service stay offline. The Streamlit dashboard's Interview / Demo Mode locks risky controls but **does not force offline** — the header always shows the active research mode and report views repeat the synthetic banner.

### 🌐 Live mode (free)

```bash
export DEEP_RESEARCH_RESEARCH_MODE=live
export DEEP_RESEARCH_OPENROUTER_API_KEY=...      # free OpenRouter key; models are chosen automatically
uvicorn deep_research.api.main:app --port 8000
```

Without an OpenRouter key, live mode still returns real search evidence, with a snippet summary in place of the synthesis. Full details, including model selection, the search chain, PDF and image limits, and report sections, are in [docs/LIVE_MODE.md](docs/LIVE_MODE.md).

### Claim verification (on by default)

Every cited claim in a finished report is checked against the text of the sources it cites; the result is stored in `report["verification"]` and shown in the *Claim verification* section and the dashboard. Verification is **on by default and fail-closed**: if the judge errors, times out, returns an invalid verdict, or its call budget/cap is exhausted, the claim is marked `unverified` (`verified: false`) and is never displayed as verified. Set `DEEP_RESEARCH_CLAIM_VERIFICATION_ENABLED=false` for the legacy advisory fallback (an offline heuristic verdict is then kept). This switch does **not** enable any network call; the separate, opt-in `DEEP_RESEARCH_LIVE_CITATION_VERIFICATION=true` only re-fetches cited URLs advisory-ly.

### Attachments

`POST /research` accepts up to 5 attachments, each `{"kind": "pdf" | "image" | "document" | "url", "data": "...", "name": "optional"}`. For files, `data` is `data:<mime>;base64,...` (`document` covers DOCX, PPTX, TXT and Markdown). For `url`, `data` is a public `http(s)` page link; it is read in live mode only, through the same SSRF guard as web fetches (private and loopback addresses and redirects to them are refused). Images and scanned PDFs are OCR'd locally when `pip install -e ".[ocr]"` is installed (`DEEP_RESEARCH_OCR=off` disables it). Ready-made requests with a fictional PDF and chart are in [examples/demo-data](examples/demo-data/README.md).

### 💻 Command line

```bash
pip install -e ".[export]"                  # fpdf2, python-docx, python-pptx for --export pdf|docx|pptx
deep-research run "How do SMRs compare on cost?" --mode live \
    --file notes.docx --file https://www.energy.gov/ne/benefits-small-modular-reactors-smrs \
    --export pdf --export json --out reports/
```

`--file` takes a PDF, image, DOCX, PPTX, TXT/MD path or a web page URL (repeatable, max 5). `--mode` is `offline` (no external network calls; a local PostgreSQL connection is required) or `live`. The Markdown report goes to stdout (or the full result with `--json`); status goes to stderr; the exit code is 0 only for a completed run.

### Exports

Finished runs export as `pdf`, `docx`, `pptx`, `json`, `md` or `html` (self-contained, inline CSS, no scripts): from the report page in the dashboard, with `GET /control/runs/{id}/export?format=pdf` on the control API, or with `deep-research run ... --export pdf`. Exports include the report body and tables, numbered sources with credibility, and claim confidence. A missing optional library returns 501 with the pip command.

### Supervised control

```bash
export DEEP_RESEARCH_CONTROL_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')"
deep-research-control --port 8711     # binds to 127.0.0.1 only
```

See [docs/CONTROL_API.md](docs/CONTROL_API.md) for the endpoints, approval gates and key handling.

### Assistant: follow-up chat, profile, notes, reminders, sharing

On a report page in the dashboard: **Ask this report** (grounded Q&A with citations; unsupported questions are refused), **Notes & reminders**, and **Share** (HTML download, or a read-only link `http://127.0.0.1:8711/share/<id>?frag=1#token=...` that you can revoke). The share token travels in the URL **fragment**, not the query string, so it is never sent to a server or written to access logs; the legacy `?token=` form is still accepted for compatibility. **Settings → Profile & Preferences** sets saved topics, preferred/blocked sources, blocked domains and default depth (quick / standard / deep) for every new run; **Dashboard** lists upcoming reminders. Reminders are local only: nothing is emailed or pushed. Data lives in PostgreSQL (logical store id `data/assistant.db`, override with `DEEP_RESEARCH_ASSISTANT_DB`). Details: [docs/ASSISTANT.md](docs/ASSISTANT.md).

### 🧩 RAG chat, media, GraphRAG and run traces (all opt-in)

| Feature | Turn it on | What you get |
|---|---|---|
| Hybrid RAG chat | `ADR_RAG_ENABLED=true`, `rag` extra, `deep-research setup-rag` | BM25 + vector retrieval (local FAISS/numpy or pgvector) for "Ask this report" and the Knowledge Base, with `[n]` citations. One-command setup and prior-run context: [docs/RAG_SETUP.md](docs/RAG_SETUP.md) |
| Deeper RAG options | `ADR_RAG_RESEARCH_CONTEXT`, `ADR_RAG_AUTO_INDEX`, `ADR_RAG_BACKFILL_ON_START`, `ADR_RAG_MAX_CONTEXT_CHARS`, `ADR_MCP_ENABLED`, `ADR_MCP_WRITE` | Prior-run advisory context, auto-indexing, startup backfill, bounded context size, and the opt-in read-only MCP server (`deep-research-mcp`) |
| Audio / video / YouTube | `ADR_MEDIA_ENABLED=true`, `media` extra | faster-whisper transcripts or YouTube captions, keyframes captioned by a free vision model, cited by `mm:ss` |
| GraphRAG | `ADR_GRAPH_RAG=true` (Neo4j optional via `ADR_NEO4J_URI`, `graph` extra) | chat hits expanded through contradicting, shared-source and shared-entity claims; local graph fallback |
| Trace timeline | `ADR_TRACE_STORE=postgres` (`tracing` extra) | a **⏱ Trace** waterfall tab per run with redacted spans in PostgreSQL |

All `ADR_RAG_*` and `ADR_MEDIA_*` knobs (with their defaults) are listed in [.env.example](.env.example). RAG: `ADR_RAG_ENABLED`, `ADR_RAG_EMBEDDINGS` (`local`/`api`/`hashing`), `ADR_RAG_HASHING_DIM`, `ADR_RAG_KG` (entity-graph ranking, see [docs/benchmarks/GRAPHRAG_BENCHMARK.md](docs/benchmarks/GRAPHRAG_BENCHMARK.md)), `ADR_RAG_MODEL`, `ADR_RAG_API_BASE`, `ADR_RAG_API_MODEL`, `ADR_RAG_API_KEY`, `ADR_RAG_INDEX` (`auto`/`local`/`pgvector`), `ADR_RAG_INDEX_DIR`, `ADR_RAG_CHUNK_WORDS`, `ADR_RAG_OVERLAP_WORDS`, `ADR_RAG_TOP_K`, `ADR_RAG_MIN_SIMILARITY`, `ADR_RAG_TIMEOUT_SECONDS`, and the optional rerank flags `ADR_RAG_RERANK` (`off` default / `lexical` / `cross_encoder`) and `ADR_RAG_RERANK_MODEL`. Media: `ADR_MEDIA_ENABLED`, `ADR_MEDIA_TRANSCRIBER` (`local`/`api`), `ADR_MEDIA_WHISPER_MODEL`, `ADR_MEDIA_WHISPER_DEVICE`, `ADR_MEDIA_WHISPER_COMPUTE_TYPE`, `ADR_MEDIA_LANGUAGE`, `ADR_MEDIA_API_BASE`, `ADR_MEDIA_API_MODEL`, `ADR_MEDIA_API_KEY`, `ADR_MEDIA_PREFER_CAPTIONS`, `ADR_MEDIA_KEYFRAMES`, `ADR_MEDIA_YOUTUBE_FRAMES`, `ADR_MEDIA_WINDOW_SECONDS`, `ADR_MEDIA_MAX_DURATION_SECONDS`, `ADR_MEDIA_MAX_DOWNLOAD_MB`, `ADR_MEDIA_TIMEOUT_SECONDS`. Both features stay off and local until enabled. `docker compose up -d` also requires local passwords `ADR_PG_PASSWORD` and `ADR_MINIO_PASSWORD` (plus `ADR_NEO4J_PASSWORD` for the `graph` profile); [.env.example](.env.example) contains clearly marked local-dev placeholder defaults — replace them before any real use.

Speed: when step-by-step approval is off, a plan's independent research tasks run concurrently (about 4x faster per iteration in live tests), and if another iteration would exhaust the time budget the report is written from the evidence already gathered. Linux/macOS: `scripts/start-dashboard.sh` starts the control API and dashboard.

## 🪞 Identity & Learning: self-improvement (on by default, fully local)

The agent has a versioned identity in [`config/agent_identity.yaml`](config/agent_identity.yaml): name, role, mission,
core principles (cite every claim, prefer authoritative evidence, flag uncertainty) and style. It is injected at the
top of the planner, analysis and writer prompts. The core is human-owned: the agent cannot edit it, and every
version/core hash it runs with is logged (identity changelog). Only *lessons* and *tool reliability stats* evolve.

How the agent improves itself after every run, with no human in the loop (`src/deep_research/learning/`):

1. **Score.** A reflection step scores the run 0-100 from signals it already has: citation count and claim coverage,
   source credibility, failed or slow tools, run time, the evaluator's quality scores and user feedback when present.
2. **Reflect.** The configured LLM writes 1-3 short, reusable lessons ("for finance questions, prefer SEC filings and
   central-bank data"; "tool X timed out, lower its priority"). Without a model, deterministic rules write them.
3. **Validate and store.** Lessons go to the PostgreSQL store (logical id `data/learning.db`) with evidence, run id, timestamp,
   confidence and usage count. Secrets and personal data are rejected, near-duplicates reinforce the existing lesson,
   a contradicting lesson lowers the old one, confidence decays when a lesson is not used, and low-confidence lessons
   are pruned under a hard cap (`DEEP_RESEARCH_SELF_IMPROVEMENT_MAX_LESSONS`, default 50).
4. **Apply.** Before planning, the top-k relevant lessons (keyword + topic match weighted by confidence, optional
   embedding re-score) are injected into the planner prompt, and live source tools are re-ranked by measured success
   rate and latency; a tool under 25% success after 3+ calls is skipped.
5. **Show.** The dashboard's *Identity & Learning* page has the identity card, the lessons (with evidence, confidence,
   on/off toggle and delete), the tool reliability table and the run-score chart (before vs after lessons).

Turn it off with `DEEP_RESEARCH_SELF_IMPROVEMENT=false`; `DEEP_RESEARCH_SELF_IMPROVEMENT_TOP_K` (3) sets how many
lessons a run uses.

**In one sentence:** every run is graded on evidence the system already measures, a reflection agent turns
that grade into a few validated lessons in a local memory, and the next similar question retrieves those lessons
(the same RAG idea used for documents) and steers planning and tool choice, while the core identity stays fixed and
auditable.

### 🐳 Docker

PostgreSQL is mandatory; all published ports bind to `127.0.0.1`. Generate local
passwords/token and put them only in an untracked `.env`:

```bash
cp .env.example .env
# In .env replace every placeholder with a locally generated value:
#   ADR_PG_PASSWORD=<generate-a-local-password>
#   ADR_MINIO_PASSWORD=<generate-a-local-password>
#   ADR_NEO4J_PASSWORD=<generate-a-local-password>   # compose config requires it for every profile
#   ADR_DATABASE_URL=postgresql://adr:***@127.0.0.1:5433/adr_demo
#   DEEP_RESEARCH_CONTROL_TOKEN=<locally-generated-token-16-plus-chars>
docker build -t agentic-deep-research .
# Offline model calls, but PostgreSQL and a bearer token are still required:
docker run --rm -p 127.0.0.1:8000:8000 \
  -e ADR_DATABASE_URL='postgresql+psycopg://adr:<local-password>@<db-host>:5432/adr_demo' \
  -e DEEP_RESEARCH_CONTROL_TOKEN='<locally-generated-token-16-plus-chars>' \
  agentic-deep-research
ADR_PG_PASSWORD=*** ADR_MINIO_PASSWORD=*** ADR_NEO4J_PASSWORD=*** \
  ADR_DATABASE_URL='postgresql://adr:***@127.0.0.1:5433/adr_demo' \
  docker compose --profile api config --quiet   # validate only; starts nothing
docker compose up -d postgres                    # 127.0.0.1:5433
docker compose --profile api up --build api      # API on 127.0.0.1:8000
# http://127.0.0.1:8000/docs
```

#### One-command demo (Docker)

```bash
cp .env.example .env    # then set DEEP_RESEARCH_CONTROL_TOKEN (16+ chars) and local passwords
docker compose --profile demo up --build api-demo
# http://127.0.0.1:8000/docs  (offline research: no keys, no web calls, $0)
```

Keys needed in `.env`: `DEEP_RESEARCH_CONTROL_TOKEN` (16+ chars), `ADR_PG_PASSWORD`,
`ADR_MINIO_PASSWORD`, `ADR_NEO4J_PASSWORD` (Compose parses every service's variables
even with `--profile demo`). `ADR_PG_PORT` is optional — set `5434` if host port `5433`
is busy. No LLM keys needed; the demo runs offline.

This starts PostgreSQL + pgvector (database `adr_demo`), runs `alembic upgrade head` once in a
`migrate` container (the API never runs DDL), then serves the offline API with hybrid
BM25 + vector + knowledge-graph retrieval over earlier reports (`ADR_RAG_KG=true`,
hashing embeddings, tenant-scoped pgvector). See [docs/benchmarks/GRAPHRAG_BENCHMARK.md](docs/benchmarks/GRAPHRAG_BENCHMARK.md)
and [docs/COST_TRACKING.md](docs/COST_TRACKING.md).

`<...>` values are placeholders — generate your own; never commit `.env` or real
credentials. See [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) for the complete
Compose variable list and a PowerShell walkthrough.

### 📈 Scaling (optional)

PostgreSQL is mandatory for research-session persistence (`ADR_DATABASE_URL`); the other scale backends stay off unless you opt in. `docker compose up -d` starts local Redis, Postgres, MinIO and an OpenTelemetry collector (Neo4j with `--profile graph`), all on `127.0.0.1`; then set the `ADR_*` variables you want and install the matching extras (`queue`, `postgres`, `s3`, `tracing`, `graph`). Run queued research with `deep-research-worker` (SimpleWorker on Windows), move sessions with `deep-research-migrate`, compare A/B variants with `deep-research-eval --by-variant`, and load `extensions/agentic-deep-research-chrome` as an unpacked extension. Details: [docs/SCALE.md](docs/SCALE.md). Optional report RAG (hybrid BM25 + vector retrieval for the follow-up chat and Knowledge Base, pgvector or local FAISS/numpy, `deep-research rag-backfill`) is off by default: set `ADR_RAG_ENABLED=true` and install the `rag` extra; see docs/SCALE.md section 8. Audio/video analysis is likewise opt-in: `ADR_MEDIA_ENABLED=true` plus the `media` extra (section 9).

## 🔌 API

| Endpoint | Purpose |
| --- | --- |
| `GET /health`, `/ready`, `/version` | Monitoring |
| `POST /research` | Run research on an objective (at most 10,000 characters) with optional metadata and attachments |
| `GET /research/{session_id}` | Fetch a finished result (sessions are persisted in PostgreSQL and recovered on a cache miss) |

The input rules are strict: unknown fields, secret-like metadata, null characters, oversized metadata and non-finite numbers are all rejected. The OpenAPI spec is in [docs/openapi.json](docs/openapi.json), and more examples are in [docs/API-EXAMPLES.md](docs/API-EXAMPLES.md).

## ⏱️ Runtime limits

These are set with `DEEP_RESEARCH_*` environment variables. The defaults are:

- 3 research iterations
- tool calls: 20 per iteration and 60 per session
- model calls: 15 per iteration and 45 per session
- tokens: 4,000 per call and 50,000 per session
- time: 420 seconds per session, 30 seconds per tool call and 60 seconds per model call
- 2 retries per operation

`DEEP_RESEARCH_EMERGENCY_STOP=true` stops the run before the next operation. The per-client API rate limiter (when enabled) keys on the peer host by default; set `DEEP_RESEARCH_API_TRUSTED_PROXY_COUNT=N` to read the client from a validated `X-Forwarded-For` chain when the service sits behind N trusted proxies (default `0` ignores that header entirely, so it cannot be spoofed). Most settings are listed in [.env.example](.env.example); some are not — see the source configuration module and the relevant feature docs.

## 🧪 Tests & validation

```bash
pytest          # no network/paid calls; DB-backed tests need PostgreSQL (ADR_TEST_DATABASE_URL) and skip otherwise
ruff check .
mypy src
```

Test counts are not hardcoded here. **Snapshot:** 2660 tests passed (actual passed count from this PR's full suite run — 2660 passed, 64 skipped, 0 failed; static `def test_` count 2117 per `tests/unit/test_finalize_fixes.py::test_readme_test_count_matches_suite`; see CI for the collected count). Historical runs: `internal-docs/PROJECT_STATUS.md`, `CHANGELOG.md`.

## 🗺️ Repository map

| Path | Contents |
| --- | --- |
| `src/deep_research/api` | FastAPI app, research service, error handlers |
| `src/deep_research/core` | agents, orchestrator, step gate, config, free-model guard |
| `src/deep_research/control` | supervised-control API, run manager, risk rules, secret store |
| `src/deep_research/tools` | web search and fetch, web page reader, PDF, document, image, OCR, audio tools, registry and selector |
| `src/deep_research/export`, `src/deep_research/cli.py` | PDF/DOCX/PPTX/JSON/Markdown/HTML report export, `deep-research` CLI |
| `src/deep_research/assistant` | report follow-up chat, profile and preferences, notes and reminders, share links (PostgreSQL) |
| `src/deep_research/learning` | identity, run reflection, lessons store, tool reliability stats |
| `src/deep_research/rag`, `src/deep_research/media` | optional hybrid RAG and audio/video/YouTube analysis |
| `src/deep_research/dashboard` | Streamlit dashboard |
| `src/deep_research/scale` | optional backends: job queue, artifact storage, tracing, A/B experiments, knowledge graph, migration, status |
| `extensions/agentic-deep-research-chrome` | Chrome MV3 extension (send page or selection to the local control API) |
| `docker-compose.yml`, `deploy/otel` | local Redis, Postgres, MinIO, OpenTelemetry collector, Neo4j (all optional) |
| `src/deep_research/models` | OpenRouter + guarded gateways, catalog, routing, token-metering gateway, speech-to-text router |
| `src/deep_research/{evidence (incl. credibility and claim scoring),domain,persistence,runtime,memory,context,observability,security}` | contracts, storage, budgets, logging and redaction |
| `tests/unit`, `tests/integration` | offline tests (live-service tests opt in with `ADR_LIVE_TESTS=1`) |
| `docs/` | architecture, decisions, policies, live mode, control API, setup, images |
| `examples/` | sample request and response, demo output, ZetaCell demo data |

> **Status documents (2026-11-25):** the dated status sections in [internal-docs/PROJECT_STATUS.md](internal-docs/PROJECT_STATUS.md) and [internal-docs/TASKS.md](internal-docs/TASKS.md) are historical snapshots and are **superseded** by the newest dated addenda in those files and by [CHANGELOG.md](CHANGELOG.md). They are kept for history; do not read an earlier count or phase label as the current state. The current verified local baseline after the ADR-FV work package, steps-RBAC correction, Group A fixes and the T1 benchmark environment-leak fix is **2525 passed, 10 skipped, 0 failed (2535 collected; 2026-12-06, Windows 11 / Python 3.12.10, main-repo `.venv` with all optional extras, real PostgreSQL 16.15 + pgvector 0.8.7 on loopback 5433, `ADR_REQUIRE_PG=1`, 669.24 s)**. Skip #7 (`tests/unit/test_rag.py::test_pgvector_round_trip`) is **resolved**: it now runs and passes. Details in docs/testing/CANONICAL_TEST_REPORT.md. Remote CI results are shown only by the workflow badge.

## 🔒 Security and limitations

- Never commit `.env`, keys, runtime databases, logs or generated research. See [SECURITY.md](SECURITY.md) and [docs/SECURITY_GUIDELINES.md](docs/SECURITY_GUIDELINES.md).
- The public `/research` API keeps a bounded in-process read cache, but PostgreSQL is the authoritative session store (no fallback). Control-API runs can use the optional Redis job queue (docs/SCALE.md).
- By default retrieval is lexical (local embeddings and hybrid RAG are opt-in via the `rag` / `memory` extras). Model token limits are metered from the provider's reported `usage.total_tokens`; other text budgets are counted in characters.
- Credibility and claim confidence are domain and citation heuristics. They flag weak sourcing; they do not verify facts.
- OCR quality depends on scan quality; RapidOCR's bundled models are tuned for English and Chinese text.
- Free models can be slow or rate-limited. Live answers depend on whichever free model and search source respond at the time.

### 🛡️ Security hardening (audit follow-up)

- **SSRF with post-connect verification:** every guarded httpx fetch (web pages, SEC filings, dashboard URL attachments) validates the hostname *before* the request and re-checks the actual connected peer IP *after* the connection is opened, closing DNS-rebinding / TOCTOU gaps. Redirects are validated hop by hop.
- **Office documents:** DTDs and entities are rejected with `defusedxml` wherever they appear (not just in the first bytes), and ZIP entry count plus total uncompressed size are capped.
- **Prompt-injection framing:** fetched pages, snippets, evidence, gaps and findings are delimited as `<untrusted_content>` data with an explicit instruction-hierarchy preamble in every LLM prompt (planner, evaluator, tool choice, synthesis, analysis, fact-check, reflection and follow-up chat).
- **Share links:** tokens are 256-bit random, stored only as SHA-256 hashes, compared in constant time, and delivered in the URL fragment via a same-origin exchange page, so they never reach server logs or browser history.
- **Logging:** the same secret-redaction processor covers structlog and plain stdlib loggers.
- **Runtime budgets:** every model call (including planning and evaluation) is counted and its real token usage metered, so the per-call, per-session, model-call and external-API caps are enforced on the live path. Per-run state is isolated with `contextvars` so concurrent submissions cannot contaminate each other.

## 🎬 Demo

No public demo video is published yet. To see it working, use the screenshots in
[See it working](#-see-it-working) or start the [one-command demo](#one-command-demo-docker).

## 📄 License

MIT. See [LICENSE](LICENSE). © 2026 Leelaissak Attota.
