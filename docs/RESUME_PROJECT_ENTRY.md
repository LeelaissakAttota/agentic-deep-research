# Resume & Portfolio Project Entry — Agentic Deep Research

All claims below are grounded in `docs/TECHNICAL_VALIDATION_REPORT.md` and the
repository. The current authoritative test count is the
[README.md test results table](../README.md), so no suite count is hardcoded here.
Do not add production-deployment or business-outcome claims.

---

## A. Resume Project Title
**Agentic Deep Research — Bounded, Evidence-First Research Orchestration**

Short alternative: **Agentic Deep Research Engine (Python/FastAPI/PostgreSQL)**

---

## B. Resume Bullet Points

### 3 concise bullets
- Built a provider-neutral Python research engine with bounded agent orchestration, evidence-linked reporting, and PostgreSQL-backed session persistence.
- Implemented deterministic offline workflows with runtime budgets, bounded retries, typed agent messages, and reproducible Docker packaging.
- Validated with a full PostgreSQL-gated test suite (current count in the README test results table), a reproducible non-root container build, and a cross-instance PostgreSQL backup/restore test.

### 5 stronger technical bullets
- Designed a state-graph orchestrator with terminal decisions, bounded iteration, checkpoint/recovery, and deterministic task-result aggregation under explicit concurrency limits.
- Built an evidence pipeline with stable source/evidence/claim IDs, claim verification, contradiction preservation, freshness checks, source deduplication, and advisory grounding/citation sections.
- Added a runtime execution harness enforcing tool/model call budgets, wall-clock limits, bounded exponential retries, emergency stop, and sanitized failure events.
- Containerized the FastAPI service with a digest-pinned base, `uv.lock`-deterministic installs, non-root execution, and loopback-only publishing; verified via image build and runtime health smoke tests.
- Executed dependency and image vulnerability scans, remediated the only Critical CVE, and validated cross-instance PostgreSQL logical restore with schema/data integrity comparisons.

### ATS-friendly version
- Python, FastAPI, Pydantic v2, PostgreSQL, SQLAlchemy, Docker, Docker Compose, pytest, Ruff, MyPy, `uv`, pip-audit, Trivy, Docker Scout.
- Built bounded agentic research workflows with planning, tool execution, evaluation, evidence provenance, and cited report generation.
- Implemented runtime budgets, retries, timeouts, cancellation controls, typed inter-agent messages, and PostgreSQL checkpoint/recovery.
- Reproducible Docker build with pinned base image, locked dependencies, non-root runtime, health checks, and loopback-only networking.
- Verified with a full PG-gated pytest suite (see README test results table for the current count), security scanning, and cross-instance PostgreSQL backup/restore validation.

### Agentic AI-focused version
- Built an orchestrated multi-agent research system with a strict state graph, bounded CONTINUE/COMPLETE/BLOCKED/FAILED decisions, replanning from evidence gaps, and checkpoint-based session reconstruction.
- Added typed agent-to-agent messages, specialist delegation contracts with tool budgets, bounded parallel task execution with evidence isolation, and opt-in supervisor controls.
- Designed evidence-first reporting with claim verification, contradiction preservation, grounding status, critic/counter-argument sections, coverage reports, and no silent evidence rewriting.

### Backend/platform engineering-focused version
- Built a FastAPI service with request validation, body/concurrency caps, bearer-token protection, bounded result caching, and PostgreSQL-authoritative persistence.
- Enforced runtime limits, retry policies, model routing, free-provider guards, structured events, and secret-safe logging through a reusable execution harness.
- Delivered reproducible container packaging and validated build, runtime identity, health endpoints, and cleanup with explicit images and digests.
- Verified release quality with pytest, Ruff, strict MyPy, dependency scans, image scans, and disposable-PostgreSQL integration evidence.

---

## C. Skills Demonstrated

| Category | Skills actually demonstrated |
|---|---|
| Agentic AI | Bounded orchestration, multi-agent roles, replanning, evaluation/reflection, typed agent messages, tool budgets, parallel execution limits, advisory critic |
| Python/backend | Python 3.11–3.13, Pydantic v2, asyncio, FastAPI, Uvicorn, SQLAlchemy, httpx, structlog |
| APIs | REST endpoints, OpenAPI, bearer auth, request validation, 413/422/429 behavior, bounded caching |
| Database | PostgreSQL schema design, versioned migrations, JSON snapshot aggregates, row-lock write serialization, checkpoints/recovery |
| Docker | Multi-layer Dockerfile, `.dockerignore`, non-root user, healthchecks, Compose profiles, loopback publishing |
| Security | Secret redaction, SSRF guard, free-model guard, pip-audit, Trivy, Docker Scout, GitGuardian evidence |
| Testing | pytest, fake transports, disposable PostgreSQL fixtures, focused/regression suites, Ruff, MyPy strict |
| Reliability | Budgets, timeouts, bounded retries, normalized failures, metrics registry, readiness snapshot |
| DevOps | `uv.lock`, reproducible builds, GitHub Actions quality gates, local scan evidence, deployment runbook |

