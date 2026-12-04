# AI Provider Architecture (Nine-Feature Program)

> **Scope revision — U-5 APPROVED 2026-12-04 (proposed edit; apply only via the approved OpenCode task).** Features 13 (F9 Public SaaS deployment + SaaS profile), 14 (F7 OIDC SSO and RBAC expansion), 17 (F7 Audit & Compliance expansion) and 18 (org-admin console) are removed from scope, documentation and code. Kept for P0: tenant context and isolation, PostgreSQL RLS with a restricted application role, migrations 0003–0006 (unchanged; a separate drop migration needs approval), existing RBAC roles (P0-4), security-event audit logging (P0-5), tenant-bound tokens (U-4, self-hosted), resume ownership (F-04), and their tests. Also removed (owner decisions 2026-12-04): the tenant job store (`tenancy/jobs.py`, table `adr_jobs`), the RBAC permissions `member.manage`, `tenant.admin`, `tenant.owner` and `audit.read`, and the organizations/invitations tables. The matching database drop is a separate migration (0007) that needs its own approval and is not applied. Status of the uncommitted F7 code: *exists, uncommitted, pending independent review + owner acceptance*. PostgreSQL remains the only supported database.

## 1. Existing provider layer

- `ModelGateway` contract (`models/model_gateway.py`): `generate`, `health_check`, optional `transcribe`.
- Wrappers: `GuardedModelGateway` (free-model policy), `MeteredModelGateway` (usage), `BoundedModelGateway` (concurrency), `RoutedModelGateway` (transient fallback, tests only).
- HTTP: `ManagedAsyncClient` (pooled, injected-client safe).
- Implementations: OpenRouter free (text/vision), free STT router (NVIDIA/HF), local OpenAI-compat gateway (Ollama/LM Studio/llama.cpp/vLLM), RAG embeddings (local ST / OpenAI-compat / hashing).

## 2. Capability matrix (F1–F4)

| Provider | Chat | Streaming | Vision | Embeddings | Structured output | Status |
|---|---|---|---|---|---|---|
| OpenRouter (free) | yes | partial | yes | via compat | partial | IMPLEMENTED (unit) |
| Local OpenAI-compat | yes | no | yes (payload) | n/a | no | IMPLEMENTED (unit) |
| OpenAI (native) | planned | planned | planned | planned | planned | NOT IMPLEMENTED (F1) |
| Anthropic (native) | planned | planned | planned | no | planned | NOT IMPLEMENTED (F2) |
| Gemini (native) | planned | planned | planned | planned | planned | NOT IMPLEMENTED (F3) |
| ChatGPT Plus / Claude Pro subscription | — | — | — | — | — | NOT IMPLEMENTED / unsupported unless official path exists (F4) |

## 3. Required adapter design (F1–F3)

Each native adapter must implement `ModelGateway`, expose capability discovery, normalized errors, timeouts/retries/rate limits, usage metadata, and (where supported) streaming. Capability support must be declared per model, not assumed. Free-model guard must be extended only for officially free tiers; paid usage requires explicit policy decision.

## 4. Subscription integrations (F4)

Consumer subscriptions are not API access. Only officially supported OAuth/integrations. No session scraping, cookie theft, or automation of private sessions. If no official path exists, report as unsupported and keep separate from API-key integrations.

## 5. Credential & secret handling

- `SecretStr` throughout; never logged.
- `FreeModelGuard` rejects unknown/paid before calls.
- No implicit network at import/construction.
- `build_provider_gateway` returns None when unconfigured (offline path).

## 6. Migration risks

- Adding SDKs as optional dependencies; keep lockfile consistent.
- Guard extension must not weaken free-only policy.
- Streaming contracts must not break existing non-streaming callers.
- Tests must use mocks (no credentials required).

## 7. Per-model capability discovery contract (F1–F3)

### 7.1 Normalized capability model

A `ModelCapabilities` record (provider-neutral) declares support for:
- text generation, streaming, structured output, tool/function calling
- image input/vision, embeddings
- audio input, audio output
- document input (where supported)
- context_window (tokens), max_output_tokens

No provider/model is assumed to support every capability.

### 7.2 Discovery

