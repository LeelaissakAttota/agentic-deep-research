# Known Limitations

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

Last updated: 2026-12-01 (integration branch `adr-completion-integration`).

## Implemented but not verified (environment-dependent)

- Live OpenRouter/vision/STT calls (no API keys in this environment).
- Streamlit dashboard execution in a browser.
- PDF/DOCX/PPTX export execution (optional extras not installed in CI by default; available via `export` extra).
- OCR engine tests (no OCR engine installed in CI).
- Video frame/transcript extraction with real ffmpeg/PyAV/Whisper.
- MinIO / S3 / Redis / Neo4j live services.
- Native installation end-to-end on a clean machine.
- MyPy `altair`/`pandas` resolution in environments without the dashboard extra (mitigated by ignore-missing-imports override).

## Partially implemented

- Human approval gate and safety supervisor (opt-in, off by default).
- Adaptive gap-driven iterations (opt-in, default 0).
- Routed multi-provider gateway (exists, used only in tests).
- OIDC/SSO: removed (Feature 14, U-5 approved 2026-12-04). No OIDC code remains; authentication is static bearer tokens with optional server-side tenant binding.
- Dependency audit as a release-blocking gate (CI job added; network-dependent).
- RAG/media CI coverage (optional-features job added).

## Not implemented (deferred)

- Direct OpenAI / Anthropic / Google Gemini adapters.
- Paid API usage.
- Subscription/application integrations (ChatGPT Plus, Claude Pro, etc.).
- Local chat providers beyond OpenAI-compatible endpoints (Ollama/LM Studio/llama.cpp supported via the local gateway).
- HNSW / approximate pgvector retrieval (exact search only; no migration without evidence).
- Dedicated NAS / external-drive adapters.
- Revised: Features 13 Multi-Tenant SaaS, 14 SSO & RBAC expansion, 17 Audit & Compliance expansion and 18 org-admin console are removed from scope and code (U-5). Core F7 tenant-isolation code (exists, uncommitted, pending independent review + owner acceptance), tenant-bound token mode, Streamlit dashboard and Control API are kept.
- Public deployment and hosted URL.
- Physical full-cluster restore (logical + PITR verified).

## Container image

- 53 High Trivy findings remain in the Debian 13 base (0 Critical). No upstream fix available; documented residual risk with compensating controls. "Zero vulnerabilities" is not claimed.

## Test suite

- 2075+ passed, 9 skipped in the final run (optional extras / engines / live network / external services / platform).
- PostgreSQL integration tests ran against the configured test database (pgvector 0.8.7).
