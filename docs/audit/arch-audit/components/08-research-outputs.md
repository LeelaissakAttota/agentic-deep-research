# Component 8 — Research Outputs: Evidence-backed reports · Citations · Export

Scope: box copy, not laptop.

| Part | Modules | Behaviour | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Report | `DeterministicReportAgent.generate_report` (`core/agents/report_agent.py:104`) | Markdown + structured report with verification sections | EXISTS-COMPLETE | YES | orchestrator/report tests | VERIFIED |
| Citations | `report_agent._CitationBuilder` (`:532`), `verification/citation_verification.py`, `rag/grounding.py` | numbered citations bound to evidence ids; verification advisory | EXISTS-COMPLETE | YES | 4+ files | VERIFIED |
| Export | `export/__init__.py` (613 LOC): md, json, pdf (fpdf2), docx, pptx, charts PNG (`:24-28,396`) | `export` extra; callers `control/api.py:178` (`/control/runs/{id}/export`), CLI, dashboard, `assistant/share.py` | EXISTS-COMPLETE | YES (control/dashboard/CLI) | `test_export.py` (+3) | VERIFIED |
| Artifact store | `scale/storage.py` (S3/MinIO else local folder) | `POST /control/runs/{id}/artifacts`; S3 failures fall back to local (F-15, REPORTED) | EXISTS (opt-in) | YES | `test_scale_storage.py` | VERIFIED code / F-15 REPORTED |
| Shares | `assistant/share.py`, `control/api.py:409-443` (`/share/{id}` public link) | time-limited share links | EXISTS (not in architecture) | YES | `test_share_expiry.py`, `test_assistant_share.py` | VERIFIED |
| Tenant export/delete | `tenancy/service.py` `export_tenant`/`delete_tenant` | — | ORPHANED (0 callers, F-14; Feature 17) | NO | `test_tenancy.py` (SQLite, S-12) | VERIFIED |

## Gaps
1. Export is **not exposed on the public research API**, only on the control API/dashboard/CLI, which have no tenant context.
2. `export.parse` CC 45, `_pptx` CC 34, `chart_png` CC 32: one 613-LOC module with three renderers.
3. Public `/share/{id}` route (`control/api.py:443`) is unauthenticated by design. Review needed if multi-tenant.