- **Static metadata** from a curated capability registry keyed by (provider, model_id) (and version).
- **Runtime detection** only where the provider exposes a metadata endpoint; must be opt-in and must not issue a paid generation request.
- **Unknown model:** capabilities default to text-generation only; unsupported calls are rejected before any request.
- **Capability validation:** `ModelGateway` (or a wrapper) checks requested capability against declared capabilities and raises a normalized `ModelError` (`capability_not_supported`) before contact.
- **Cache/refresh:** capabilities cached per (provider, model) with TTL; refresh on version change or manual invalidation; stale cache falls back to static metadata.
- **Graceful fallback:** if a capability is unavailable, callers receive a structured error, not a silent downgrade; streaming falls back to non-streaming only if explicitly allowed by caller.

### 7.3 API contract (normalized)

```python
class ModelCapabilities(BaseModel):
    provider: str
    model_id: str
    text_generation: bool = True
    streaming: bool = False
    structured_output: bool = False
    tool_calling: bool = False
    image_input: bool = False
    embeddings: bool = False
    audio_input: bool = False
    audio_output: bool = False
    document_input: bool = False
    context_window: int | None = None
    max_output_tokens: int | None = None
```

Provider-specific features remain accessible via an optional `extra: dict[str, Any]` without claiming universal support.

Examples:
- OpenAI: `gpt-4o` → text, streaming, structured_output, tool_calling, image_input, audio_input (model-dependent).
- Anthropic: `claude-3-5-sonnet` → text, streaming, tool_calling, image_input; no embeddings.
- Gemini: `gemini-1.5-pro` → text, streaming, image_input, embeddings, document_input.
- Local OpenAI-compat: capabilities declared by operator config or default text-generation only.

### 7.4 Testing requirements

- Correct registration per (provider, model).
- Unsupported capability rejection before any network call.
- Unknown model → text-only default, no paid request.
- Provider-specific differences preserved.
- Cache refresh on version change.
- Graceful fallback behavior.
- No paid generation during discovery (mocked transport assertions).

### 7.5 Cost and consent

- Capability discovery must never trigger a paid generation request.
- Paid usage requires explicit user consent and budget limits (per-provider and per-model), enforced by `GuardedModelGateway` and a budget controller.
- Free/local providers are exempt from consent but still subject to resource limits.
- Discovery metadata calls (if any) must be free endpoints or cached.

## 8. User/Organization-Controlled Provider Selection and Spending Policy

The platform does NOT enforce a global preference for free or paid APIs. Each user or organization independently chooses providers, models, credentials, and spending limits.

### 8.1 Provider selection

Supported: free API providers/free tiers, paid API providers/models, local OpenAI-compatible models, self-hosted inference endpoints, multiple providers simultaneously, different models per task. Provider/model pricing is provider-specific and changeable; never assume free from name/endpoint.

### 8.2 User-controlled credentials

Users/orgs can add/update/revoke API keys, configure per-provider credentials, select models independently, and choose personal vs org-managed credentials. Credentials stored encrypted where persisted, masked in UI, never in logs/API responses. No cross-tenant credential sharing.

### 8.3 Spending and usage controls

- Enable/disable individual providers.
- Optional per-provider spending limits; optional daily/monthly budgets.
- Usage alerts; usage and estimated-cost views.
- Disable paid providers entirely.
- Explicit fallback rules.

A free/local-only user can enforce that choice. A paid-provider user can use them within configured limits.

### 8.4 Routing and fallback

Routing respects: (1) user-selected provider preferences, (2) model capability requirements, (3) provider availability, (4) spending limits and permissions, (5) explicit fallback config. Never silently switch free/local → paid. Never make a paid request when paid usage is disabled or budget exceeded. Unavailable provider → clear error or explicitly authorized fallback only.

### 8.5 Multi-tenant

Per-tenant isolated provider config/credentials/budgets/usage (finding F-11: per-model allowlist remains required; per-tenant budget enforcement is future-only and carries no current commitment). Org admins can set org-level restrictions (through existing configuration only; no org-admin console is planned, Feature 18) that individual users cannot bypass. Preserve F7 multi-tenant security architecture.

### 8.6 Guard reframing

The existing free-only guard is reframed as a user/org-configurable policy, not a global free-only mandate. Default for unconfigured accounts remains deterministic/offline; paid usage requires explicit opt-in + consent + budget.
