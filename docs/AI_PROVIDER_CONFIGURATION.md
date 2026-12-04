# AI Provider Configuration

ADR is free-first and self-hosted. Operators control their own providers and credentials.

## 1. Supported providers

### Chat / vision generation
- **OpenRouter (free `:free` models)** — default and only hosted provider. Requires `DEEP_RESEARCH_OPENROUTER_API_KEY`. Auto-discovers and ranks free models; paid models are rejected by `FreeModelGuard`.
- **Local/self-hosted OpenAI-compatible endpoint** (opt-in) — Ollama, LM Studio, llama.cpp server, vLLM, etc. Set:
  - `DEEP_RESEARCH_LOCAL_BASE_URL` (e.g. `http://127.0.0.1:11434/v1`)
  - `DEEP_RESEARCH_LOCAL_MODEL` (model id served by the endpoint)
  - `DEEP_RESEARCH_LOCAL_API_KEY` (optional bearer token)
  - Self-hosted models are treated as free.

### Audio transcription (STT)
- NVIDIA (parakeet) and HuggingFace (whisper) via `DEEP_RESEARCH_NVIDIA_API_KEY` / `DEEP_RESEARCH_HUGGINGFACE_API_KEY`.
- Local faster-whisper (`media` extra) and free/local API endpoints.

### RAG embeddings
- Local sentence-transformers (`rag` extra).
- OpenAI-compatible `/embeddings` (OpenRouter `:free` or a localhost base via `ADR_RAG_API_BASE`).
- Dependency-free hashing fallback (always available).

## 2. Not supported

- Direct OpenAI / Anthropic / Google Gemini adapters (not implemented).
- Paid API usage (free-only policy).
- Subscription/app integrations (ChatGPT Plus, Claude Pro, Gemini Advanced, etc.). A subscription does **not** include API access. No private-session scraping or terms bypass. Documented as unsupported.

## 3. Configuration variables

See `.env.example` for the full list. Key variables:
- `DEEP_RESEARCH_OPENROUTER_API_KEY`, `DEEP_RESEARCH_OPENROUTER_MODEL`, `DEEP_RESEARCH_OPENROUTER_VISION_MODEL`, `DEEP_RESEARCH_OPENROUTER_BASE_URL`
- `DEEP_RESEARCH_LOCAL_BASE_URL`, `DEEP_RESEARCH_LOCAL_MODEL`, `DEEP_RESEARCH_LOCAL_API_KEY`
- `DEEP_RESEARCH_NVIDIA_API_KEY`, `DEEP_RESEARCH_HUGGINGFACE_API_KEY`
- `ADR_RAG_EMBEDDINGS`, `ADR_RAG_API_BASE`, `ADR_RAG_API_MODEL`, `ADR_RAG_API_KEY`

## 4. Security notes

- Credentials are held as `SecretStr` and never appear in repr/logs.
- `FreeModelGuard` rejects unknown/paid models before any provider call.
- No implicit network calls during import, construction, or startup.
- `build_provider_gateway` returns `None` when no credentials are configured (offline/deterministic path).