---

## D. Project Summary

### One-line description
A bounded, evidence-first agentic research engine with FastAPI, PostgreSQL persistence, reproducible Docker packaging, and verified recovery tooling.

### Short portfolio description
Agentic Deep Research coordinates planning, research, analysis, evaluation and reporting through a bounded state graph. It keeps claims traceable to evidence, defaults to deterministic offline operation, persists resumable sessions in PostgreSQL, and includes verified container, security and recovery evidence.

### LinkedIn project description
Built Agentic Deep Research, a Python/FastAPI system that runs bounded multi-agent research workflows with evidence provenance, runtime budgets, PostgreSQL checkpoints, reproducible Docker packaging, and cross-instance backup/restore validation. Default operation is offline and free; live provider use is opt-in.

### GitHub repository description
Bounded, evidence-first agentic research orchestration with FastAPI, PostgreSQL persistence, reproducible Docker packaging, and verified validation evidence.

---

## E. Achievement Metrics — Verified Only

| Metric | Verified value |
|---|---|
| Full suite (current verified run) | See [README.md test results table](../README.md) — latest dated local run with PostgreSQL + pgvector; no count hardcoded here |
| Locked runtime dependencies scanned | 32; 0 known vulnerabilities |
| Critical vulnerabilities after rebuild | 0 in both Trivy and Docker Scout |
| High findings after rebuild | Residual High findings remain unresolved; see [SECURITY_SCAN_SUMMARY.md](SECURITY_SCAN_SUMMARY.md) for the latest recorded scan |
| Final image | non-root uid 10001; size depends on the digest-pinned build — see deployment evidence |
| Cross-instance restore | 2 sessions, exact payload and schema match |
| Backup integrity | 3,977 bytes, SHA-256 `210f0a89c40c38745baef6d81620aa934f9a331793ddb7b0b6e6650b7dd996d4` |
| Delivery (historical) | PR #19 merged into `main` at `85041af765920dcf07fde48d99bb8b380485c08d` |
| Current baseline | See `git log -1` and `git status` for the checked-out commit and working tree; the PR list below is historical |

If a metric is not in this table, do not state it.

### What is merged now (2026-11-28)

- **#22** — Tavily-first live search with auditable provider provenance.
- **#23** — H1 honest offline demo labelling, demo/live Compose profile and M10 `agent_mode`.
- **#24** — Persistence error mapping, typed DB statuses, DB URL authority split and Compose DB env wiring.
- **#25** — Alembic baseline migrations and grouped Dependabot updates.
- **#26** — H5 fail-closed claim verification, engine disposal and 23505 confirmation.
- **#27** — README/dashboard test-count pointers instead of hardcoded UI counts.
- **#30** — M11 grounded RAG (merged/done): PostgreSQL + pgvector, Alembic revision `0002`, citation-preserving chunks and grounded context. `ADR_RAG_ENABLED` defaults to `false`; see [docs/RAG.md](RAG.md).

M11 RAG (PR #30) is **merged/done**. It is off by default (`ADR_RAG_ENABLED=false`)
and claims backed by retrieved chunks are still verified by the H5 claim verifier,
never auto-marked verified. Configuration and recovery steps are in [docs/RAG.md](RAG.md).

---

## F. Recruiter Explanation
"This is a project that shows how an AI research assistant can be made careful
instead of just clever. It breaks a question into steps, keeps track of where
every claim came from, stops when limits are reached, and saves progress so a run
can be resumed. It runs offline by default, so interviews do not depend on paid
APIs or internet access. I also validated the packaging and recovery side, not
just the AI demo."

---

## G. Technical Explanation
"At the core is a Python orchestrator that enforces a research state graph.
Specialized agents plan, execute tools, evaluate evidence gaps and generate a
cited report. Reliability is handled by a harness with budgets and bounded retries;
PostgreSQL stores versioned session snapshots; FastAPI exposes submission and
lookup. The container is reproducible through a digest-pinned base and `uv.lock`.
Security was validated with dependency and image scanners: one Critical build-tool
CVE was fixed, while High OS-package findings remain and are documented."

---

## H. Interview Positioning

| Role | How to position |
|---|---|
| Agentic AI Engineer | Emphasize state graph, bounded autonomy, typed messages, specialist coordination, replanning from gaps and no silent evidence rewriting. |
| AI Engineer | Emphasize provider-neutral gateway, free-model guard, evaluation/reflection, evidence pipeline and offline deterministic behavior. |
| Python Developer | Emphasize Pydantic contracts, async orchestration, strict MyPy, pytest strategy and clean module boundaries. |
| Backend Engineer | Emphasize FastAPI validation, auth, caching, PostgreSQL persistence, migrations, concurrency caps and normalized failures. |
| AI Platform Engineer | Emphasize Docker reproducibility, CI quality gates, scan evidence, budgets, observability and recovery validation. |

Do not imply that this single project proves production experience or every role
requirement. Use it as evidence of engineering judgment and breadth.
