# Real LLM mode (Step 3)

The five agents (planning, research tool choice, analysis, evaluation, report) run on a real model
only when `DEEP_RESEARCH_RESEARCH_MODE=live` **and** a text provider is configured. Configuration is
by environment variable **names** only (values live in your `.env`, never in the repo):

| Provider | Variables | Enabled by `agent_mode=auto`? |
|---|---|---|
| OpenRouter (free-model guarded) | `DEEP_RESEARCH_OPENROUTER_API_KEY`, optional `DEEP_RESEARCH_OPENROUTER_MODEL` | yes |
| Local OpenAI-compatible (Ollama, LM Studio, vLLM) | `DEEP_RESEARCH_LOCAL_BASE_URL`, `DEEP_RESEARCH_LOCAL_MODEL`, optional `DEEP_RESEARCH_LOCAL_API_KEY` | yes |
| OpenAI / Anthropic / Gemini (paid) | `DEEP_RESEARCH_OPENAI_API_KEY` / `DEEP_RESEARCH_ANTHROPIC_API_KEY` / `DEEP_RESEARCH_GEMINI_API_KEY` | **no** - also needs `DEEP_RESEARCH_AGENT_MODE=llm` |

Precedence when several are set: OpenAI, Anthropic, Gemini, local, OpenRouter.
`DEEP_RESEARCH_AGENT_MODE=deterministic` always disables the LLM agents.

Safety properties:
- Every LLM decision falls back to the deterministic agent on timeout, invalid JSON or provider error.
- The LLM report agent only *adds* an "Executive summary (LLM-written, citation-checked, advisory)"
  section. Each sentence must cite a numbered source of the same report and be relevant to it
  (`verification/llm_citation_guard.py`); other sentences are dropped and only counted. Claims,
  citations and H5 claim verification are never changed by the model.
- Tests never call a provider: they use in-process fake gateways.

HITL state: `DEEP_RESEARCH_HITL_STORE=file` (default) or `postgres` (needs Alembic `0006b_hitl_state`,
which requires owner approval; without it the control service refuses to start rather than
silently using files).
