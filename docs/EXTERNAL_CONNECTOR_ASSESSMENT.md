# P6-02 — External Research Connectors: question-driven assessment

**Decision (2026-11-22): no new external connector is justified at this time.**
This is a documented assessment, not a new integration. It follows the task's
explicit instruction: "Do not add connectors merely to increase the integration
count." No dependency, credential, network endpoint or public API was added.

## 1. Questions already covered by existing, reusable tools

The planner routes a task to a source tool only when the question calls for it
(`docs/LIVE_MODE.md` "Public-source tools"). Each existing connector already
reuses `ToolDefinition` / `Tool` / `ToolRegistry` and the shared
`tools/source_common.py` contract (injected `httpx` client, validated query and
limit, bounded backoff, normalized hits, no fabricated evidence).

| Research question category | Existing connector | Question-driven justification | Opt-in boundary |
| --- | --- | --- | --- |
| Scholarly / peer-reviewed evidence | `academic_search` (arXiv, Semantic Scholar, OpenAlex) | Primary studies and preprints are required for technical claims | `DEEP_RESEARCH_LIVE_SOURCE_TOOLS` |
| Recent public discussion / first-hand reports | `reddit_search`, `hackernews_search`, `bluesky_search` | Social signals are explicitly *not authoritative*; used only as leads | Keyless; Reddit/Bluesky credentials optional |
| Q&A / quantitative how-to | `stackexchange_search` | Community answers for stats/math/quant questions | Keyless |
| Talks / lectures / explainers | `youtube_transcript` | Transcript is evidence, not the video page | Keyless |
| Diagrams / freely licensed imagery | `commons_image_search` | Licensing metadata available | Keyless |
| General web pages and search | `WebSearchTool` → DuckDuckGo → Wikipedia → DDG Instant Answer, plus optional Tavily first | Generic fallback when no specialist source fits | `DEEP_RESEARCH_RESEARCH_MODE=live`, optional Tavily key |

Every one of these is offline in the mandatory suite (injected `MockTransport`
or skipped live smoke tests gated on `ADR_LIVE_TESTS`).

## 2. Gap found, and why it is not implemented yet

The selector defines a `STRUCTURED_DATA` modality, but no registered tool uses
it. A dedicated structured-data/news/DB service connector would be the one real
gap (`internal-docs/ROADMAP.md` P6-C4 = PARTIAL). It is **not** added here
because:

1. No concrete research question in the documented scenarios requires a paid
   or credentialed structured-data service; adding one would be speculative.
2. Such a connector would need a question → service justification, an opt-in
   credential flag, SSRF-boundary verification and external-API budget
   metering before it could meet the acceptance criteria — none of which can be
   meaningfully specified without a real question and owner direction.
3. The generic web-search fallback already answers broad "current facts"
   questions without new infrastructure.

## 3. Security and regression constraints (retained for any future connector)

- Network access must be opt-in (`research_mode=live`); mandatory tests stay
  offline and $0.
- All fetches must pass the SSRF guard (`tools/web_tools.py::is_public_http_url`,
  per-hop redirect validation) and `Settings.blocked_domain_list()`.
- Results must be normalized through `SourceSearchOutput` / `hit()` so they
  cannot bypass no-fabrication synthesis rules.
- Calls must be metered as `external_api` so the existing capped budget applies.
- No secret may enter tool metadata, logs, reports or tests; follow
  `observability/redaction.py`.

## 4. Verification performed

Source-level audit of `tools/`, `core/config.py`, `api/research_service.py`,
`docs/LIVE_MODE.md` and `internal-docs/ROADMAP.md`; existing offline provider
tests (`test_source_tools_integration.py`, `test_live_research.py`,
per-tool tests) remain the regression baseline. No live provider call was made.
