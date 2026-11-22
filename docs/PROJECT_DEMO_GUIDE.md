# Project Demo Guide — Agentic Deep Research

This guide is designed for a live interview or portfolio walkthrough. It uses the
offline/deterministic path only. It does not require paid APIs, live web access,
or production credentials. All commands are verified against the repository;
placeholders are shown as `<...>` and must be replaced locally.

Source of truth: `docs/TECHNICAL_VALIDATION_REPORT.md`, `docs/DEMO.md`,
`examples/demo-data/README.md`, `docs/DEPLOYMENT.md`.

---

## A. Demo Objectives

The demo proves five things:
1. A bounded multi-agent workflow can take an objective to a terminal report.
2. Evidence, sources and claims are traceable by stable IDs.
3. The product API validates requests and protects research submission.
4. PostgreSQL holds resumable session state (when configured).
5. The offline path is reproducible and costs nothing.

The demo does **not** prove live-provider quality, production readiness, PITR, or
physical disaster recovery.

---

## B. Demo Prerequisites

| Requirement | Verified command / value |
|---|---|
| Python | 3.11–3.13; local evidence used 3.12.10 |
| Project install | `python -m pip install -e ".[test,dashboard]"` |
| Environment isolation | `DEEP_RESEARCH_DISABLE_DOTENV=1` is used by tests; for the demo, do not point at a real `.env` |
| Research mode | `DEEP_RESEARCH_RESEARCH_MODE=offline` (default and safe) |
| Control token | `DEEP_RESEARCH_CONTROL_TOKEN` with at least 16 characters; generate locally, never commit |
| PostgreSQL | Mandatory for research submissions and `deep-research-demo`; use a disposable local instance |
| Optional dashboard | `streamlit` from the `dashboard` extra |
| Browser | For `http://127.0.0.1:8000/docs` and optional dashboard |

Start a disposable local PostgreSQL using the project's Compose file:

```powershell
$env:ADR_PG_PASSWORD = "<locally-generated-password>"
docker compose up -d postgres
$env:ADR_DATABASE_URL = "postgresql://adr:$env:ADR_PG_PASSWORD@127.0.0.1:5433/adr"
$env:DEEP_RESEARCH_CONTROL_TOKEN = "<locally-generated-token-16-plus-chars>"
$env:DEEP_RESEARCH_RESEARCH_MODE = "offline"
$env:DEEP_RESEARCH_DISABLE_DOTENV = "1"
$env:DEEP_RESEARCH_LOG_FORMAT = "text"
```

Compose binds PostgreSQL to `127.0.0.1:5433` by default. Do not use an existing
production database URL. `DEEP_RESEARCH_DISABLE_DOTENV=1` is important: the
local, git-ignored `.env` sets live mode and a provider key, and `deep-research-demo`
does not itself force offline mode. Setting the variable above prevents that
file from silently changing the demo.

---

## C. Pre-Demo Checklist

- [ ] `python --version` shows a supported version.
- [ ] `python -m pip install -e ".[test,dashboard]"` completed.
- [ ] `docker compose up -d postgres` started the disposable DB.
- [ ] `ADR_DATABASE_URL` points to that disposable DB.
- [ ] `DEEP_RESEARCH_CONTROL_TOKEN` is set in every terminal used.
- [ ] `DEEP_RESEARCH_RESEARCH_MODE=offline`.
- [ ] Port 8000 (and 8711 if using control API) is free.
- [ ] `curl http://127.0.0.1:8000/health` will be reachable after startup.
- [ ] `examples/sample_request.json` and `examples/demo-data/` exist.
- [ ] No real credentials, `.env` values or private data will be displayed.

---

## D. Demo Flow (10–12 minutes)

| Time | Segment | What to do |
|---|---|---|
| 0:00–1:00 | Problem | Explain bounded, auditable research and why offline determinism matters. |
| 1:00–2:00 | Architecture | Show the orchestrator → agents → evidence → persistence → API flow. |
| 2:00–4:00 | Startup and health | Start API, call `/health`, `/ready`, `/version`, open `/docs`. |
| 4:00–7:00 | Research workflow | Run `deep-research-demo` or POST the sample request; show terminal status and evidence IDs. |
| 7:00–9:00 | Results and persistence | Retrieve by `session_id`; explain snapshot/claim/source links and runtime usage. |
| 9:00–10:00 | Security/reliability | Show validation errors, token protection, redaction, budgets and scans. |
| 10:00–12:00 | Limitations | State unresolved High CVEs, no PITR, no production DR and offline demo scope. |

