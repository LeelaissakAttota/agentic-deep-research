# Component 3 — Agent Orchestration Engine (Planning · Research · Analysis · Evaluation · Report)

Scope: box copy, not laptop (wt primary; same on main unless noted).

## Trace
`ResearchApplication.submit` (`api/research_service.py:483`) → `_build_orchestrator` (agent selection `:821-860`, `:957-960`, `:1075-1094`) → `MasterResearchOrchestrator.start_research` (`core/orchestration/master_research_orchestrator.py:196`) → iterations `_execute_iteration` (`:474`) → `_execute_research_tasks` (`:549`, bounded by `BoundedTaskExecutor` `parallel.py:31`) → evaluation → report → checkpoint to PostgreSQL after each phase (`:205,235`, via `session_repository.save_session` `persistence/sqlalchemy_repository.py:334`). Resume: `resume_research` (`:419`), guarded by `_assert_resume_ownership` (`research_service.py:607-623`, wt only).

| Agent | Implementations | Mode selection | Status | Wired? | Class |
|---|---|---|---|---|---|
| Planning | `DeterministicPlanningAgent` (`planning_agent.py:89`), `LlmPlanningAgent` (`llm_agents.py:84`) | LLM only when `agentic` (`research_service.py:1002-1007`) | EXISTS-COMPLETE | YES | VERIFIED |
| Research | `ResearchAgent` ABC (`research_agent.py:11`); `LiveResearchAgent` (`live_research_agent.py:65`, tool calls over the registry); offline `demo.agent.DeterministicResearchAgent` | `research_mode` `offline` (default, `core/config.py:127`) vs `live` | EXISTS-COMPLETE | YES | VERIFIED |
| Analysis | `DeterministicAnalysisAgent` (`analysis_agent.py:43`), `LiveAnalysisAgent` (`live_analysis_agent.py:110`) | live + gateway | EXISTS-COMPLETE | YES | VERIFIED |
| Evaluation | `DeterministicEvaluationAgent` (`evaluation_agent.py:112`), `LlmEvaluationAgent` (`llm_agents.py:220`) | agentic | EXISTS-COMPLETE | YES | VERIFIED |
| Report | `DeterministicReportAgent` only (`report_agent.py:78`, `generate_report` `:104`, 285 lines, CC 45); integrates the verification package (critic, fact check, contradictions, citations, grounding guard) | always deterministic composition; **no LLM report writer** | EXISTS (deterministic composer) | YES | VERIFIED |
| Safety supervisor | `SafetySupervisor` (`supervisor.py:104`), permission matrix, cancellation token | used by orchestrator, control runtime | EXISTS | YES | VERIFIED |
| Specialist delegation | `core/agents/coordination.py` (168 LOC, `SpecialistRegistry`) | — | ORPHANED (0 src importers; 1 test) | NO | VERIFIED |
| Shim | `core/agents/deterministic_research_agent.py` re-exports `demo.agent` | — | DEAD (compat shim, 0 src importers) | NO | VERIFIED |

## Tests
`test_orchestrator.py`, `test_agentic_agents.py`, `test_agent_communication.py`, `test_bounded_parallel_orchestration.py`, `test_parallel_research_tasks.py`, `test_parallel_model_execution.py`, `test_live_analysis_agent.py`, `test_safety_supervisor.py`, `test_deterministic_research_agent.py`. Presence VERIFIED; results NOT VERIFIED.

## Gaps vs architecture
1. **Default run is deterministic/offline.** The API docstring says "zero-network deterministic research run" (`api/main.py:594`). Real multi-agent LLM behaviour needs `research_mode=live` plus an OpenRouter key.
2. **F-10 (MEDIUM, still open):** `agentic` checks only `openrouter_api_key` (`research_service.py:1006-1007`). The native Anthropic/Gemini/OpenAI gateways (wt-only `models/providers/*`) cannot drive agentic mode.
3. Report agent has no LLM synthesis. The architecture's "Report Agent" exists only as a template composer (acceptable, but note it).
4. **State/recovery:** checkpoint and resume exist (PG). Control-plane runs, pending approvals and logs are **in memory only** (`control/runtime.py:525`) and are lost on restart.
5. `master_research_orchestrator.py` is 1,198 LOC and `research_service.py` is 942 LOC (`submit` CC 30): complexity hot spots.
