# Roadmap → Code Map

> Base: `b9f46ac4c917e809973ab606807e8e038a47d1f3` (main, PR #46, 2026-12-05).
> Updated: 2026-12-05. Docs only; no code, migration, dependency, CI or test changes.
> Every path below was checked to exist on this branch (`test -f` / source read). Line
> numbers refer to this base. "DONE" means the code and at least one supporting path
> (code or test) exist on this branch; it does not mean production-hardened,
> live-provider-verified, or free of residual risk. Test counts are not hardcoded
> here — see `README.md` and the GitHub Actions `quality` workflow on `main`.

Status vocabulary:

- **DONE** — implemented, with code and at least one supporting path (code or test) on
  this branch.
- **Partial** — implemented elsewhere on this repo (named worktree) or intentionally
  opt-in with a documented gap.
- **NOT DONE** — not implemented; listed in Future work or as an explicit gap.
- **OUT OF SCOPE (U-5)** — removed from scope by the 2026-12-04 owner decision.

## Architecture map

```
                    ┌──────────────────────────────┐
                    │ API (FastAPI) · CLI · Control │
                    │ API/CLI/UI; bearer + tenant  │
                    └───────────────┬──────────────┘
                                    │
                    ┌───────────────▼──────────────┐
                    │ MasterResearchOrchestrator   │
                    │ 9-state graph, checkpoints   │
                    └───┬────┬────┬────┬────┬──────┘
              Planning  │    │    │    │    │  Report
                        ▼    ▼    ▼    ▼    ▼
                 Planning Research Analysis Evaluation
                  Agent   Agent   Agent     Agent
                        │    │    │    │    │
                        └────┴────┴────┴────┴──────┐
                             Evidence Engine       │
                             (claim/evidence map,  │
                              scoring, contradiction│
                              coverage, dedup)     │
                             ▼                    ▼
                    HITL step gate        PostgreSQL + pgvector
                    (opt-in)              (RLS under adr_app)
```

| Box | Code path | Entry / notes |
|---|---|---|
| Planning Agent | `src/deep_research/core/agents/planning_agent.py`, `llm_agents.py` | `LlmPlanningAgent` / `DeterministicPlanningAgent` |
| Research Agent | `src/deep_research/core/agents/research_agent.py`, `live_research_agent.py`, `deterministic_research_agent.py` | LLM tool loop or deterministic fallback |
| Analysis Agent | `src/deep_research/core/agents/analysis_agent.py`, `live_analysis_agent.py` | `AnalysisAgent` implementations |
| Evaluation Agent | `src/deep_research/core/agents/evaluation_agent.py`, `llm_agents.py` | `EvaluationAgent` implementations |
| Report Agent | `src/deep_research/core/agents/report_agent.py`, `llm_report_agent.py` | Template/LLM report |
| Evidence Engine | `src/deep_research/evidence/evidence.py`, `claim.py`, `scoring.py`; `src/deep_research/verification/coverage.py`, `claim_evidence_map.py`, `contradictions.py`, `source_dedup.py` | Claim-to-evidence mapping, credibility, contradictions, coverage, dedup |
| HITL | `src/deep_research/core/orchestration/step_gate.py`, `src/deep_research/control/pg_state.py` | Opt-in approval; off by default |
| PostgreSQL | `src/deep_research/persistence/sqlalchemy_repository.py`, `migrations.py`, `src/deep_research/tenancy/db.py`; `alembic/versions/` | Sole authoritative store; RLS under `adr_app` |
| API / CLI / UI | `src/deep_research/api/main.py`, `api/research_service.py`, `cli.py`, `dashboard/app.py` | REST/CLI/Streamlit; dashboard is a product UI, not a monitoring stack |

## P1 — Foundation & Security (P0-1 … P0-6)

| Item | Status | Code path | Test path |
|---|---|---|---|
| P0-1 · F-02 — tenant-scoped prior-work RAG and auto-index | DONE | `src/deep_research/api/research_service.py:503-514, 572-576` (`build_grounded_service(tenant_id=…)`); `src/deep_research/rag/service.py:113-126` | `tests/unit/test_p0_cross_tenant_isolation.py:113-171` |
| P0-1 · F-04 — resume ownership / `session_tenant_id` | DONE | `src/deep_research/api/research_service.py:629-637, 664` (`_assert_resume_ownership`) | `tests/unit/test_p0_cross_tenant_isolation.py:188-218, 275-418`; `tests/unit/test_f7_api_isolation.py:57-79` |
| P0-2 · F-01 + RLS — tenant context, restricted `adr_app`, RLS policies | DONE | `src/deep_research/tenancy/db.py:41-78`; `src/deep_research/persistence/sqlalchemy_repository.py:306`; `alembic/versions/0005_app_role_and_rls.py`, `0006_p0_2_tenant_context_rls.py`; `scripts/provision_app_role.sql`, `scripts/seed_demo_tenant.py`, `scripts/check_app_role.py` | `tests/integration/test_step2_restricted_role.py`; `tests/integration/test_f7_pg_role_isolation.py`; `tests/integration/test_s13_app_metadata_read.py:55`; `tests/integration/test_seed_demo_tenant.py` |
| P0-3 · F-09 — `PermissionError` → generic 403, no leakage | DONE | `src/deep_research/api/error_handlers.py:178-189` | `tests/unit/test_p0_cross_tenant_isolation.py:418`; `tests/unit/test_p0_2_merged_app_permission.py` |
| P0-4 · F-03 — route-level RBAC | DONE | `src/deep_research/control/api.py` — 8 RESEARCHER routes (`run_mutation`/`research.create`: create, pause, resume, stop, cancel, step approve/reject/retry) and 10 ADMIN routes (`admin_guard`/`provider.configure`: logs, log stream, approvals, audit, artifacts, shares); `src/deep_research/tenancy/rbac.py` + `src/deep_research/tenancy/authz.py` | `tests/unit/test_step2_rbac_routes.py` (route matrix + mutation-checked). Unchanged by design: `/control/health`, GET run reads, loopback-only `/control/clips`, public token-based `/share/{id}`. |
| P0-5 · F-05 — security-event audit logging | DONE | `src/deep_research/tenancy/audit.py` (`record_security_event` / `record_audit`; best-effort, tenant-scoped) wired from `src/deep_research/api/error_handlers.py` (`permission_denied`) and `src/deep_research/api/main.py` (`cross_tenant_denied`, `tenant_auth_rejected`) | `tests/unit/test_p05_audit_events.py`; `tests/integration/test_p05_audit_pg.py` |
| P0-6 · Security E2E — demo/full stack on PostgreSQL + pgvector | DONE | `src/deep_research/api/research_service.py`, `src/deep_research/rag/pg_store.py`, `src/deep_research/core/orchestration/master_research_orchestrator.py` | `tests/integration/test_step6_demo_e2e.py`; `tests/integration/test_phase7_final_integration.py` |
| P0-6 addendum — demo API runtime as restricted `adr_app` (PR #53) | DONE | `docker-compose.yml` (`api-demo` uses the `adr_app` URL + `ADR_DB_REQUIRE_RESTRICTED_ROLE=1`; `migrate` stays owner); `docs/DEMO.md` | `tests/unit/test_demo_compose_roles.py`; `tests/unit/test_step6_demo_stack.py` |

### U-5 removed from scope (2026-12-04)

| Item | Status | Code path | Test path |
|---|---|---|---|
| OIDC / SSO | OUT OF SCOPE (U-5) | None; no OIDC code remains | — |
| Org admin / invitations | OUT OF SCOPE (U-5) | None; `adr_organizations` / `adr_invitations` drop deferred as 0007 | — |
| Public SaaS deployment / SaaS profile (F9) | OUT OF SCOPE (U-5) | None; `render.yaml` is a self-hosted demo blueprint | — |
| Tenant job store (`tenancy/jobs.py`, table `adr_jobs`) | OUT OF SCOPE (U-5) | Removed; drop deferred as migration 0007 | — |

Migration 0007 (drop unused enterprise tables) is **deferred**: it requires a backup
and owner approval, and is not applied. See `docs/MIGRATIONS.md`.

## P2 — Core Research Engine

| Item | Status | Code path | Test path |
|---|---|---|---|
| Planning | DONE | `src/deep_research/core/agents/planning_agent.py`, `llm_agents.py` | `tests/unit/test_autonomous_planner.py` |
| Research | DONE | `src/deep_research/core/agents/research_agent.py`, `live_research_agent.py`, `deterministic_research_agent.py` | `tests/unit/test_deterministic_research_agent.py`; `tests/unit/test_live_research.py` |
| Analysis | DONE | `src/deep_research/core/agents/analysis_agent.py`, `live_analysis_agent.py` | `tests/unit/test_analysis_budget_m3.py` |
| Evaluation | DONE | `src/deep_research/core/agents/evaluation_agent.py`, `llm_agents.py` | `tests/unit/test_agentic_agents.py` |
| Report | DONE | `src/deep_research/core/agents/report_agent.py`, `llm_report_agent.py` | `tests/unit/test_full_polish.py` (report rendering); `tests/unit/test_agentic_agents.py` (pipeline/evaluator) |
| Orchestration / 9-state graph / checkpoints | DONE | `src/deep_research/core/orchestration/master_research_orchestrator.py`, `runtime/harness.py`, `runtime/budget.py` | `tests/unit/test_bounded_parallel_orchestration.py`; `tests/unit/test_resume_checkpoint.py` |
| Evidence assembly and citations | DONE | `src/deep_research/evidence/evidence.py`, `citation.py`; `src/deep_research/verification/quality_evaluation.py` | `tests/unit/test_citation.py`; `tests/unit/test_evidence.py` |
| HITL step gate (opt-in, off by default) | DONE | `src/deep_research/core/orchestration/step_gate.py`; `src/deep_research/control/pg_state.py` | `tests/integration/test_step3_hitl_pg_state.py` |

The engine is wired and offline-tested. Live paid-LLM calls remain **NOT VERIFIED**
(they require credentials and an explicit product decision; see Future work).

## P3 — Advanced Intelligence

| Item | Status | Code path | Test path |
|---|---|---|---|
| Hybrid RAG: BM25 + vector, RRF fusion | DONE | `src/deep_research/rag/hybrid.py`; `src/deep_research/rag/service.py:108-130` | `tests/unit/test_rag.py`; `tests/unit/test_rag_deep.py` |
| Optional GraphRAG (entity-graph ranking, opt-in `kg`) | DONE (opt-in) | `src/deep_research/rag/kg.py`; `scripts/benchmark_graphrag.py` | `tests/unit/test_graphrag.py` |
| Evidence ranking / credibility scoring | DONE | `src/deep_research/evidence/scoring.py` | `tests/unit/test_evidence.py`; `tests/unit/test_credibility.py` |
| Contradictions, coverage, claim-to-evidence map | DONE | `src/deep_research/verification/contradictions.py`, `coverage.py`, `claim_evidence_map.py` | `tests/unit/test_contradictions.py`; `tests/unit/test_evidence_coverage.py`; `tests/unit/test_claim_evidence_map.py` |
| Source deduplication | DONE | `src/deep_research/verification/source_dedup.py` | `tests/unit/test_source_dedup.py` |
| Benchmarks (pgvector exact, GraphRAG) | DONE | `scripts/benchmark_pgvector.py`, `scripts/benchmark_graphrag.py` | `tests/unit/test_performance_benchmark.py` |
| Offline retrieval-quality numbers — BM25 / vector / hybrid / GraphRAG (PR #48) | DONE | `scripts/eval_retrieval.py`; `docs/benchmarks/RETRIEVAL_EVAL.md` | `tests/unit/test_eval_retrieval.py`; GraphRAG tied hybrid on the fixture and stays opt-in |

## P4 — Performance & Reliability

| Item | Status | Code path | Test path |
|---|---|---|---|
| Benchmark harness | DONE | `src/deep_research/performance/benchmark.py` | `tests/unit/test_performance_benchmark.py` |
| Metrics registry + scrape endpoint | DONE | `src/deep_research/observability/metrics.py` | `tests/unit/test_observability_metrics.py`; `tests/unit/test_metrics_scrape.py` |
| Provider recovery / fallback / reliability | DONE | `src/deep_research/models/provider_recovery.py`; `src/deep_research/tools/reliability.py` | `tests/unit/test_provider_fallback.py`; `tests/unit/test_provider_isolation.py`; `tests/unit/test_live_search_reliability.py` |
| Cost and per-run token accounting | DONE | `src/deep_research/runtime/cost.py`; `src/deep_research/persistence/token_usage_store.py` | `tests/unit/test_cost_estimation.py`; `tests/unit/test_step5_token_cost.py` |
| Checkpoint resume / budget restore | DONE | `src/deep_research/core/orchestration/master_research_orchestrator.py`; `src/deep_research/runtime/harness.py`; `src/deep_research/runtime/budget.py` | `tests/unit/test_resume_checkpoint.py` |
| Read-cache coherence (PostgreSQL-authoritative) | DONE | `src/deep_research/api/research_service.py` cache path | `tests/unit/test_cache_coherence.py` |
| Load smoke test (local, read-only; measured PR #52) | DONE (smoke only, not capacity) | `scripts/load_smoke.py`; `docs/benchmarks/LOAD_SMOKE.md` | `tests/unit/test_load_smoke.py` |
| Failure-recovery tests + audit write rate limit (PR #50) | DONE | `src/deep_research/tenancy/audit.py` | `tests/integration/test_failure_recovery.py`; `tests/unit/test_audit_rate_limit.py` |
| Continuous monitoring / OTel production dashboards | Partial (#51 local monitor) | `scripts/monitor_health.py`; `docs/AUTOMATION.md` | `tests/unit/test_monitor_health.py`; OTel production dashboards still NOT DONE |
| Production monitoring dashboards (Streamlit exists) | NOT DONE (as a monitoring stack) | `src/deep_research/dashboard/app.py` is the product UI, not an ops metrics dashboard | — |

## P5 — Testing & Production Readiness

| Item | Status | Code path | Test path |
|---|---|---|---|
| CI quality gates (ruff, strict mypy, pytest on 3.11/3.12/3.13) | DONE | `.github/workflows/quality.yml` | `tests/unit/test_quality_workflow.py` |
| Alembic head / drift / baseline / no-op downgrade tests | DONE | `alembic/versions/`; `alembic/env.py` | `tests/integration/test_alembic_baseline.py` |
| PostgreSQL integration suite (RLS, persistence, demo, full stack) | DONE | `src/deep_research/persistence/`, `src/deep_research/rag/pg_store.py` | `tests/integration/test_postgres_persistence.py`; `test_tenant_isolation.py`; `test_step6_demo_e2e.py` |
| Docker / security baseline (documented residual findings) | DONE (residual risk documented) | `Dockerfile`; `docker-compose.yml`; `scripts/check_dependency_policy.py` | `tests/unit/test_deployment_architecture.py`; `tests/unit/test_dependency_gate.py` |
| OpenAPI snapshot contract (PR #49) | DONE | `scripts/export_openapi.py`; `docs/api/openapi.json`; `docs/api/control_openapi.json` | `tests/unit/test_openapi_contract.py` |
| Backup / restore (logical + PITR) | DONE (logical + PITR verified); full-cluster physical restore NOT DONE | `src/deep_research/persistence/backup.py`, `persistence/pitr.py` | `tests/unit/test_backup_recovery.py`; `tests/unit/test_pitr_backup.py`; `docs/BACKUP_RESTORE_EVIDENCE.md` |
| A-11 / A-07 acceptance with documented limitations | DONE (accepted with limitations) | `docs/project/A11_A07_FINAL_INDEPENDENT_REREVIEW.md` | — |

## P6 — Automation

| Item | Status | Code path | Test path |
|---|---|---|---|
| CI automation + Dependabot | DONE | `.github/workflows/quality.yml`; `.github/dependabot.yml` | `tests/unit/test_quality_workflow.py` |
| Dependency policy / advisory gate | DONE | `scripts/check_dependency_policy.py` | `tests/unit/test_dependency_gate.py` |
| Security evidence tracking (Trivy / CI evidence files) | DONE | `internal-docs/security-scans/`; `docs/A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT.md` | — |
| Scheduled research runner | DONE | `scripts/scheduled_research.py` | `tests/unit/test_scheduled_research.py`; `docs/AUTOMATION.md` |
| Automated release gating (A-11-F5) | NOT DONE | No release workflow exists; A-11-F5 is NEEDS MORE EVIDENCE | — |
| Continuous monitoring | Partial (#51 local health monitor) | `scripts/monitor_health.py`; `docs/AUTOMATION.md` → “Health monitoring” | `tests/unit/test_monitor_health.py` |
| Load smoke test (local, read-only) | DONE (smoke only) | `scripts/load_smoke.py` | `tests/unit/test_load_smoke.py` |

## Future work (not claimed here)

- NAS / external-drive adapter (`NASArtifactStore`).
- HNSW / approximate pgvector retrieval is merged (FV-04/06/07): optional partial HNSW index on 256-dimension rows with exact search still the default; recall/latency evidence is in `docs/benchmarks/`. Remaining future work: IVFFLAT and production ANN tuning.
- Continuous monitoring and load testing.
- Operational dashboards / OTel production monitoring.
- Live paid-LLM verification (native OpenAI/Anthropic/Gemini gateways exist, opt-in via credentials + policy, and never run in CI).
- Migration 0007 (drop unused enterprise tables) — backup + owner approval required.
- Full-cluster physical restore (logical + PITR verified; physical remains an operator procedure).
- A-11-F5 automatic release enforcement.

## Verification note

The statuses above are claims about this branch only. A path that exists is not proof of
a passing test; every DONE row names a test path that was checked to exist, and the
full-suite result is reported separately in the task gate log. Do not read "DONE" as
"verified in production" or "live paid provider verified".

## Dec 5 2026 roadmap-gap close-out (PRs #48–#53)

| Gap closed | PR | Evidence on this branch |
|---|---|---|
| P1 — demo API runs as restricted `adr_app` (RLS enforced); migrations remain owner | #53 | `docker-compose.yml` (`api-demo` URL + `ADR_DB_REQUIRE_RESTRICTED_ROLE=1`), `docs/DEMO.md`, `tests/unit/test_demo_compose_roles.py`, `tests/unit/test_step6_demo_stack.py` |
| P3 — measured offline retrieval quality (BM25 / vector / hybrid RRF / GraphRAG) | #48 | `scripts/eval_retrieval.py`, `docs/benchmarks/RETRIEVAL_EVAL.md`, `tests/unit/test_eval_retrieval.py`; GraphRAG tied hybrid and stays opt-in |
| P4 — real local load-smoke numbers | #52 | `docs/benchmarks/LOAD_SMOKE.md` (median of 3 runs + max-concurrency run), `scripts/load_smoke.py`, `tests/unit/test_load_smoke.py` |
| P4 — failure-recovery tests and audit write rate limiting | #50 | `tests/integration/test_failure_recovery.py`, `tests/unit/test_audit_rate_limit.py`, `src/deep_research/tenancy/audit.py` |
| P5 — OpenAPI snapshot contract (any route/schema change fails CI) | #49 | `scripts/export_openapi.py --check`, `docs/api/openapi.json` (6 paths), `docs/api/control_openapi.json` (26 paths), `tests/unit/test_openapi_contract.py` |
| P6 — local health monitor for OS schedulers | #51 | `scripts/monitor_health.py`, `docs/AUTOMATION.md` → “Health monitoring”, `tests/unit/test_monitor_health.py` |

These are offline/local measurements and guards, not production or live-provider verification.