---

## E. Exact Commands

Some older examples in `README.md`, `docs/DEMO.md` and `docs/API-EXAMPLES.md`
omit the required bearer header and the `ADR_DATABASE_URL` prerequisite. Use the
commands below; they include both.

### 1. Offline deterministic batch demo
```powershell
# Using the environment settings from section B (especially offline + no .env).
deep-research-demo
```
Runs two default objectives and prints a JSON array of `ResearchRunResponse`
payloads. Maximum 10 scenarios via repeated `--objective` arguments:
```powershell
deep-research-demo --objective "Your first question" --objective "Your second question"
```

### 2. Start the research API
```powershell
$env:PYTHONPATH = "src"
$env:DEEP_RESEARCH_LOG_FORMAT = "text"
.\.venv\Scripts\python.exe -m uvicorn deep_research.api.main:app --host 127.0.0.1 --port 8000
```

### 3. Verify health, readiness and version
```powershell
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
curl http://127.0.0.1:8000/version
```
Open `http://127.0.0.1:8000/docs` in a browser to show the OpenAPI contract.

### 4. Submit a research request
```powershell
curl -X POST http://127.0.0.1:8000/research `
  -H "Content-Type: application/json" `
  -H "Authorization: Bearer $env:DEEP_RESEARCH_CONTROL_TOKEN" `
  -d @examples/sample_request.json
```
Copy the returned `session_id`.

### 5. Retrieve the terminal result
```powershell
curl http://127.0.0.1:8000/research/<session_id> `
  -H "Authorization: Bearer $env:DEEP_RESEARCH_CONTROL_TOKEN"
```

### 6. Validation and error cases
```powershell
curl -X POST http://127.0.0.1:8000/research `
  -H "Content-Type: application/json" `
  -H "Authorization: Bearer $env:DEEP_RESEARCH_CONTROL_TOKEN" `
  -d '{ "objective": "   " }'
```
Expected: HTTP 422.

```powershell
curl http://127.0.0.1:8000/research/00000000-0000-0000-0000-000000000000 `
  -H "Authorization: Bearer $env:DEEP_RESEARCH_CONTROL_TOKEN"
```
Expected: HTTP 404.

### 7. Richer offline demo data (fictional ZetaCell)
Terminal 1 starts the research API as above. Terminal 2 optionally starts the
control API:
```powershell
$env:PYTHONPATH = "src"
$env:DEEP_RESEARCH_LOG_FORMAT = "text"
$env:DEEP_RESEARCH_CONTROL_TOKEN = "<same-token>"
.\.venv\Scripts\python.exe -m deep_research.control.server --port 8711
```
Terminal 3 sends prebuilt requests:
```powershell
$env:DEEP_RESEARCH_CONTROL_TOKEN = "<same-token>"
cd examples\demo-data
.\run-all.ps1 -Filter "R*"        # research API only (no control API needed)
.\send.ps1 requests\R06_research_pdf.json
.\run-all.ps1                     # all 24 requests when control API is running
```
Requests R06–R08 embed a fictional PDF/chart as data URLs; no upload step is
required.

### 8. Optional offline evaluation
```powershell
deep-research-eval
```

### 9. Optional dashboard
```powershell
.\scripts\start-dashboard.ps1
# Linux/macOS: scripts/start-dashboard.sh
```
The script generates a local control token, starts the control API on
`127.0.0.1:8711` and Streamlit on `127.0.0.1:8502`, and never prints the token.
Open `http://127.0.0.1:8502` after a research run has produced a report.

### 10. Cleanup
```powershell
# Stop uvicorn / control API with Ctrl+C in their terminals.
docker compose down        # preserves named volumes; does not delete data
```

---

## F. Demo Narration

"Everything I am showing runs locally with no paid provider. The orchestrator
turns the objective into a bounded plan, delegates tasks, and only moves forward
when evaluation accepts the evidence. The report is not a free-form answer: each
claim is tied to evidence and a source ID, and the agent decisions and runtime
usage travel with the result.

