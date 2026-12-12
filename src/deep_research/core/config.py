import os
from typing import Any, Literal, cast

from pydantic import ValidationInfo, field_validator, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from deep_research.runtime.contracts import RuntimeLimits

#: Default POST body cap for the research API (one max-size attachment, not five).
DEFAULT_API_MAX_BODY_BYTES = 32 * 1024 * 1024
#: Simultaneous ``POST /research`` runs before the API returns 429.
DEFAULT_API_MAX_CONCURRENT_RESEARCH = 2
#: P6-08: requests allowed per client per window; 0 disables rate limiting.
DEFAULT_API_RATE_LIMIT_PER_CLIENT = 0
#: P6-08: fixed-window length (seconds) for the per-client limiter.
DEFAULT_API_RATE_LIMIT_WINDOW_SECONDS = 60.0


class Settings(BaseSettings):
    """
    Application settings.
    """

    # Application
    app_name: str = Field(default="Agentic Deep Research")
    environment: str = Field(default="development")
    debug: bool = Field(default=False)
    version: str = Field(default="1.3.0")

    # API. Bind localhost unless the operator opts into another interface.
    # The container image still passes ``--host 0.0.0.0``; compose publishes that port on 127.0.0.1.
    api_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8000)
    # Total HTTP body accepted before the handler runs. Larger requests get 413.
    # A blank env value keeps the default (see ``_blank_api_limit_uses_default``).
    api_max_body_bytes: int = Field(default=DEFAULT_API_MAX_BODY_BYTES, ge=1, le=256 * 1024 * 1024)
    # Simultaneous POST /research executions. Further submissions get 429.
    api_max_concurrent_research: int = Field(default=DEFAULT_API_MAX_CONCURRENT_RESEARCH, ge=1, le=64)
    # P6-08: opt-in per-client request-rate limiting. 0 disables; N>0 allows N
    # requests per client per fixed window. Distinct clients are identified by
    # the authenticated ASGI peer host, not the shared bearer token.
    api_rate_limit_per_client: int = Field(default=DEFAULT_API_RATE_LIMIT_PER_CLIENT, ge=0, le=10_000)
    api_rate_limit_window_seconds: float = Field(default=DEFAULT_API_RATE_LIMIT_WINDOW_SECONDS, gt=0, le=86_400)
    # Number of *trusted* reverse proxies in front of this app. 0 (default)
    # ignores X-Forwarded-For entirely; >0 reads the client IP from the rightmost
    # positions of a validated chain, so one browser cannot spoof its bucket.
    api_trusted_proxy_count: int = Field(default=0, ge=0, le=16)
    # SEC-03: the legacy DEEP_RESEARCH_CONTROL_TOKEN grants full admin scope
    # with no tenant binding. Default true keeps single-user/self-hosted
    # backward compatibility; set false to disable it entirely. When
    # tenant/scoped tokens are configured it is refused (fail closed) unless
    # this setting is explicitly set to true. See security/api_tokens.py.
    allow_legacy_control_token: bool = Field(default=True)

    # Logging
    log_level: str = Field(default="INFO")
    log_format: Literal["json", "text"] = Field(default="json")

    # Phase 6 runtime limits
    max_research_iterations: int = Field(default=3, ge=1)
    max_tool_calls_per_iteration: int = Field(default=20, ge=1)
    max_tool_calls_total: int = Field(default=60, ge=1)
    max_model_calls_per_iteration: int = Field(default=15, ge=1)
    max_model_calls_total: int = Field(default=45, ge=1)
    max_tokens_per_call: int = Field(default=4_000, ge=1)
    max_tokens_total: int = Field(default=50_000, ge=1)
    max_research_time_seconds: float = Field(default=420.0, gt=0)  # live agentic runs take ~3-4 min; leaves room for the report
    max_tool_call_time_seconds: float = Field(default=30.0, gt=0)
    max_model_call_time_seconds: float = Field(default=60.0, gt=0)
    max_external_api_calls: int = Field(default=10, ge=0)
    max_tool_retry_attempts: int = Field(default=2, ge=0)
    max_model_retry_attempts: int = Field(default=2, ge=0)
    retry_backoff_seconds: float = Field(default=0.1, ge=0)
    retry_backoff_max_seconds: float = Field(default=2.0, ge=0)
    emergency_stop: bool = Field(default=False)

    # Optional live-provider credentials (absent => offline/deterministic).
    openrouter_api_key: SecretStr | None = Field(default=None)
    openrouter_model: str = Field(
        default="auto",
        description="OpenRouter model id ending in :free, or 'auto' to pick from /models at runtime.",
    )
    #: Text-generation model override for live runs. 'auto' resolves the top
    #: free/large-context model from the live catalogue at run start. The model
    #: must end in ':free' and have 0 prompt/0 completion pricing.
    llm_model: str = Field(
        default="auto",
        description="OpenRouter free text model id (DEEP_RESEARCH_LLM_MODEL), or 'auto'.",
    )
    #: Hard per-run cap on logical LLM gateway calls (planning, evaluation, tool
    #: choice, analysis, report summary, claim verification). Default 15.
    llm_max_calls_per_run: int = Field(default=15, ge=1, le=1000)
    openrouter_vision_model: str = Field(
        default="auto",
        description="OpenRouter vision model id ending in :free, or 'auto'.",
    )
    openrouter_model_cache_seconds: int = Field(default=21_600, ge=60, le=604_800)
    openrouter_model_cache_path: str | None = Field(
        default=None,
        description="JSON file for the persisted free-model selection. Unset = per-user cache dir; 'off' disables.",
    )
    openrouter_probe_count: int = Field(default=3, ge=0, le=10, description="Top free models per kind to latency-probe on discovery.")
    openrouter_probe_timeout_seconds: float = Field(default=8.0, gt=0, le=60)
    openrouter_base_url: str = Field(default="https://openrouter.ai/api/v1")
    nvidia_api_key: SecretStr | None = Field(default=None)
    huggingface_api_key: SecretStr | None = Field(default=None)

    # Optional local/self-hosted OpenAI-compatible chat endpoint (Ollama, LM
    # Studio, llama.cpp server, vLLM, ...). Opt-in: set ``local_base_url``.
    # Self-hosted models are treated as free (no paid-provider path).
    local_base_url: str | None = Field(default=None, description="OpenAI-compatible base URL, e.g. http://127.0.0.1:11434/v1")
    local_model: str = Field(default="", description="Model id served by the local endpoint")
    local_api_key: SecretStr | None = Field(default=None, description="Optional bearer token for the local endpoint")

    # Native paid provider credentials (opt-in; subject to user/org policy + budget).
    openai_api_key: SecretStr | None = Field(default=None)
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_model: str = Field(default="gpt-4o-mini")
    openai_vision_model: str = Field(default="gpt-4o")
    openai_embedding_model: str = Field(default="text-embedding-3-small")

    anthropic_api_key: SecretStr | None = Field(default=None)
    anthropic_base_url: str = Field(default="https://api.anthropic.com")
    anthropic_model: str = Field(default="claude-3-5-sonnet-20241022")
    anthropic_vision_model: str = Field(default="claude-3-5-sonnet-20241022")

    gemini_api_key: SecretStr | None = Field(default=None)
    gemini_base_url: str = Field(default="https://generativelanguage.googleapis.com")
    gemini_model: str = Field(default="gemini-1.5-flash")
    gemini_vision_model: str = Field(default="gemini-1.5-pro")
    gemini_embedding_model: str = Field(default="text-embedding-004")

    # Research mode: "offline" (deterministic, default, no network) or "live"
    research_mode: Literal["offline", "live"] = Field(default="offline")
    search_provider: Literal["auto", "duckduckgo", "tavily"] = Field(default="auto")
    tavily_api_key: SecretStr | None = Field(default=None)
    live_max_search_results: int = Field(default=5, ge=1, le=10)
    live_max_fetch_pages: int = Field(default=2, ge=0, le=5)
    # Keyless public-source tools the planner may route tasks to in live mode:
    # "all" (default), "none", or a comma list of academic_search, youtube_transcript,
    # reddit_search, commons_image_search, hackernews_search, bluesky_search,
    # stackexchange_search.
    live_source_tools: str = Field(default="all", max_length=200)
    # User preferences (set from the assistant profile per run): preferred source tools are always
    # consulted once per plan (comma list); results from blocked domains are dropped.
    preferred_source_tools: str = Field(default="", max_length=200)
    blocked_domains: str = Field(default="", max_length=2000)
    # Saved topics from the profile ('|'-separated); a related one adds one biased search task to the plan.
    saved_topics: str = Field(default="", max_length=8000)
    # Read-only share links expire after this many days by default (0 = never); per-share override on create.
    share_ttl_days: float = Field(default=7.0, ge=0, le=365)

    # Agent mode: "auto" = LLM planner/evaluator/tool choice in live mode when an
    # OpenRouter key is set, deterministic otherwise (offline/fixture runs stay
    # stable). "llm" forces the LLM agents in live mode; "deterministic" never uses them.
    # Every LLM decision falls back to the deterministic rule on failure.
    agent_mode: Literal["auto", "llm", "deterministic"] = Field(default="auto")
    # Step 3: where HITL approval state lives. "file" (default) = JSON/JSONL in the control
    # config dir; "postgres" = adr_hitl_audit / adr_control_settings (Alembic 0006b, fails closed).
    hitl_store: Literal["file", "postgres"] = Field(default="file")
    agent_llm_timeout_seconds: float = Field(default=40.0, gt=0, le=120)
    # P2-05: cap concurrent model calls across parallel research tasks (1 = sequential).
    agent_max_parallel_model_calls: int = Field(default=2, ge=1, le=8)
    # P8-03: cap concurrent research tasks per run (1 = sequential). Complements,
    # never replaces, the P2-05 model-call cap and the runtime tool budgets.
    agent_max_parallel_research_tasks: int = Field(default=4, ge=1, le=16)
    # P8-06: opt-in per-agent tool permissions and cooperative cancellation.
    agent_supervisor_enabled: bool = Field(default=False, description="opt-in supervisor safety controls")
    # A-08: opt-in human-approval step gate for direct ``ResearchApplication.submit`` calls.
    # Off by default so offline/demo runs are unchanged. The control API passes its own
    # ``ControlGate`` explicitly and is unaffected by this setting. An approver callback must
    # be injected on the application; with no callback the gate fails closed (never auto-approves).
    agent_human_approval_enabled: bool = Field(default=False, description="opt-in human approval gate for direct submissions")
    # A-12: opt-in in-memory session repository for deterministic OFFLINE runs only.
    # PostgreSQL remains mandatory by default; enabling this never silently falls back at
    # runtime and is rejected for live/agentic runs.
    ephemeral_session_repository: bool = Field(default=False, description="opt-in in-memory repository for offline deterministic runs only")
    # P8-05: opt-in gap-triggered adaptive iterations. 0 keeps the fixed bounded
    # 3-iteration loop; the loop checks budget/time blockers before each extra pass.
    agent_adaptive_extra_iterations: int = Field(default=0, ge=0, le=5)
    # P6-07: opt-in descriptor-only MCP compatibility (no server, no transport).
    mcp_descriptors_enabled: bool = Field(default=False, description="opt-in MCP-shaped tool descriptors")
    # P3-04: opt-in continuation of a partially completed recovered iteration.
    resume_from_checkpoint: bool = Field(default=False, description="opt-in resume from last checkpoint")
    # P4-02: opt-in advisory monetary estimate (never affects budgets or routing).
    cost_estimation_enabled: bool = Field(default=False, description="opt-in labelled cost estimate")
    cost_catalog_path: str = Field(default="config/price_catalog.json", max_length=500)
    # P8-06: opt-in HARD monetary cap in USD. 0 disables enforcement entirely
    # (default, backward compatible); a positive value pre-reserves a worst-case
    # cost at submission and rejects the run before it would exceed the cap.
    cost_hard_cap_usd: float = Field(default=0.0, ge=0, le=1_000_000)
    # Step 5: the same cap is also enforced on the run's ACTUAL metered spend: before every model
    # call the known spend (free models = 0, catalog prices) is checked and the run stops with a
    # BUDGET failure once it reaches the cap. Unknown prices are reported, never guessed.
    # Optional PostgreSQL ledger of per-agent token usage ("postgres" needs Alembic 0006c).
    token_usage_store: Literal["off", "postgres"] = Field(default="off")
    # H5: claim verification is ON by default and fail-closed. A claim whose check
    # failed (error, timeout, invalid judge reply or budget cap) stays unverified;
    # set DEEP_RESEARCH_CLAIM_VERIFICATION_ENABLED=false for the legacy advisory behaviour.
    # This is independent of P4-03's opt-in network re-fetch (below).
    claim_verification_enabled: bool = Field(default=True, description="verify cited claims; failed checks stay unverified")
    # P4-03: opt-in advisory live citation verification (network only when enabled).
    live_citation_verification: bool = Field(default=False, description="opt-in advisory live citation check")
    live_verify_max_sources: int = Field(default=5, ge=0, le=20)
    agent_max_plan_tasks: int = Field(default=4, ge=1, le=8)
    agent_tool_steps: int = Field(default=3, ge=0, le=6)
    agent_decision_budget_seconds: float = Field(default=40.0, gt=0, le=120)
    # Planner prompt variant (A/B experiments): "default" keeps the prompt unchanged.
    agent_plan_style: Literal["default", "broad", "focused"] = Field(default="default")

    # Long-term memory: "auto" = semantic (embeddings + vector store + rerank) when chromadb or
    # sentence-transformers is installed, lexical BoundedResearchMemory otherwise; "off" disables it.
    long_term_memory: Literal["auto", "semantic", "lexical", "off"] = Field(default="auto")
    memory_dir: str = Field(default="data")
    # Self-improvement: after each run a reflection step writes lessons + tool reliability stats to
    # PostgreSQL store (logical id <memory_dir>/learning.db); later runs retrieve lessons into the planner prompt.
    self_improvement: bool = Field(default=True)
    self_improvement_top_k: int = Field(default=3, ge=0, le=10)
    self_improvement_max_lessons: int = Field(default=50, ge=1, le=500)

    @field_validator("long_term_memory", mode="before")
    @classmethod
    def _normalize_memory_mode(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("claim_verification_enabled", mode="before")
    @classmethod
    def _blank_claim_verification_uses_default(cls, value: object) -> object:
        # A shared .env may list the key with an empty value; keep it enabled.
        return True if isinstance(value, str) and not value.strip() else value

    @field_validator("allow_legacy_control_token", mode="before")
    @classmethod
    def _blank_allow_legacy_uses_default(cls, value: object) -> object:
        # .env.example lists the key blank; blank keeps the enabled default.
        return True if isinstance(value, str) and not value.strip() else value

    @field_validator("cost_hard_cap_usd", mode="before")
    @classmethod
    def _blank_cost_cap_uses_default(cls, value: object) -> object:
        # A shared .env may list the key with an empty value; keep the disabled default.
        return 0.0 if isinstance(value, str) and not value.strip() else value

    @field_validator(
        "api_max_body_bytes",
        "api_max_concurrent_research",
        "api_rate_limit_per_client",
        "api_rate_limit_window_seconds",
        "api_trusted_proxy_count",
        mode="before",
    )
    @classmethod
    def _blank_api_limit_uses_default(cls, value: object, info: ValidationInfo) -> object:
        # .env.example lists these names with an empty value; that must not override the default.
        if isinstance(value, str) and not value.strip():
            if info.field_name == "api_max_body_bytes":
                return DEFAULT_API_MAX_BODY_BYTES
            if info.field_name == "api_max_concurrent_research":
                return DEFAULT_API_MAX_CONCURRENT_RESEARCH
            if info.field_name == "api_rate_limit_per_client":
                return DEFAULT_API_RATE_LIMIT_PER_CLIENT
            if info.field_name == "api_rate_limit_window_seconds":
                return DEFAULT_API_RATE_LIMIT_WINDOW_SECONDS
            if info.field_name == "api_trusted_proxy_count":
                return 0
        return value

    model_config = SettingsConfigDict(
        # DEEP_RESEARCH_ENV_FILE lets tests (and ops) point at another file, or a missing one to skip .env.
        # Set DEEP_RESEARCH_DISABLE_DOTENV=1 to disable .env loading entirely.
        env_file=None if os.environ.get("DEEP_RESEARCH_DISABLE_DOTENV") else (os.environ.get("DEEP_RESEARCH_ENV_FILE") or ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_prefix="DEEP_RESEARCH_",
        # The shared .env also holds ADR_* (ScaleSettings) and other tools' keys; never crash on them.
        extra="ignore",
    )

    def enabled_source_tools(self) -> list[str]:
        """Validated list of enabled public-source tool ids (see ``live_source_tools``)."""
        from deep_research.tools.registry import parse_source_tools

        return parse_source_tools(self.live_source_tools)

    def preferred_sources(self) -> list[str]:
        """Preferred source tools that are also enabled (order kept)."""
        from deep_research.tools.registry import parse_source_tools

        enabled = set(self.enabled_source_tools())
        return [t for t in parse_source_tools(self.preferred_source_tools or "none") if t in enabled]

    def saved_topic_list(self) -> list[str]:
        return [t for t in dict.fromkeys(" ".join(x.split()) for x in self.saved_topics.split("|")) if t]

    def blocked_domain_list(self) -> list[str]:
        """Normalized blocked hostnames (scheme, path, port, trailing dot and ``www.`` stripped; lower-case)."""
        from deep_research.security.domains import normalize_domain

        out = [normalize_domain(d) for d in self.blocked_domains.split(",")]
        return [d for d in dict.fromkeys(out) if d]

    def runtime_limits(self) -> RuntimeLimits:
        """Build the validated provider-neutral runtime policy."""
        return RuntimeLimits(
            max_research_iterations=self.max_research_iterations,
            max_tool_calls_per_iteration=self.max_tool_calls_per_iteration,
            max_tool_calls_total=self.max_tool_calls_total,
            max_model_calls_per_iteration=self.max_model_calls_per_iteration,
            max_model_calls_total=self.max_model_calls_total,
            max_tokens_per_call=self.max_tokens_per_call,
            max_tokens_total=self.max_tokens_total,
            max_research_time_seconds=self.max_research_time_seconds,
            max_tool_call_time_seconds=self.max_tool_call_time_seconds,
            max_model_call_time_seconds=self.max_model_call_time_seconds,
            max_external_api_calls=self.max_external_api_calls,
            max_tool_retry_attempts=self.max_tool_retry_attempts,
            max_model_retry_attempts=self.max_model_retry_attempts,
            retry_backoff_seconds=self.retry_backoff_seconds,
            retry_backoff_max_seconds=self.retry_backoff_max_seconds,
            emergency_stop=self.emergency_stop,
        )


# Global settings instance (lazy so the test environment's dotenv pin is respected even when this
# module is imported before conftest finishes setting it up). The proxy preserves the old global
# semantics: attribute reads/writes delegate to a single cached ``Settings`` instance.
class _LazySettings:
    def __init__(self) -> None:
        self._instance: Settings | None = None

    def _get_instance(self) -> Settings:
        if self._instance is None:
            self._instance = Settings()
        return self._instance

    def __getattr__(self, name: str) -> Any:
        return getattr(self._get_instance(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "_instance":
            super().__setattr__(name, value)
        else:
            setattr(self._get_instance(), name, value)

    def __delattr__(self, name: str) -> None:
        # Delegated fields are not in the proxy's own __dict__, so pytest.monkeypatch
        # records NOTSET as the old value and calls delattr() on teardown. Deleting the
        # field from the underlying model would remove it permanently; restore its
        # declared default instead. Non-field attributes are deleted normally.
        if name == "_instance":
            raise AttributeError("cannot delete the lazy settings instance")
        instance = self._get_instance()
        field = type(instance).model_fields.get(name)
        if field is not None:
            setattr(instance, name, field.get_default(call_default_factory=True))
        else:
            delattr(instance, name)


# Consumers treat the proxy exactly like a ``Settings`` object (it forwards every attribute), so
# expose it with that static type. The cast is a no-op at runtime and keeps lazy loading intact.
settings: Settings = cast(Settings, _LazySettings())
