# Phase 1 Independent Architecture Review Report

Date: 2026-12-01 · Branch: `adr-completion-integration` · Baseline: `e6d78cc`
Reviewer: OpenCode (sole technical reviewer). Read-only: no source, schema, dependency, or CI changes.

## 1. Executive verdict

**APPROVED WITH REQUIRED CORRECTIONS.** The seven Phase 1 documents are internally consistent and correctly identify most gaps, but several claims need tightening, one security blocker must be resolved before Phase 3, and the implementation sequence must be corrected (F8/F9 scheduled too early). Implementation may proceed only after the required corrections in `PHASE1_FINDINGS_AND_GAPS.md` are applied and re-reviewed.

## 2. Scope and methodology

Reviewed all seven Phase 1 deliverables against actual source: `src/deep_research/**`, `alembic/versions/*`, `pyproject.toml`, `.github/workflows/quality.yml`, tests, and prior verified evidence (Ruff/MyPy/full suite 2079 passed). Every capability claim was checked against source.

## 3. Seven-document consistency

- All seven documents agree on: self-hosted-first, one codebase, two profiles, PostgreSQL-only, provider-neutral gateway, ArtifactStore abstraction, exact pgvector search, deferred HNSW/NAS/multi-tenant/SaaS.
- `NINE_FEATURE_CAPABILITY_MATRIX.md` correctly classifies F1–F4, F5, F6, F7, F9 as NOT IMPLEMENTED and F8 as PARTIALLY IMPLEMENTED — verified against source (no native adapters, no tenant code, no HNSW in pgvector, no NAS adapter, no SaaS provisioning).
- `AI_PROVIDER_ARCHITECTURE.md` correctly notes OpenRouter + local OpenAI-compat only; native providers missing.
- `MULTI_TENANT_ARCHITECTURE.md` correctly states NOT IMPLEMENTED and lists required design.
- Minor inconsistency: `NINE_FEATURE_IMPLEMENTATION_PLAN.md` schedules Stream E (F8) and Stream F (F9) without explicit dependency gates; see revised sequence.

## 4. Feature-by-feature review (F1–F9)

| Feature | Reported | Verified | Evidence | Blockers |
|---|---|---|---|---|
| F1 OpenAI | Not implemented | Confirmed | No `OpenAIModelGateway` or SDK in `src/`; `grep openai` empty | SDK dep, policy on paid usage |
| F2 Anthropic | Not implemented | Confirmed | No Anthropic adapter | SDK dep |
| F3 Gemini | Not implemented | Confirmed | No Gemini adapter | SDK dep |
| F4 Subscriptions | Not implemented | Confirmed | No subscription connectors; Reddit OAuth is source-tool only | Official path unknown |
| F5 HNSW | Not implemented | Confirmed | No `hnsw`/`ivfflat` in RAG (only Chroma memory) | Recall evidence, migration |
| F6 NAS | Not implemented | Confirmed | No `NASArtifactStore`/NFS/SMB in `src/` | Mounted-volume tests |
| F7 Multi-tenant | Not implemented | Confirmed | No tenant/org/RLS/OIDC classes in `src/`; migrations only 0001/0002 | Security blocker (see §6) |
| F8 Multimodal | Partial | Confirmed | `tools/ocr.py`, `media/frames.py`, `media/transcribe.py`, `tools/image_tool.py`, `tools/youtube_tool.py` exist; engines unverified in CI | Engine availability |
| F9 SaaS | Not implemented | Confirmed | Docker self-hosted only; no provisioning/quota/worker code | Depends on F7 |

## 5. Multi-tenant security assessment (highest risk)

**Status: NOT IMPLEMENTED — design only.** Required corrections before implementation:
- Define a non-superuser application DB role and `SET LOCAL` tenant context with pool reset verification.
- RLS policies + FORCE RLS where appropriate; application-level authorization in addition.
- Tenant-aware storage paths, RAG/vector filters, cache keys, job context.
- RBAC (Owner/Admin/Researcher/Viewer), OIDC SSO, audit logs, export/deletion.
- Cross-tenant denial tests across every path (API, query, vector, file, job, cache, report).
- **BLOCKER:** No migration or test for RLS; must not proceed to SaaS claims without these.

## 6. Dependency and parallelization

- F8 and F9 are scheduled too early relative to provider (F1–F3) and tenant-security (F7) foundations. F8 depends on provider + storage + job contracts; F9 depends on verified F7.
- Revised sequence in `PHASE1_REVISED_IMPLEMENTATION_SEQUENCE.md`.

## 7. Risk register (summary)

| Risk | Severity | Feature |
|---|---|---|
| Cross-tenant data leakage | BLOCKER | F7 |
| HNSW recall below 0.95 | HIGH | F5 |
| Paid API usage without consent/cost controls | HIGH | F1–F3 |
| Subscription misuse (terms violation) | HIGH | F4 |
| Unverified media engines in production | MEDIUM | F8 |
| SaaS claims without real infra validation | HIGH | F9 |
| Migration/backfill for tenant columns | HIGH | F7 |

## 8. Required corrections

See `PHASE1_FINDINGS_AND_GAPS.md`. Key: add RLS/migration/test plan, gate F8/F9 behind F7, define paid-usage consent, define HNSW benchmark dataset and rollback, define NAS mounted-volume test strategy, define provider capability matrix per model.

## 9. Final recommendation

**APPROVED WITH REQUIRED CORRECTIONS.** No unresolved architectural blockers at the design level, but F7 security and the sequencing corrections must be addressed before implementation. Approval of this review does not authorize implementation.
