# Token tracking, cost estimate and per-run budget (Step 5)

Every metered model call is attributed to the agent that made it (planner, researcher
(tool choice), analyst, evaluator, reporter, verifier, plus learning/assistant helpers).
The finished report carries `token_usage`:

```json
{"rows": [{"agent": "planner", "model_id": "openrouter/x:free", "calls": 2, "prompt_tokens": 900,
           "completion_tokens": 120, "total_tokens": 1020, "cost_usd": 0.0, "price_source": "free"}],
 "calls": 2, "total_tokens": 1020,
 "cost": {"status": "estimated", "total_usd": 0.0, "currency": "USD", "catalog_version": "0-empty"},
 "budget_usd": null}
```

Only counts and model ids are stored - never prompts, replies or keys. The dashboard
report view shows the same rows as a "Token usage and cost per agent" table.

## Pricing table (offline, configurable)
`DEEP_RESEARCH_COST_CATALOG_PATH` (default `config/price_catalog.json`):

```json
{"schema_version": 1, "version": "2026-12-local", "as_of": "2026-12-04", "currency": "USD",
 "prices_per_million_tokens": {"openai/gpt-4o-mini": 0.6},
 "free_models": ["llama3"]}
```

* model ids ending in `:free` and ids in `free_models` cost **0**;
* other models use `prices_per_million_tokens` (blended USD per 1M tokens);
* a model with no price is **unknown** (`cost.status` = `partial`/`unknown`) - never guessed.

## Per-run budget
`DEEP_RESEARCH_COST_HARD_CAP_USD` (0 = off, default). When set:
1. at submission the worst case is pre-reserved (existing P8-06 behaviour);
2. **new:** before every model call the run's known spend is checked; once it reaches the
   cap the call is refused with a `BUDGET` failure - the same run-level stop the token
   budget (`DEEP_RESEARCH_MAX_TOKENS_TOTAL`) uses. Agents fall back to their deterministic
   path or the run stops; unverified claims stay unverified (H5).
Unknown prices cannot be counted; use the token budget as the hard backstop for them.

## PostgreSQL ledger (optional)
`DEEP_RESEARCH_TOKEN_USAGE_STORE=postgres` writes the rows to `adr_run_token_usage`
(tenant-owned, strict RLS). The table only exists after Alembic revision
`0006c_run_token_usage` - **separate patch, needs owner approval**. Without it the run still
completes and the report says `persist_error: "table_missing"`.
