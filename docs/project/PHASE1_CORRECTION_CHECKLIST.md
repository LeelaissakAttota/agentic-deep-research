# Phase 1 Correction Checklist

## BLOCKER (must resolve before implementation)

- [ ] **F7 security implementation plan** — Add tenant model, RLS policies, non-superuser app role, `SET LOCAL` context, pool reset verification, app-level authorization, cross-tenant test suite. (MULTI_TENANT_ARCHITECTURE.md)

## HIGH (resolve during Phase 2–3)

- [ ] **Paid-usage policy** — Owner decision on paid API usage, cost controls, consent, per-tenant credentials. (AI_PROVIDER_ARCHITECTURE.md)
- [ ] **HNSW benchmark evidence** — Representative dataset, recall≥0.95, migration+rollback, exact fallback. (DUAL_DEPLOYMENT_ARCHITECTURE.md)
- [ ] **F9 gating** — F9 cannot start until F7 tests pass. (NINE_FEATURE_IMPLEMENTATION_PLAN.md)
- [ ] **F8 engine classification** — Classify OCR/video/STT as implemented-but-needs-validation; env-gated tests.

## MEDIUM (resolve during Phase 4)

- [ ] **F4 subscription unsupported status** — Document as unsupported unless official path found.
- [ ] **F6 NAS test strategy** — Mocked + env-gated mounted-volume tests.
- [x] **Per-model capability discovery** — Add capability declaration to `ModelGateway` or adapter metadata.
- [x] **F8 async job contract** — Design job lifecycle, retry, cancellation, resource limits.

## LOW / INFORMATIONAL

- [ ] **Unused mypy override sections** — Remove stale entries from pyproject.
- [ ] **Docker CVE re-scan trigger** — On base digest/lockfile change.

## Verification of completion

Each item checked only when evidence (source + test) exists. No item may be checked on documentation alone.
