# Component 5 — Evidence Engine (Claims · Sources · Verification)

Scope: box copy, not laptop (wt primary).

| Part | Modules | Behaviour | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Domain models | `evidence/claim.py` (36 LOC), `evidence/source.py`, `evidence/evidence.py`, `evidence/scoring.py` (169, domain credibility table) | Pydantic models used by agents, memory and persistence contracts | EXISTS-COMPLETE | YES (6+ importers each) | 12 / 4 / 4 / 4 test files | VERIFIED |
| `evidence/citation.py` | Citation model (33 LOC) | — | ORPHANED (0 importers; the citation logic lives in `report_agent._CitationBuilder` `:532` and `verification/citation_verification.py`) | NO | 1 | VERIFIED |
| Verification pipeline | `verification/` (16 modules; 3,752 LOC with `evidence/`): `claim_evidence_map` (429), `fact_check` (300), `critic` (362), `contradictions` (239), `citation_verification` (213), `grounding_guard` (266), `source_credibility`, `freshness`, `source_dedup`, `coverage`, `quality_evaluation`, `charts`, `live` | called in sequence by `DeterministicReportAgent.generate_report` (`report_agent.py:157-422`), each step in its own `try/except` (13 handlers) | EXISTS-COMPLETE | YES (report agent) | 17 test files (claims, citations, verification, grounding, critic, contradictions, dedup) | VERIFIED (code) / results NOT VERIFIED |
| Claim verification policy | `verification/claim_verification_policy.py:31-50` | lexical/offline verdicts stay advisory; only `llm:` methods can block | EXISTS | YES | yes | VERIFIED |
| Live citation re-fetch | `verification/live.py:34` | off by default ("live citation verification is not enabled") | EXISTS (opt-in) | YES | 2 | VERIFIED |

## Persistence
Claims, sources and verification results live **inside the report JSON** in `research_sessions.payload` (TEXT, `alembic/versions/0001_baseline.py:32-39`). There are **no normalized claim/source/evidence tables**. Cross-run queries (KG, memory) re-parse report JSON.

## Gaps
1. Verification is **advisory by default**. Failures are swallowed per step, and offline verdicts never block. That fits "honesty labels" but is not a hard verification gate.
2. No relational evidence store, so traceability queries rely on JSON parsing (P2 "evidence coverage and traceability").
3. Duplicate citation models (`evidence/citation.py` orphan vs report-agent builder).
4. Hot spots: `report_agent.generate_report` CC 45 / 285 lines; `quality_evaluation.build_quality_evaluation` CC 41; `coverage_markdown` CC 35.