For the API path, I submit a request, get a session ID, and retrieve the same
terminal result. Validation errors are explicit — empty objectives are rejected,
unknown sessions return 404, and protected routes require a bearer token. The
PostgreSQL store is authoritative; the in-process cache is only a bounded read
optimization.

The limits are part of the story. The offline demo is synthetic, the image still
has High OS findings, and logical restore is verified but physical/PITR recovery
is not."

---

## G. Expected Outputs

| Step | Expected output |
|---|---|
| `/health` | `{"status":"ok"}` with HTTP 200 |
| `/ready` | `{"status":"ready"}` with HTTP 200 |
| `/version` | `{"app_name":"Agentic Deep Research","version":"1.0.0","environment":"development"}` |
| `deep-research-demo` | JSON array of 2 `ResearchRunResponse` objects with `status: "completed"`, random `session_id`/`request_id`, 9 claims, 9 evidence IDs, 3 source IDs, and `runtime.usage` (example: 1 iteration, 3 tool calls, 4 model calls, 0 external API calls, 0 tokens) |
| POST `/research` | HTTP 200 `ResearchRunResponse` with terminal `status` and IDs |
| GET `/research/{id}` | Same terminal response as POST |
| Empty objective | HTTP 422 |
| Unknown session | HTTP 404 |
| `run-all.ps1 -Filter "R*"` | PASS/FAIL table for research API requests |
| Logs | One readable line per event; keys shown as `[REDACTED]` |

Do not fabricate screenshots. Use `examples/demo-output.json` only as an
illustrative sample of the response shape, not as a live run result.

---

## H. Failure Recovery

| Symptom | Action |
|---|---|
| Application startup failure | Check Python version, install extras, run with `$env:PYTHONPATH="src"`; read `logs/api.err.log` if present. |
| Database connection failure | Verify `ADR_DATABASE_URL`; ensure `docker compose up -d postgres` succeeded and port 5433 is reachable. |
| Missing environment variables | Ensure `ADR_DATABASE_URL`, `DEEP_RESEARCH_CONTROL_TOKEN`, `DEEP_RESEARCH_RESEARCH_MODE=offline` and `DEEP_RESEARCH_DISABLE_DOTENV=1` are set in the same terminal. |
| Demo unexpectedly tries live providers | The local, git-ignored `.env` enables live mode; set `DEEP_RESEARCH_DISABLE_DOTENV=1` or override `DEEP_RESEARCH_RESEARCH_MODE=offline` in every terminal. |
| 401 on POST | Token missing or shorter than 16 characters; regenerate locally and reuse it in all terminals. |
| API/provider unavailable | Use offline mode; live mode requires keys/network and is not part of this demo. |
| Port conflict | Change the port in the uvicorn command or Compose `ADR_API_PORT`; update the URL accordingly. |
| Docker failure | Check `docker ps`, ensure Compose project is up, and do not touch `adr-test-postgres`. |
| Research workflow fails | Check runtime report for normalized failure kind; confirm DB schema version 1 and that the objective is non-empty. |
| Demo scripts show FAIL | Use `.\send.ps1` on the individual request to see status, expected status and body. |

---

## I. Offline / Backup Demo

If no live AI provider is available, the primary path already works:
`deep-research-demo` and offline `POST /research` use deterministic agents and
make no external calls. The ZetaCell PDF/chart requests in `examples/demo-data/`
provide richer multimodal-looking input without network.

If a local database cannot be started, do **not** claim a live run. Use a
presentation-only alternative:
- show `examples/demo-output.json` as a recorded sample;
- walk the architecture diagram in `docs/ARCHITECTURE.md`;
- explain the evidence chain from `docs/EVIDENCE_VERIFICATION.md`.

State clearly that no run was executed in that fallback.

---

## J. Demo Safety

Never:
- use real API keys, tokens, customer data or private documents;
- quote or display values from the local `.env` (it contains live-mode settings);
- point `ADR_DATABASE_URL` at a production or shared database;
- run live mode or paid provider commands during the interview demo;
- use destructive Docker commands (`system prune`, `volume prune`, `docker rm -f` on unrelated containers);
- claim live web search or free-model synthesis worked unless it was actually executed;
- present synthetic offline outputs as live research results.

All data in `examples/demo-data` is fictional ZetaCell data.
