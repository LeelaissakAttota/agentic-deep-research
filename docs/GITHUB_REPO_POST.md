# GitHub-ready repository post (evergreen)

Owner decision recorded 2026-11-25 to keep the repository **PRIVATE** until completion and release; superseded — `gh repo view` now reports **PUBLIC**. This file stays evergreen ready-to-paste content for the repository description and launch post; no claim is made here that a GitHub Release was published.

---

## 1. GitHub repository description (paste in Settings → General → Description)

> Offline-first agentic deep-research engine: bounded planning, tool use, evidence provenance, verified citations, self-critique and deterministic fallbacks. FastAPI + PostgreSQL + Python 3.11–3.13. No keys needed for the default offline mode; free models only in optional live mode. Full suite green (see README test-results table for the current count).

**Topics (paste in Settings → General → Topics):**
`agentic-ai` `deep-research` `llm` `rag` `multi-agent` `fastapi` `python` `postgresql` `citations` `evidence` `evaluation` `security` `offline-first` `open-source` `streamlit` `docker`

---

## 2. Evergreen intro for the top of README.md (already reflected in the current README tone)

### What this project is

A trustworthy research workflow, not a chat wrapper. Give it a question and optional PDFs, documents, images, web pages, audio or video. It plans, chooses tools, gathers evidence, writes a cited Markdown report, evaluates its own output, and replans within hard limits. Every claim links to evidence; every piece of evidence links to a source. Default mode is offline, costs ₹0, and makes no network calls.

### Skills demonstrated

| Skill | Where it is visible |
|---|---|
| Agentic architecture | Explicit 9-state orchestration graph, bounded replanning, deterministic fallback for every LLM decision |
| Tool use & registry | Keyless source tools, multimodal readers, capability selection, allowlisted live tools |
| RAG & evidence | Hybrid BM25 + vector retrieval, claim-preserving chunking, citation validation, credibility/contradiction/coverage/critic layers |
| Reliability engineering | Per-run token/time/tool/model budgets, retries with backoff, provider fallback, cooperative cancellation, cache coherence |
| Product engineering | FastAPI boundary, scoped tokens, per-client rate limiting, dashboard, Docker/compose, CI matrix |
| Data engineering | PostgreSQL-only persistence, immutable history, checkpoints/recovery, logical backup/restore |
| Security | SSRF guard with post-connect peer check, prompt-injection framing, secret redaction, free-model guard, non-root container |
| Quality | Full suite green (current count in README), strict MyPy, Ruff, reproducible lockfile, offline evaluation harness |

### Common questions a visitor may ask (answer them before they ask)

- **Does it need API keys?** No. Offline mode needs none and performs no network calls. Live mode is opt-in and uses free models only.
- **Does it invent sources?** No. If evidence is insufficient, the report says so; verification layers are advisory and never rewrite evidence.
- **Can it loop forever?** No. Iterations, tools, model calls, tokens, time and external calls are all bounded.
- **Can a human approve steps?** Yes — an opt-in step gate is available; the Control API also exposes run approvals.
- **Is it production deployed?** No public deployment is claimed. A free-tier manifest exists; deployment is a deliberate final step.
- **What is not verified?** Live provider behaviour, physical/WAL restore, and the residual High-severity base-image findings are documented honestly.

---

## 3. Release / launch post (ready to paste; repository is already public)

> I built an offline-first agentic research engine that plans, reads PDFs/images/audio/video, gathers evidence and writes cited reports — then grades and critiques its own work. Every claim links back to evidence; every loop has a hard budget. FastAPI + PostgreSQL, full suite green (current count in README), no keys required for the default offline run. MIT licensed.
>
> Repo: https://github.com/LeelaissakAttota/agentic-deep-research
>
> If you try it, I would love feedback on: the state graph, the evidence/citation model, or the reliability budgets. I will answer questions here.

---

## 4. House rules for the post

- Never publish `.env`, tokens, local database dumps, or personal filesystem paths.
- Do not claim live/production deployment, "zero vulnerabilities", or verified physical/PITR restore — none is evidenced.
- Visibility is already PUBLIC; do not describe it as private. A GitHub Release is a separate owner action and is not claimed here.
