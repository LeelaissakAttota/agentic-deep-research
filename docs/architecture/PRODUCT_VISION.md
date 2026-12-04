# Agentic Deep Research — Product Vision

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Status: **approved-by-evidence draft** (Session 1 baseline `e6d78cc`; finalized in Phase 1 after implementation).

## 1. Mission

Agentic Deep Research (ADR) is a **free, open-source, self-hosted-first research platform** that turns a research objective into a bounded, auditable, cited report. Users install and operate ADR on their own computer, server, or company infrastructure and retain control of their data, AI providers, credentials, database, and storage.

ADR is explicitly **not** a mandatory centralized cloud service. Any hosted deployment is optional and operator-controlled.

## 2. Product principles

1. **Self-hosted first.** Docker Compose and native installation are first-class; localhost binds and non-root containers are the default posture.
2. **User-controlled everything.** Providers, credentials, PostgreSQL, pgvector, and file/object storage are configured by the operator. No hidden remote dependency and no silent fallback to a different persistence backend.
3. **Bounded, inspectable autonomy.** A validated 9-state workflow, explicit iteration/tool/token budgets, timeouts, emergency stop, deterministic fallbacks, and an opt-in human approval gate. Every LLM decision is logged with a reason; advisory verification never rewrites evidence.
4. **Evidence before claims.** Reports carry source provenance, claims, citations, and conservative fail-closed verification labels. Absence of evidence is reported, not invented.
5. **PostgreSQL-only persistence.** The supported relational database and RAG backend is PostgreSQL with pgvector. SQLite is banned in code and lint rules; there is no silent local-file fallback.
6. **Honest maturity.** Implemented-and-verified, implemented-but-unverified, partial, blocked, and deferred features are documented separately. Documentation claims must be traceable to source or an executed gate.
7. **Safe delivery.** No commit, push, tag, PR, merge, deployment, or release occurs without separate explicit owner approval.

## 3. Target users

- **Individuals:** install locally (native or Docker Compose), use free/local models and their own API keys, keep research data on their machine.
- **Teams and enterprises:** run ADR inside their own network against their own PostgreSQL/object storage, with scoped API tokens, project-scoped submissions, and opt-in approval controls.

## 4. Product capability scope

| Area | Scope in this release |
|---|---|
| Research workflow | Planning, research, analysis, evaluation, report generation, orchestrated state graph with recovery checkpoints |
| RAG | Optional, opt-in ingestion/chunking/embeddings, hybrid lexical+vector retrieval, grounded citations, PostgreSQL+pgvector or explicit local index with reported backend |
| Image/video | Image and document ingestion, OCR (optional engine), video frame extraction, transcript/caption extraction, bounded and SSRF-protected downloads |
| Dashboards/reporting | Streamlit dashboard, charts/analytics, report view, PDF/DOCX/PPTX/HTML exports (optional extras) |
| AI providers | Provider-neutral gateway with local OpenAI-compatible endpoints and external APIs; free-model guard and conservative fallback policy |
| Storage | PostgreSQL for authoritative state; local filesystem and S3-compatible object storage adapters for artifacts; remote PostgreSQL via configuration |
| Security | Token auth, project isolation, secret detection/redaction, input validation, SSRF guard, prompt-injection framing, non-root containers, dependency policy |
| Quality | Pytest, Ruff, strict MyPy, real-PostgreSQL integration tests, CI gates, advisory dependency audit |

## 5. Explicit non-goals and deferred items

- A mandatory hosted/SaaS version, automatic telemetry, or centralized account system.
- Removed 2026-12-04 (U-5 approved): Feature 13 Multi-Tenant SaaS, 14 SSO & RBAC expansion, 17 Audit & Compliance expansion, 18 org-admin console. Existing security controls, tenant-bound token mode, the Streamlit dashboard and the Control API are kept.
- Scraping private browser sessions or bypassing provider terms. A ChatGPT Plus or Claude Pro subscription does **not** imply API access; unsupported subscription integrations are documented, not fabricated.
- Speculative provider integrations without a concrete requirement and a supported interface.
- Replacing PostgreSQL with SQLite, or adding a persistence backend that silently loses data.
- Production HNSW/approximate retrieval without recall and latency evidence.
- Claiming "production-ready" while critical security, isolation, or deployment gaps remain.

## 6. Quality attributes

- **Correctness:** deterministic fallbacks and fail-closed guards over silent success.
- **Security:** least privilege, no raw secret values in errors/logs/metadata, bounded inputs and downloads.
- **Maintainability:** modular packages, typed contracts, lint/typecheck gates, checked-in forward-only migrations.
- **Verifiability:** source-and-gate evidence, exact commands and counts in validation reports, environment limitations recorded accurately.

## 7. Delivery boundary

This vision describes the product, not a claim that every item is shipped. Current implementation status is tracked in [`CAPABILITY_MATRIX.md`](../project/CAPABILITY_MATRIX.md) and the gap plan in [`IMPLEMENTATION_GAP_PLAN.md`](../project/IMPLEMENTATION_GAP_PLAN.md).
