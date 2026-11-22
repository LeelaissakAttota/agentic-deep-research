# P6-02 — External Research Connectors: question-driven assessment

**Decision (2026-11-22): one new external connector is justified and implemented —
a keyless, opt-in SEC EDGAR submissions connector for structured filings data.**
The concrete justifying research question is:

> **"Compare recent filings for two companies."**

The gap identified in the earlier assessment (a `STRUCTURED_DATA` modality with
no registered tool) is closed with a single public, credential-free JSON API;
no paid/credentialed service was added, and the connector is off by default.
Implementation: `src/deep_research/tools/sec_connector.py` (id `sec_filings`),
opt-in factory `tools/registry.py::build_connector_tools(["sec_filings"])`.
No new dependency, API key or credential is required.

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
| **Compare recent filings for two companies** | **`sec_filings` (new, opt-in)** | Two specific issuers' accession numbers, forms and filing dates are authoritative primary records that generic web search cannot enumerate reliably | **Off by default; `build_connector_tools(["sec_filings"])`; keyless, no credential** |

Every one of these is offline in the mandatory suite (injected `MockTransport`
or skipped live smoke tests gated on `ADR_LIVE_TESTS`).

## 2. Gap found, and how it was closed (P6-02)

The selector defines a `STRUCTURED_DATA` modality, but no registered tool used
it (`internal-docs/ROADMAP.md` P6-C4 = PARTIAL). That gap is now closed with a
**keyless** connector, not a credentialed or paid service:

- **Question → service fit.** Comparing filings for two companies needs two
  dated, numbered primary records. SEC's public
  `https://data.sec.gov/submissions/CIK##########.json` supplies exactly that
  (`accessionNumber`, `form`, `filingDate`, `primaryDocument`, issuer `name`).
  Generic web search can find a filing page but cannot reliably enumerate the
  two companies' *recent* filings side by side.
- **No credential, no dependency.** The endpoint is public; the connector reads
  no API key/token and adds no package. SEC's fair-access User-Agent is the
  shared `tools/source_common.py::USER_AGENT`; calls are capped at two per
  invocation (one GET per CIK), each bounded in bytes and redirects.
- **Off by default.** `SecFilingsConnectorTool(enabled=False)` fails closed with
  `failure_kind="disabled"` and makes **zero** network calls.
  `default_registry()` does **not** register it; only
  `default_registry(connectors=["sec_filings"])` or
  `build_connector_tools(["sec_filings"])` opts in, using the no-arg
  `EnabledSecFilingsConnectorTool` so registry instantiation stays enabled.
- **No fabrication.** Every result field is copied from the API payload. A
  filing with a missing/empty field is skipped; a response with no recent
  filings, malformed arrays, or no usable rows returns a failure — never a
  guessed accession number, date or URL.
- **SSRF boundary re-used, not replaced.** Fetches call the existing
  `tools/web_tools.py::is_public_http_url` guard with a no-DNS resolver that
  accepts only the fixed `data.sec.gov` host, and re-validate every redirect
  before following it (same pattern as `WebFetchTool`). `WebFetchTool` itself
  cannot carry this payload because it rejects JSON content types. Result URLs
  point at `www.sec.gov/Archives/...` and are **never fetched** by the tool.

Paid/credentialed structured-data services remain deliberately out of scope;
this connector answers the one documented question that needs structured data.

## 3. Security and regression constraints (retained for any future connector)

- Network access must be opt-in (`research_mode=live`); mandatory tests stay
  offline and $0.
- All fetches must pass the SSRF guard (`tools/web_tools.py::is_public_http_url`,
  per-hop redirect validation) and `Settings.blocked_domain_list()`.
- Results must be normalized through `SourceSearchOutput` / `hit()` so they
  cannot bypass no-fabrication synthesis rules.
- Calls must be capped and bounded. This connector makes at most two GETs per
  invocation with byte/redirect/time limits and a descriptive User-Agent; it is
  keyless, so no secret can enter metadata, logs, reports or tests
  (`observability/redaction.py` conventions still apply).

## 4. Verification performed

- `tests/unit/test_sec_connector.py` (9 tests, all fakes/`httpx.MockTransport`,
  no DNS or network): disabled-by-default zero-call behaviour, structured-data
  definition, two-CIK comparison using only real payload fields, form/limit
  bounds, invalid-input rejection, malformed-payload fail-closed, SSRF host
  allowlisting, blocked redirect/non-JSON responses, and registry opt-in.
- `ruff check` and `mypy --strict` pass on the new/changed tool modules.
- Source-level audit of `tools/`, `core/config.py`, `api/research_service.py`,
  `docs/LIVE_MODE.md` and `internal-docs/ROADMAP.md`; existing offline provider
  tests remain the regression baseline. **No live SEC/EDGAR call was made** —
  live behaviour is an operator action, not part of the mandatory suite.
