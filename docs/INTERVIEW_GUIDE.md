# Interview Guide — Agentic Deep Research

This guide is based on `docs/TECHNICAL_VALIDATION_REPORT.md` and the actual
repository. It separates verified facts from limitations. Do not present the
project as production-deployed or as having capabilities that are not implemented.

**Current status (2026-12-05):** verified at the current HEAD `6107502` (merge of PR
#38). The authoritative, dated test result is the [README.md test results table](../README.md) and the
GitHub Actions `quality` workflow on `main` (Python 3.11/3.12/3.13); this guide
intentionally does not repeat a hardcoded suite count so it cannot go stale.

## Current merged scope (2026-12-05)

| PR | What is merged at the current HEAD |
|---|---|
| #22 | Tavily-first live search with auditable provider provenance and redaction. |
| #23 | H1 honest offline demo labelling, the demo/live Compose profile and M10 `agent_mode`. |
| #24 | Persistence error mapping, typed DB statuses, DB URL authority split and Compose DB env wiring. |
| #25 | Alembic baseline migrations and grouped Dependabot updates. |
| #26 | H5 fail-closed claim verification, engine disposal and 23505 confirmation. |
| #27 | README/dashboard test-count pointers — no hardcoded suite count in the UI. |
| #30 | **M11 grounded RAG — merged/done**: PostgreSQL + pgvector, Alembic revision `0002`, citation-preserving chunks and grounded context. `ADR_RAG_ENABLED` defaults to `false`; see [docs/RAG.md](RAG.md). |
| #31 | Docs: M11 RAG marked merged and control API health-route caveat documented. |
| #32 | Synthetic citation fixtures with fail-closed H5 verification and advisory citation-relevance reasons. |
| #33 | CI hygiene: dashboard extra installed in the test job; GitHub Actions bumped to Node 24. |
| #34 | Demo polish: recruitment fixtures, consistent advisory layers and Markdown CLI output. |
| #38 | Interview demo: U-5 removal, security hardening (F-01/F-02/F-04/F-09), core engine, RAG+KG, cost tracking, demo stack, migrations 0003–0006c, CI security evidence. |

M11 RAG (PR #30) is **merged/done** at the current HEAD. It is off by default
(`ADR_RAG_ENABLED=false`); claims backed by retrieved chunks are still verified by
the H5 claim verifier, never auto-marked verified. See [docs/RAG.md](RAG.md).

---

## A. Project Introduction

### 30-second introduction
"Agentic Deep Research is a provider-neutral Python engine that runs bounded,
auditable research workflows. It plans a question into tasks, executes tools,
extracts evidence, evaluates gaps, and produces a cited report. The default mode
is deterministic and offline; a FastAPI boundary supports session submission and
retrieval, PostgreSQL provides versioned persistence, and a runtime harness
enforces iteration, time, retry and budget limits."

### 60-second explanation
"The system is built around a `MasterResearchOrchestrator` that enforces a state
graph: planning → researching → analyzing → evaluating → reporting, with bounded
CONTINUE/COMPLETE/BLOCKED/FAILED terminal decisions. Specialized agents handle
planning, research, analysis, evaluation and reporting. A tool registry supplies
keyless public-source and document tools, and an evidence pipeline keeps stable
source/evidence/claim IDs. PostgreSQL is the sole persistence backend; the
snapshot aggregate is versioned and validated on read. Reliability is handled by
an execution harness with budgets, bounded retries and normalized failures. The
default path makes no network or paid calls."

### 2-minute explanation
"The project separates five concerns. First, orchestration: a state graph with
explicit terminal decisions, checkpointing and recovery. Second, agent intelligence:
planner, researcher, analyst, evaluator, reporter, plus additive coordination,
bounded parallel execution, typed inter-agent messages and an optional supervisor.
Third, evidence quality: claim-to-evidence mapping, citation verification, source
credibility signals, contradiction preservation, freshness checks, deduplication,
quality evaluation, hallucination grounding and an advisory critic. Fourth,
reliability and product surface: FastAPI endpoints, per-client rate limiting,
bounded request concurrency, runtime usage accounting, optional Prometheus-style
metrics and secret-safe readiness. Fifth, operations: a reproducible Docker build,
cross-instance PostgreSQL backup/restore validation and documented security scan
evidence. The honest boundary is that the image still has unresolved High OS
vulnerabilities, and recovery validation is logical — not WAL/PITR or production
disaster recovery."

### 5-minute technical explanation
Walk through in this order:
1. **Request intake** — `POST /research` validates the objective and metadata,
   rejects secret-like fields, caps body size and concurrency, and creates a
   bounded research run.
2. **Orchestration** — `MasterResearchOrchestrator` executes the state graph,
   separates attachment tasks from parallel tasks, applies a task-concurrency
   semaphore, and settles results in plan order for deterministic aggregation.
3. **Agent roles** — `PlanningAgent` creates bounded plans; research agents call
   tools through the registry; `AnalysisAgent` and `EvaluationAgent` produce
   evidence, claims and gap decisions; `ReportAgent` renders the final report.
4. **Evidence integrity** — stable UUID/uuid5 identifiers, immutable history,
   claim/evidence/source links, plus advisory verification sections that flag but
   never silently rewrite evidence.
5. **Reliability** — `ExecutionHarness` and `RuntimeBudgetManager` meter tool and
   model calls, apply exponential backoff with caps, enforce wall-clock budgets,
   normalize failures, and attach a runtime report.
6. **Persistence and recovery** — `ResearchSessionSnapshot` is stored atomically
   in PostgreSQL with schema version 1; checkpoints, reconstruction and optional
   resume are supported.
7. **Validation** — full-suite result: see the [README.md test results table](../README.md)
   (latest dated row, real PostgreSQL with `ADR_REQUIRE_PG=1`); Docker build and
   smoke verified; cross-instance `pg_dump`/`pg_restore` verified; security scans
   executed with one Critical fixed and High OS findings remaining.

---

## B. Problem Statement

### What problem does the project solve?
Deep-research assistants can loop indefinitely, fabricate sources, leak secrets
into logs, and run up costs. This project demonstrates a bounded, evidence-first
workflow where claims are traceable to sources, failures are normalized, and the
default path is offline and free.

### Why does it matter?
For AI engineering interviews, the interesting problem is not "call an LLM" but
"make an autonomous workflow observable, bounded, reproducible and auditable."
The project focuses on that control layer.

### What limitations motivated the design?
- Unbounded agent loops → explicit iteration and terminal-state graph.
- Fabricated evidence → evidence IDs, claim verification and grounding checks.
- Provider lock-in → provider-neutral `ModelGateway` and routed gateway.
- Resource overruns → budgets, timeouts, bounded retries and concurrency caps.
- Secret leakage → redaction, secret-like field rejection and secret-safe logs.
- Non-reproducible demos → deterministic offline agents and locked dependencies.

### What does it solve and what does it not solve?
It solves controlled, offline-first research orchestration with traceable
outputs. It does **not** solve live production research quality guarantees,
physical disaster recovery, real-time monitoring at scale, or unlimited
autonomy.

---

## C. Architecture

### Major components and responsibilities

| Component | Responsibility |
|---|---|
| `MasterResearchOrchestrator` | State graph, bounded iteration, task delegation, checkpointing, terminal decisions |
| `PlanningAgent` | Converts objectives into bounded plans and gap-driven replans |
| Research agents | Execute tasks using typed tools and return normalized findings |
| `AnalysisAgent` / `EvaluationAgent` | Extract evidence, form claims, detect gaps, decide CONTINUE/COMPLETE/BLOCKED/FAILED |
| `ReportAgent` | Renders cited Markdown reports and additive advisory sections |
| `ToolRegistry` / `ToolDefinition` | Typed tool discovery, modality and capability filtering |
| Evidence pipeline | Stable source/evidence/claim IDs, provenance and claim links |
| `ResearchContextBuilder` / `BoundedResearchMemory` | Deterministic, bounded retrieval and context selection |
| `ResearchSessionRepository` / PostgreSQL | Versioned session aggregates and checkpoint recovery |
| `ExecutionHarness` / `RuntimeBudgetManager` | Time, call, token, retry and emergency-stop controls |
| FastAPI `api/main.py` / `research_service.py` | Product boundary, validation, submission and lookup |
| Control API (`control/`) | Token-protected run control, approvals and audit log |
| Observability | Structured events, metrics registry, redaction and readiness snapshot |

### Data flow
`request → validation → orchestrator → plan → bounded research tasks →
evidence/claims → evaluation → report → PostgreSQL checkpoint → API result`.
Typed inter-agent messages (`AgentMessage`) carry gap, evidence and result
handoffs on `ResearchState` without changing the default report.

### Agent interactions
Agents are injected into the orchestrator. The orchestrator applies a bounded
task semaphore, settles results in plan order, and enforces evidence isolation so
parallel tasks cannot lose or duplicate evidence IDs. The supervisor is opt-in
and applies tool permissions, limit assertions and cancellation checks.

### Persistence
PostgreSQL is mandatory. `ResearchSessionSnapshot` version 1 stores the request,
state, plans, sources, evidence, claims, task links, evaluation history and report
metadata. There is no other database or in-memory fallback; startup fails closed if
`ADR_DATABASE_URL` is missing.

**Alembic note (PowerShell):** Alembic does not read `.env`; it reads only
`ADR_DATABASE_URL` from the environment. Set that value first (never print it),
then run `alembic current` / `alembic upgrade head`:

```powershell
$env:ADR_DATABASE_URL = ((Get-Content .env | Where-Object { $_ -like 'ADR_DATABASE_URL=*' }) -replace '^ADR_DATABASE_URL=','').Trim()
alembic current
alembic upgrade head
```

If revision `0002` was stamped without pgvector, run `alembic downgrade 0001_baseline`
and then `alembic upgrade head` (see [docs/MIGRATIONS.md](MIGRATIONS.md)).

### Security controls
Bearer-token auth on protected routes, request body/concurrency caps, secret-like
metadata rejection, SSRF guard on fetched URLs, non-root container runtime,
redacted logging, credential-free argv for backup commands, and a production guard
in `BackupPlan`.

### Deployment structure
Dockerfile (digest-pinned base, `uv.lock` install, non-root user), Compose with
loopback-only local backends (PostgreSQL, Redis, MinIO, OpenTelemetry, optional
Neo4j), and optional `api` profile. No Kubernetes is introduced.

---

## D. Technology Choices

| Technology | Why selected | Role | Alternatives / tradeoff |
|---|---|---|---|
| Python 3.11–3.13 | Core implementation language and test matrix | Agents, orchestration, API, tools | Simpler ecosystem; slower than compiled languages |
| Pydantic v2 | Validated domain contracts and config | `ResearchState`, `ResearchSessionSnapshot`, `Settings` | Strict schemas catch malformed data early; serialization cost |
| FastAPI | Lightweight async API with OpenAPI | `POST /research`, `GET /research/{id}`, health/ready/version | Minimal ops surface; no full web framework |
| Uvicorn | ASGI server | Container CMD and local server | Standard, low-overhead |
| SQLAlchemy + psycopg | PostgreSQL access with connection pooling | Session repository | PostgreSQL-only by design; no fallback simplifies correctness |
| PostgreSQL | Durable, transactional session store | Checkpoints, evidence, claims, audit data | Single-writer topology; HA needs external design |
| `uv` / `uv.lock` | Deterministic dependency resolution | Local and container installs | Locks reproducibility; requires package-index access at build |
| httpx | Async HTTP client with injectable transport | External tools and tests | Easy fake transport; needs SSRF guard around URLs |
| structlog | Structured, sanitized events | Logging and failure visibility | Machine-readable; needs redaction discipline |
| pytest / Ruff / MyPy | Quality gates | Tests, lint, strict types | Strict MyPy slows iteration but catches regressions |
| Trivy / pip-audit / Docker Scout | Executed vulnerability evidence | Dependency and image scans | Different advisory sources; not a CI guarantee |
| Streamlit (optional) | Dashboard viewer | `streamlit` extra | Optional extra keeps core install small |
| RQ/Redis, MinIO, Neo4j, OTel (optional) | Scale/extension backends | Queue, artifacts, GraphRAG, tracing | Opt-in; base path remains local/PostgreSQL-only |

---

## E. Technical Challenges and Solutions

### 1. Windows-to-POSIX Docker path incompatibility
- **Problem:** `Path('/tmp/file.dump')` renders as `\tmp\file.dump` on Windows,
  so `pg_dump --file` wrote to the wrong path inside a Linux container.
- **Investigation:** real cross-instance restore failed at `docker cp` because
  the dump file did not exist at the expected container path.
- **Solution:** `build_dump_command` and `build_restore_command` now use
  `.as_posix()`.
- **Validation:** new regression test plus a clean cross-instance restore with no
  harness workaround.
- **Remaining limitation:** only tested with the project's container path pattern.

### 2. Dependency pinning and image reproducibility
- **Problem:** floating base tag and `pip install .` lower bounds could drift.
- **Investigation:** Dockerfile used `python:3.13-slim` and resolved dependencies
  from `pyproject.toml` at build time.
- **Solution:** digest-pinned base; `uv.lock` copied into the image; pinned `uv`.
- **Validation:** build exit 0; image IDs and source labels recorded.
- **Remaining limitation:** build still needs package-index access.

### 3. Non-root container execution
- **Problem:** running application containers as root expands blast radius.
- **Investigation:** Dockerfile already created `appuser` uid 10001; Compose
  hardening was missing.
- **Solution:** kept non-root user; added `no-new-privileges`, `cap_drop: ALL`,
  `pids_limit: 256`; loopback-only publish.
- **Validation:** `docker exec id` → uid 10001; smoke tests passed.
- **Remaining limitation:** no container runtime scan in CI.

### 4. Vulnerability remediation
- **Problem:** initial image had Critical `uv` CVE (`GHSA-hq85-5cpj-mr62`).
- **Investigation:** both Trivy and Docker Scout identified fixed version 0.13.4.
- **Solution:** bumped only the `uv` pin; `uv lock --check` passed; rebuilt image.
- **Validation:** final scans report 0 Critical.
- **Remaining limitation:** High Debian OS findings remain.

### 5. PostgreSQL backup/restore validation
- **Problem:** earlier evidence was a same-instance logical round-trip.
- **Investigation:** two independent PG16 containers were needed.
- **Solution:** real `pg_dump`/`pg_restore` via existing `BackupPlan` and container
  command prefix.
- **Validation:** two dumped/restored sessions, exact payload match, schema v1.
- **Remaining limitation:** logical only; no WAL/PITR.

### 6. Schema mismatch handling
- **Problem:** an older app must not silently read a newer schema.
- **Investigation:** migrations reject unknown/newer versions; snapshots validate
  `schema_version`.
- **Solution:** `verify_schema_version()` raises `RestoreSchemaMismatch`.
- **Validation:** negative test with version 99 rejected.
- **Remaining limitation:** no cross-version migration test beyond version check.

### 7. Corrupt backup rejection
- **Problem:** an invalid archive must not be treated as a successful restore.
- **Investigation:** `pg_restore` validates archive format.
- **Solution:** negative test restored a corrupt file into a throwaway database.
- **Validation:** exit 1, "not a valid archive"; source/destination unchanged.
- **Remaining limitation:** only this corruption mode was tested.

### 8. Docker health checks
- **Problem:** a running container is not necessarily a healthy service.
- **Investigation:** Dockerfile HEALTHCHECK calls `/health`; Compose publishes
  loopback only.
- **Solution:** smoke-tested `/health`, `/ready`, `/version`; healthcheck reached
  `healthy`.
- **Validation:** 200 responses and clean uvicorn logs.
- **Resolved (2026-11-26):** `/ready` now pings PostgreSQL and returns 503 on failure; `/health` remains liveness-only.

### 9. Test strategy
- **Problem:** repeated full-suite runs are slow and unnecessary.
- **Investigation:** prior evidence exists at the same commit tree.
- **Solution:** keep the dated, authoritative count in the README test table and
  reference it, instead of copying a number into multiple interview documents.
- **Validation:** the full suite is run by the GitHub Actions `quality` workflow on
  `main` (Python 3.11/3.12/3.13, real PostgreSQL, `ADR_REQUIRE_PG=1`); the dated
  passed/skipped counts are in the [README.md test results table](../README.md). A
  local rerun on 2026-11-28 is historical. Historical focused runs: 6 backup tests
  after Phase 3.
- **Remaining limitation:** a focused run after a change is not a substitute for
  the full gate.

---

## F. Security Explanation

- **Dependency management:** runtime versions come from `uv.lock`; build tool `uv`
  pinned and upgraded to 0.13.4 after the Critical CVE.
- **Container security:** digest-pinned base, non-root uid 10001, dropped
  capabilities, no-new-privileges, process limit, loopback publishing.
- **Credential handling:** passwords in process environment only; no credentials
  in argv, reports or logs; redaction helpers mask key-like values.
- **Vulnerability scanning:** pip-audit found 0 in locked dependencies; Trivy and
  Scout found 1 Critical initially and 0 after remediation.
- **Remaining findings:** High Debian OS findings remain; no complete safe fix
  from the pinned base; some Python findings are non-runtime layer artifacts.
- **CI limitations:** dependency-audit job is opt-in/skipped; GitHub code scanning
  is still disabled; no image build/scan job in CI. Grouped weekly Dependabot
  configuration was added in PR #25, but its PRs are gated only by the standard
  `quality` workflow. GitGuardian passed on the earlier merge PR but is only a
  secret check.

Do not say "no vulnerabilities" or "secure by default."

---

## G. Reliability and Recovery

- **Backup mechanism:** `ResearchSessionSnapshot` JSONL via
  `backup_sessions`/`restore_sessions`, plus physical-style command builders for
  `pg_dump --format=custom` and `pg_restore --clean --if-exists`.
- **Cross-instance test:** two separate PG16.15 containers, distinct volumes and
  ports, random credentials, temporary private network.
- **Integrity:** 2 seeded sessions, 2 restored rows, schema version 1 on both,
  exact IDs and full serialized payloads matched, all records parsed by the
  application model.
- **Failure rejection:** schema version 99 rejected; corrupt archive rejected.
- **Limitations:** logical restore only; no WAL, PITR, physical-cluster or
  production disaster recovery; auxiliary/vector/object stores untested.

---

## H. Interview Questions and Answers

### 1. Project overview
1. **What does the project do?** Runs bounded, evidence-first research workflows
   and produces cited reports with persistent sessions.
2. **Why "agentic"?** Specialized agents are orchestrated through a state graph
   with bounded decisions and typed handoffs.
3. **Is it a live search product?** Default is offline/deterministic; live mode is
   opt-in and uses free-model-guarded providers.
4. **What makes it interview-relevant?** It demonstrates control, evidence,
   persistence and operations, not just LLM calls.
5. **Is it production deployed?** No. It is a portfolio/interview project.

### 2. Architecture
6. **What is the central component?** `MasterResearchOrchestrator`.
7. **What states can the workflow visit?** initialized, planning, researching,
   analyzing, evaluating, reporting, completed/blocked/failed.
8. **What are terminal decisions?** COMPLETE, BLOCKED, FAILED and bound exhaustion.
9. **How are agents wired?** Injected into the orchestrator through constructor
   dependencies.
10. **How do tools get selected?** `ToolRegistry` and `ToolSelector` filter by
    capability, modality and configured source tools.
11. **How is state persisted?** PostgreSQL `research_sessions` aggregate with
    schema version 1.
12. **How are parallel tasks made safe?** A task semaphore plus deterministic
    aggregation in plan order.

### 3. Agentic AI and orchestration
13. **How do you prevent unbounded agent loops?** Iteration bounds, terminal
    decisions and a wall-clock reserve before another iteration.
14. **What happens on CONTINUE?** Gaps are normalized and added to a typed
    evaluator→planner message for replanning.
15. **What is P8-07?** A typed, bounded `AgentMessage` contract with
    sender/recipient/scope.
16. **What does the supervisor do?** Optional permission checks, cancellation and
    harness limit assertions.
17. **Can a specialist escalate privileges?** No; delegation intersects requested
    tools with caller grants.
18. **How is evidence isolated across parallel tasks?** Each task keeps its own
    evidence IDs before deterministic deduplication.
19. **What is the critic?** An advisory module that preserves opposing evidence;
    it does not silently rewrite reports.
20. **What is the MCP adapter?** A descriptor-only, default-off adapter over
    existing tool definitions — no MCP server.

### 4. Backend/API
21. **Which endpoints exist?** `/health`, `/ready`, `/version`, `POST /research`,
    `GET /research/{session_id}`, plus optional `/metrics` and control routes.
22. **How is `/research` protected?** Bearer token via `DEEP_RESEARCH_CONTROL_TOKEN`.
23. **What happens without a token?** Protected routes fail closed.
24. **How are large requests handled?** Body cap returns 413; concurrency cap
    returns 429.
25. **What is the read cache?** A bounded process-local cache; PostgreSQL remains
    authoritative.
26. **What does `/ready` report?** A real PostgreSQL ping: 200 when it answers,
    503 (credential-free) when it is down or `ADR_DATABASE_URL` is missing.

### 5. Python
27. **Why Pydantic v2?** Validated contracts and settings with strict types.
28. **What is `ResearchSessionSnapshot`?** The versioned aggregate stored as JSON
    in PostgreSQL.
29. **How are failures normalized?** `RuntimeControlError` with `FailureKind`.
30. **How are retries bounded?** Deterministic exponential backoff with capped
    attempts.
31. **Why strict MyPy?** Catches contract drift across agents and persistence.
32. **How are credentials typed?** `SecretStr` in settings.

### 6. PostgreSQL
33. **Why PostgreSQL only?** It avoids fallback semantics and supports atomic
    versioned snapshots.
34. **What is stored?** Sessions, state, plans, evidence, claims, sources, task
    links, report metadata.
35. **What is the schema version?** 1.
36. **How do migrations work?** Forward-only, transactional, reject newer versions.
37. **Is there a read replica?** No; single-writer topology.
38. **How is recovery tested?** Checkpoint/reconstruction tests and cross-instance
    logical restore.

### 7. Docker
39. **Is the image built?** Yes; IDs and digests are recorded.
40. **What is the base image?** Digest-pinned `python:3.13-slim`.
41. **How are dependencies installed?** `uv sync --frozen --no-dev --no-editable`
    from `uv.lock`.
42. **Does it run as root?** No, uid 10001.
43. **What does the healthcheck call?** `/health`.
44. **Was a container smoke-tested?** Yes; health/ready/version returned 200.
45. **Is the image published?** No.

### 8. Security
46. **Were scans run?** Yes: pip-audit, Trivy and Docker Scout.
47. **What was the Critical finding?** `uv 0.11.33` certificate validation CVE.
48. **How was it fixed?** Pin `uv==0.13.4` and rebuild.
49. **Are High vulnerabilities gone?** No; Debian OS findings remain.
50. **Is GitGuardian enough?** No; it checks secrets, not vulnerabilities.
51. **Are secrets in logs?** No known cases; redaction and secret-like field
    rejection are tested.

### 9. Testing
52. **What is the full-suite result?** See the current dated row in the README.md
    test results table (real PostgreSQL, `ADR_REQUIRE_PG=1`).
53. **Was it rerun recently?** The authoritative gate is the GitHub Actions
    `quality` workflow on `main` (Python 3.11/3.12/3.13). A local rerun on
    2026-11-28 is historical; no count is repeated here so it cannot drift from
    README.
54. **What focused tests ran historically?** Deployment (9 passed/3 skipped) and
    backup (6 passed); these are focused runs, not the full-suite baseline.
55. **Which quality gates pass?** Ruff, MyPy strict, `git diff --check`.
56. **Are live tests mandatory?** No; live paths are opt-in and skipped by default.

### 10. Reliability and recovery
57. **What is a successful backup?** A restored artifact that passes comparison.
58. **Was restore verified?** Yes, cross-instance logical restore of two sessions.
59. **What was compared?** Row counts, schema version, IDs and full payloads.
60. **What was rejected?** Incompatible schema version and corrupt archive.
61. **Is PITR tested?** No.
62. **Is production DR proven?** No.

### 11. Design tradeoffs
63. **Why no Kubernetes?** Not justified by the local topology.
64. **Why PostgreSQL only?** Simplifies correctness guarantees.
65. **Why offline default?** Reproducibility and zero cost in interviews.
66. **Why advisory verification sections?** Avoid silently rewriting evidence.
67. **Why a process-local cache?** Bounded and simple; PostgreSQL authoritative.

### 12. Limitations and future work
68. **Biggest security gap?** Remaining High OS vulnerabilities and no CI scanning.
69. **Biggest recovery gap?** No physical/PITR recovery.
70. **What would you improve first?** Base-image refresh/scan automation, then
    physical restore validation.
71. **How would you monitor production?** Add an authenticated metrics scrape,
    SLOs and alerting; existing metrics registry is in-process only.
72. **How would you scale?** Use the existing queue/worker path, then consider
    read replicas and partitioning; preserve single-writer constraints.

### 13. Rehearsal Q&A

1. **"citation [n] is not relevant" appears in the advisory panel — is the report broken?**
   No. That message comes from the advisory citation-relevance check in
   `src/deep_research/verification/citation_verification.py`: it flags a numbered citation
   whose surrounding text does not match the claim. It is shown as a review warning and
   never silently rewrites the report — this is by design, not a failed run.
2. **Why does the live view show 0 web sources?**
   The recorded demo runs with `DEEP_RESEARCH_RESEARCH_MODE=offline`, so the synthetic demo
   tools return `example.com` placeholders and make no network calls. The live view only
   displays web-source events logged at `/control/runs/{id}/logs`; with none logged, the
   source cards stay empty. Real web sources appear only in the opt-in `live` mode.

---

## I. Difficult Interviewer Questions

**Is this production-ready?** No. It is a validated portfolio project with known
security and DR gaps.

**What happens when an agent fails?** Ordinary task failures stay on the task and
the run can continue with partial results; run-level control errors such as budget
or emergency stop terminate fail-closed.

**How do you prevent unreliable outputs?** Bounded loops, evidence links, fact
checks, contradiction preservation, grounding status, advisory verification and
no silent report rewriting.

**What is the biggest security limitation?** Unresolved High Debian OS findings in
the final image and the absence of automated CI scanning.

**Backup vs verified restore?** A backup is an artifact; a verified restore proves
the artifact can be loaded into an independent instance and compared against the
source.

**Why not claim PITR as validated?** An opt-in WAL/PITR helper exists, but live replay requires WAL archiving
and an operator-executed physical restore that has not been run here.

**Why High vulnerabilities remain?** The pinned base image is current but its OS
packages still have advisories without a complete safe fix; a partial apt pin
would not solve the rest.

**What would you improve first?** Automated base-image refresh and CI image
scanning, then physical restore/PITR evidence.

**How would you scale?** Reuse the RQ/Redis path, bound concurrency, add read
replicas and partition session history; keep the single-writer rule explicit.

**How would you monitor?** Expose the existing registry behind auth, add SLOs for
run latency/failure rate, alert on budget exhaustion and cache staleness.

---

## J. Limitations — How to Present Them Honestly

Use this framing: "I validated X; I did not validate Y; here is the evidence and
the reason." Examples:
- "The rebuild removed the Critical CVE; High OS findings remain and I can point
  to the report and why I did not apply a partial fix."
- "I verified cross-instance logical restore of session data; I have not tested
  WAL/PITR or production DR."
- "The full suite is rerun on `main` before interviews; the exact count lives in
  the README test table, not in a document that can drift."

This is stronger than overclaiming because every boundary is backed by a named
artifact.

---

## K. Demo checklist (offline, no paid APIs)

Last verified on 2026-11-28 at HEAD `0224140`; the repository base is now
`6107502` (PR #38). Re-run this checklist before relying on it. Generate a local 16+
character token and local passwords in every terminal; never print them or values
from `.env`. Use one terminal per long-running process. The database name is
`adr_demo`, matching the local demo database.

Compose reads these variables (placeholders/defaults shown; all values are local only):

| Variable | Placeholder / default | Needed for |
|---|---|---|
| `ADR_PG_PASSWORD` | `<locally-generated-password>` | required by the `postgres` service |
| `ADR_MINIO_PASSWORD` | `<locally-generated-password>` | required by `minio` and `minio-init` |
| `ADR_MINIO_USER` | `<local-user>` (default `adr-local`) | MinIO credentials |
| `ADR_DATABASE_URL` | `postgresql://adr:***@127.0.0.1:5433/adr_demo` | `api` / `api-demo-live` services |
| `DEEP_RESEARCH_CONTROL_TOKEN` | `<locally-generated-16-plus-char-token>` | protected `/research` |
| `DEEP_RESEARCH_RESEARCH_MODE` | `offline` (default) | `api` service |
| `DEEP_RESEARCH_SEARCH_PROVIDER` | `auto` (default) | `api-demo-live` service |
| `ADR_PG_PORT` | `5433` (default) | host port, bound to `127.0.0.1` |
| `ADR_REDIS_PORT` | `6379` (default) | host port, bound to `127.0.0.1` |
| `ADR_MINIO_PORT` / `ADR_MINIO_CONSOLE_PORT` | `9000` / `9001` (defaults) | host ports |
| `ADR_OTEL_PORT` | `4318` (default) | host port |
| `ADR_API_PORT` / `ADR_LIVE_API_PORT` | `8000` / `8001` (defaults) | host ports |
| `ADR_NEO4J_PASSWORD` | `<locally-generated-password>` | required by `docker compose config` for every profile; used by `graph` |
| `ADR_NEO4J_HTTP_PORT` / `ADR_NEO4J_BOLT_PORT` | `7474` / `7687` (defaults) | only with `--profile graph` |
| `ADR_NEO4J_HEAP` / `ADR_NEO4J_PAGECACHE` | `512m` / `256m` (defaults) | only with `--profile graph` |

Validate the Compose file without starting anything:
`docker compose config --services` and `docker compose --profile api config --quiet`.

```powershell
# Shared setup — run this block in EVERY terminal that starts a service or calls the API
$env:ADR_PG_PASSWORD = "<locally-generated-password>"
$env:ADR_MINIO_PASSWORD = "<locally-generated-password>"
$env:ADR_NEO4J_PASSWORD = "<locally-generated-password>"   # compose config requires it even without --profile graph
$env:ADR_DATABASE_URL = "postgresql://adr:***@127.0.0.1:5433/adr_demo"
$env:DEEP_RESEARCH_CONTROL_TOKEN = "<locally generated, 16+ chars>"
$env:DEEP_RESEARCH_RESEARCH_MODE = "offline"
$env:DEEP_RESEARCH_DISABLE_DOTENV = "1"
$env:PYTHONPATH = "src"

# 1. Start disposable PostgreSQL (Compose binds 127.0.0.1:5433)
docker compose up -d postgres

# 2. Terminal 1 — research API on 127.0.0.1:8000
#    (run the shared setup block above in this terminal first)
.\.venv\Scripts\python.exe -m uvicorn deep_research.api.main:app --host 127.0.0.1 --port 8000

# 3. Terminal 2 — control API on :8711 + dashboard on 127.0.0.1:8502
#    (run the shared setup block above in this terminal first)
.\scripts\start-dashboard.ps1
# Linux/macOS: scripts/start-dashboard.sh

# 4. Terminal 3 — sample research query (offline, deterministic)
#    (at minimum set $env:DEEP_RESEARCH_CONTROL_TOKEN in this terminal)
curl.exe -X POST http://127.0.0.1:8000/research `
  -H "Content-Type: application/json" `
  -H "Authorization: Bearer $env:DEEP_RESEARCH_CONTROL_TOKEN" `
  -d @examples/sample_request.json

# 5. Optional batch demo (no server needed)
.\.venv\Scripts\python.exe -m deep_research.demo --objective "Offline demo smoke test"

# 6. Interview view: report markdown + a 3-line summary (no server needed).
#    The recruitment objective auto-selects the AI-in-recruitment synthetic
#    fixture set; any other objective keeps the default grid-storage set.
.\.venv\Scripts\python.exe -m deep_research.demo `
  --objective "Impact of AI on recruitment in India" --format markdown
```

Verification performed: `docker compose config --services` and `docker compose up
--dry-run postgres` (no container created); `/health`, `/ready` and `/version`
returned 200; `POST /research` and `GET /research/<session_id>` returned 200; an
empty objective returned 422; the demo command exited 0 with
`synthetic: true`/`research_mode: offline`; the dashboard script started both
local services (dashboard HTTP 200, control API 401 without a token).

**Health route:** the control API on `:8711` has no bare `/health` route — its
health endpoint is `GET /control/health`. `start-dashboard.ps1` now probes that
endpoint (with retries) instead of relying only on a TCP port check. If the
launcher reports unhealthy, verify directly: `GET
http://127.0.0.1:8711/control/health`, `GET http://127.0.0.1:8502/`, `POST
/research` and `GET /research/<session_id>`.

What to show:

- **Citations** — the returned report carries stable `evidence_gathered` and
  `sources_consulted` IDs; `GET /research/<session_id>` returns the same terminal
  result from PostgreSQL.
- **Claim verification** — `report["verification"]` and the dashboard's
  *Verification / Evidence* panel; fail-closed means an unverifiable claim is
  `verified: false`, never displayed as verified.
- **Fail-closed behaviour** — omit the bearer token (401), post an empty objective
  (422), request an unknown session (404).
- The offline output is synthetic and labelled **DEMO – synthetic data, not real
  research**; never present it as live research. M11 RAG (PR #30) is merged but
  `ADR_RAG_ENABLED` defaults to `false`, so it is not active in this offline demo
  baseline; see [docs/RAG.md](RAG.md).
