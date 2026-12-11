"""Offline, mocked-HTTP tests for Tavily-first live search (L6, M1, M2).

No test in this module reaches the network: every provider response is served
by ``httpx.MockTransport``. No real credential is read or logged.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from deep_research.core.agents.live_research_agent import LiveResearchAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.core.orchestration.master_research_orchestrator import _is_external_task, _source_row
from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research.research_task import ResearchTask
from deep_research.evidence.source import Source
from deep_research.tools.reliability import SearchReliability, SearchReliabilityConfig
from deep_research.tools.tool import ToolRequest
from deep_research.tools.web_tools import WebFetchTool, WebSearchTool

TAVILY_KEY = "tvly-TestKey1234567890"  # synthetic, never used against the real API

DDG_HTML = """<html><body>
<div><a class="result__a" href="https://paytm.example.org/competitor">Paytm competitor</a>
<a class="result__snippet">Real competitor facts</a></div>
</body></html>"""

WIKI = {"query": {"search": [{"title": "Paytm", "snippet": "Indian fintech company"}]}}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def no_sleep(delay: float) -> None:
    return None


def reliability(retries: int = 2) -> SearchReliability:
    return SearchReliability(
        SearchReliabilityConfig(max_retries=retries, backoff_seconds=0.0, max_backoff_seconds=0.0),
        sleeper=no_sleep,
    )


def search(handler: Any, **kwargs: Any) -> Any:
    tool = WebSearchTool(http_client=client(handler), **kwargs)
    return run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "paytm competitors", "limit": 5})))


# -- item 1: env var and documentation ---------------------------------------


def test_settings_reads_prefixed_tavily_key_and_empty_example_value() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    example = (root / ".env.example").read_text(encoding="utf-8")
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert "DEEP_RESEARCH_TAVILY_API_KEY=" in example
    assert any(line.strip() == "DEEP_RESEARCH_TAVILY_API_KEY=" for line in example.splitlines())
    assert any(line.strip() == ".env" for line in gitignore.splitlines())
    assert Settings(_env_file=None).tavily_api_key is None
    assert Settings.model_config["env_prefix"] == "DEEP_RESEARCH_"


# -- item 2/3/4: chain order, fallback logging, no fake data -----------------


def test_auto_chain_tries_tavily_then_ddg_then_wikipedia_in_order() -> None:
    hosts: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        hosts.append(str(r.url.host))
        if r.url.host == "api.tavily.com":
            return httpx.Response(401, json={"error": "bad key"})
        if r.url.host == "html.duckduckgo.com":
            return httpx.Response(202, text="<div class='anomaly-modal'>bot</div>")
        if r.url.host == "lite.duckduckgo.com":
            return httpx.Response(200, text="<html><body><a rel='nofollow' href='https://ok.example/x'>X</a></body></html>")
        raise AssertionError(f"unexpected host {r.url.host}")

    res = search(handler, tavily_api_key=SecretStr(TAVILY_KEY), reliability=reliability(0))
    assert res.success and res.metadata["provider"] == "duckduckgo_lite"
    assert hosts[:3] == ["api.tavily.com", "html.duckduckgo.com", "lite.duckduckgo.com"]

    hosts.clear()

    def wiki_handler(r: httpx.Request) -> httpx.Response:
        hosts.append(str(r.url.host))
        if r.url.host == "api.tavily.com":
            return httpx.Response(429)
        if "duckduckgo.com" in str(r.url.host):
            return httpx.Response(202, text="challenge-form")
        return httpx.Response(200, json=WIKI)

    res = search(wiki_handler, tavily_api_key=SecretStr(TAVILY_KEY), reliability=reliability(0))
    assert res.success and res.metadata["provider"] == "wikipedia"
    assert hosts[-1] == "en.wikipedia.org"


def test_tavily_timeout_and_quota_failures_log_reason_without_key(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="deep_research.tools.web_tools")
    calls: dict[str, int] = {}

    def handler(r: httpx.Request) -> httpx.Response:
        host = str(r.url.host)
        calls[host] = calls.get(host, 0) + 1
        if host == "api.tavily.com":
            return httpx.Response(429)
        if host == "html.duckduckgo.com":
            return httpx.Response(200, text=DDG_HTML)
        return httpx.Response(503)

    res = search(handler, tavily_api_key=SecretStr(TAVILY_KEY), reliability=reliability(0))
    assert res.success and res.metadata["provider"] == "duckduckgo_html"
    assert calls["api.tavily.com"] == 1
    logged = caplog.text
    assert "tavily" in logged and "rate_limited" in logged
    assert TAVILY_KEY not in logged and "Bearer" not in logged


def test_all_providers_failing_returns_no_fake_results(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="deep_research.tools.web_tools")
    res = search(lambda r: httpx.Response(503), tavily_api_key=SecretStr(TAVILY_KEY), reliability=reliability(0))
    assert not res.success
    assert "example.com" not in str(res.output)
    assert "tavily" in caplog.text and "duckduckgo_html" in caplog.text and "wikipedia" in caplog.text


def test_tavily_retries_quota_429_with_injected_backoff() -> None:
    calls = 0

    def handler(r: httpx.Request) -> httpx.Response:
        nonlocal calls
        if r.url.host == "api.tavily.com":
            calls += 1
            if calls < 3:
                return httpx.Response(429)
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"title": "Real competitor", "url": "https://paytm.example.net/competitor", "content": "facts"},
                    ]
                },
            )
        return httpx.Response(202, text="")

    res = search(handler, provider="tavily", tavily_api_key=SecretStr(TAVILY_KEY), reliability=reliability(2))
    assert res.success and calls == 3
    assert res.metadata["provider"] == "tavily"
    assert [h["url"] for h in res.output.results] == ["https://paytm.example.net/competitor"]


def test_tavily_401_is_terminal_and_falls_back_once() -> None:
    calls = 0

    def handler(r: httpx.Request) -> httpx.Response:
        nonlocal calls
        if r.url.host == "api.tavily.com":
            calls += 1
            return httpx.Response(401)
        return httpx.Response(200, text=DDG_HTML)

    res = search(handler, tavily_api_key=SecretStr(TAVILY_KEY), reliability=reliability(2))
    assert res.success and calls == 1 and res.metadata["provider"] == "duckduckgo_html"


def test_duckduckgo_timeout_retries_then_returns_hits() -> None:
    calls = 0

    def handler(r: httpx.Request) -> httpx.Response:
        nonlocal calls
        if r.url.host == "html.duckduckgo.com":
            calls += 1
            if calls < 3:
                raise httpx.ReadTimeout("temporary")
            return httpx.Response(200, text=DDG_HTML)
        return httpx.Response(404)

    res = search(handler, provider="duckduckgo", reliability=reliability(2))
    assert res.success and calls == 3 and res.metadata["provider"] == "duckduckgo_html"


# -- item 3: provider shown on sources, citations, report metadata -----------


def test_live_agent_stamps_provider_on_sources_and_result_metadata() -> None:
    c = client(lambda r: httpx.Response(200, text=DDG_HTML) if r.url.host == "html.duckduckgo.com" else httpx.Response(404))
    agent = LiveResearchAgent(
        search_tool=WebSearchTool(http_client=c, reliability=reliability(0)),
        fetch_tool=WebFetchTool(http_client=c, url_validator=lambda u: u.startswith("http")),
        max_fetch=1,
    )
    res = run(
        agent.execute_task(ResearchTask(plan_id=__import__("uuid").uuid4(), description="Paytm competitors", objective="Paytm competitors"))
    )
    assert res.success
    assert res.output["source_objects"][0].metadata["provider"] == "duckduckgo_html"
    assert res.metadata["provider"] == "duckduckgo_html"
    assert res.metadata["search_providers"] == ["duckduckgo_html"]


def test_source_row_keeps_provider_for_web_sources() -> None:
    source = Source(
        url="https://paytm.example.org/a",  # type: ignore[arg-type]
        title="A",
        metadata={"tool_identifier": "live_web_search", "query": "q", "provider": "tavily"},
    )
    row = _source_row(source)
    assert row is not None
    assert row["provider"] == "tavily" and row["tool"] == "live_web_search"


def test_report_citations_and_metadata_expose_provider() -> None:
    import uuid

    state = ResearchState(request_id=uuid.uuid4())
    state.metadata["live_findings"] = [
        {
            "objective": "Paytm competitors",
            "summary": "One real competitor [1].",
            "provider": "tavily",
            "search_providers": ["tavily", "duckduckgo"],
            "sources": [
                {"source_id": "s1", "url": "https://paytm.example.org/a", "title": "A", "provider": "tavily", "tool": "live_web_search"}
            ],
        }
    ]
    report = run(DeterministicReportAgent().generate_report(state, {"claims": [], "summary": "x"}))
    assert report["citations"][0]["provider"] == "tavily"
    assert "via tavily" in report["content"]
    # Provenance is derived from cited sources, not from the finding's declared list.
    assert report["metadata"]["search_providers"] == ["tavily"]


# -- item 5: external API budget ---------------------------------------------


@pytest.mark.parametrize("tool", ["web_search", "web_fetch"])
def test_planner_web_tools_consume_external_api_budget(tool: str) -> None:
    import uuid

    task = ResearchTask(plan_id=uuid.uuid4(), description="x", objective="x", assigned_tool=tool)
    assert _is_external_task(task) is True


def test_web_search_budget_is_enforced_by_harness() -> None:
    import uuid

    from deep_research.runtime import ExecutionHarness, RuntimeControlError, RuntimeLimits

    limits = RuntimeLimits(max_external_api_calls=0)
    harness = ExecutionHarness(limits, sleeper=no_sleep)
    harness.start_session()
    task = ResearchTask(plan_id=uuid.uuid4(), description="x", objective="x", assigned_tool="web_search")

    async def operation() -> str:
        return "unreachable"

    with pytest.raises(RuntimeControlError):
        run(harness.execute_tool("web_search", operation, external_api=_is_external_task(task)))


def test_orchestrator_charges_web_search_only_in_live_mode() -> None:
    """Offline fake web_search must stay free; the same planner label is charged in live mode."""
    import uuid

    from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
    from deep_research.runtime import ExecutionHarness, RuntimeControlError, RuntimeLimits
    from deep_research.tools.tool import ToolResult

    class _Agent:
        async def execute_task(self, task: Any, context: Any = None) -> ToolResult:
            return ToolResult(success=True, tool_name="web_search")

    task = ResearchTask(plan_id=uuid.uuid4(), description="x", objective="x", assigned_tool="web_search")
    for live_mode in (True, False):
        harness = ExecutionHarness(RuntimeLimits(max_external_api_calls=0), sleeper=no_sleep)
        harness.start_session()
        orchestrator = MasterResearchOrchestrator(
            None,
            _Agent(),
            None,
            None,
            None,  # type: ignore[arg-type]
            execution_harness=harness,
            live_mode=live_mode,
        )
        if live_mode:
            with pytest.raises(RuntimeControlError):
                run(orchestrator._invoke_research_agent(task, None))
        else:
            run(orchestrator._invoke_research_agent(task, None))
            assert harness.budget.snapshot().external_api_calls == 0


# -- Bugbot review follow-ups -------------------------------------------------


def test_default_provider_and_chain_budgets_fit_tool_limit() -> None:
    """HIGH: production defaults must leave room for later fallback providers."""
    from deep_research.tools.web_tools import _SEARCH_DEADLINE_SECONDS

    tool = WebSearchTool(tavily_api_key=SecretStr(TAVILY_KEY))
    cfg = tool.reliability.config
    assert cfg.max_retries == 1
    assert 0 < cfg.timeout_seconds <= 8.0
    assert 0 < cfg.total_budget_seconds <= 8.0
    assert cfg.timeout_seconds * (cfg.max_retries + 1) <= 8.0
    assert _SEARCH_DEADLINE_SECONDS < 30.0


def test_hanging_tavily_still_falls_back_to_ddg_within_tool_limit() -> None:
    """HIGH: a slow primary must not consume the whole 30s tool budget."""
    calls = 0

    async def handler(r: httpx.Request) -> httpx.Response:
        nonlocal calls
        if r.url.host == "api.tavily.com":
            calls += 1
            await asyncio.sleep(5)  # never completes before its deadline
        return httpx.Response(200, text=DDG_HTML)

    tool = WebSearchTool(
        tavily_api_key=SecretStr(TAVILY_KEY),
        http_client=client(handler),
        reliability=SearchReliability(
            SearchReliabilityConfig(
                max_retries=1, timeout_seconds=0.15, total_budget_seconds=0.4, backoff_seconds=0.0, max_backoff_seconds=0.0
            ),
            sleeper=no_sleep,
        ),
    )
    started = time.monotonic()
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "paytm competitors", "limit": 5})))
    elapsed = time.monotonic() - started
    assert res.success and res.metadata["provider"] == "duckduckgo_html"
    assert calls == 2  # one retry only
    assert elapsed < 3.0


def test_all_providers_timing_out_is_a_timeout_failure_not_empty_success() -> None:
    """MEDIUM: wait_for expiry must be recorded as a failure, never an empty hit."""

    async def handler(r: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, text=DDG_HTML)

    tool = WebSearchTool(
        http_client=client(handler),
        reliability=SearchReliability(
            SearchReliabilityConfig(
                max_retries=0, timeout_seconds=0.1, total_budget_seconds=0.3, backoff_seconds=0.0, max_backoff_seconds=0.0
            ),
            sleeper=no_sleep,
        ),
    )
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "paytm competitors", "limit": 5})))
    assert not res.success
    assert res.metadata["failure_kind"] == "timeout"
    assert "results" not in (res.output or {})


def test_timeout_after_captured_http_error_is_reported_as_timeout() -> None:
    """A wait_for/budget timeout must not be masked by an earlier HTTP error."""
    from deep_research.tools.reliability import SearchFailure, SearchFailureKind, SearchOutcome

    class _TimeoutAfterHttpError(SearchReliability):
        async def run(self, provider: str, call: Any, *, limit: int, config: Any = None) -> SearchOutcome:
            try:
                await call()  # records the earlier HTTP failure in `_run_backend`
            except Exception:
                pass
            return SearchOutcome(
                success=False,
                provider=provider,
                attempts=2,
                failures=[
                    SearchFailure(provider=provider, kind=SearchFailureKind.UNKNOWN, message="http failure", attempt=1),
                    SearchFailure(provider=provider, kind=SearchFailureKind.TIMEOUT, message="timed out", attempt=2),
                ],
            )

    tool = WebSearchTool(
        provider="tavily",
        tavily_api_key=SecretStr(TAVILY_KEY),
        http_client=client(lambda r: httpx.Response(500)),
        reliability=_TimeoutAfterHttpError(SearchReliabilityConfig(max_retries=1)),
    )
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "paytm competitors"})))
    assert not res.success
    assert res.metadata["failure_kind"] == "timeout"


def test_all_providers_exhausted_without_exception_is_unavailable() -> None:
    """MEDIUM: a failed-but-not-timeout chain must also be a non-success result."""
    from deep_research.tools.reliability import SearchFailure, SearchFailureKind, SearchOutcome

    class _FailedReliability(SearchReliability):
        async def run(self, provider: str, call: Any, *, limit: int, config: Any = None) -> SearchOutcome:
            return SearchOutcome(
                success=False,
                provider=provider,
                failures=[SearchFailure(provider=provider, kind=SearchFailureKind.UNKNOWN, message="provider unavailable", attempt=1)],
            )

    tool = WebSearchTool(
        provider="tavily",
        tavily_api_key=SecretStr(TAVILY_KEY),
        http_client=client(lambda r: httpx.Response(200, json={"results": []})),
        reliability=_FailedReliability(SearchReliabilityConfig(max_retries=0)),
    )
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "paytm competitors"})))
    assert not res.success and res.metadata["failure_kind"] == "unavailable"


def test_empty_search_records_no_provider() -> None:
    """MEDIUM: an empty call with a configured name must not stamp provenance."""
    from deep_research.core.agents.live_research_agent import _ToolRun

    c = client(lambda r: httpx.Response(200, text="<html><body></body></html>"))
    tool = WebSearchTool(http_client=c, reliability=reliability(0))
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "paytm competitors"})))
    assert res.metadata.get("provider") is None
    agent = LiveResearchAgent(
        search_tool=tool,
        fetch_tool=WebFetchTool(http_client=c, url_validator=lambda u: u.startswith("http")),
    )
    tracker = _ToolRun()
    run(agent._search(tracker, "paytm competitors"))
    assert tracker.hits == [] and tracker.providers == []


def test_report_metadata_ignores_provider_without_cited_sources() -> None:
    import uuid

    state = ResearchState(request_id=uuid.uuid4())
    state.metadata["live_findings"] = [
        {
            "objective": "No results",
            "summary": "Nothing found.",
            "provider": "auto",
            "search_providers": ["auto"],
            "sources": [],
        }
    ]
    report = run(DeterministicReportAgent().generate_report(state, {"claims": [], "summary": "x"}))
    assert report["metadata"]["search_providers"] == []
    assert report["metadata"]["provider"] is None


# -- round 2 review follow-ups -----------------------------------------------


def test_provider_failure_logs_never_leak_query(caplog: pytest.LogCaptureFixture) -> None:
    """Security: failure WARNINGs must not contain the GET URL or research query."""

    seen: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(str(r.url))
        return httpx.Response(429, text="blocked")

    tool = WebSearchTool(
        provider="duckduckgo",
        http_client=client(handler),
        reliability=SearchReliability(
            SearchReliabilityConfig(
                max_retries=0, timeout_seconds=0.5, total_budget_seconds=0.5, backoff_seconds=0.0, max_backoff_seconds=0.0
            ),
            sleeper=no_sleep,
        ),
    )
    with caplog.at_level(logging.WARNING, logger="deep_research.tools.web_tools"):
        res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "SECRET_TOPIC", "limit": 5})))

    assert not res.success
    assert any("SECRET_TOPIC" in url for url in seen)  # a failing GET really carried the query
    assert "SECRET_TOPIC" not in caplog.text
    assert "?q=" not in caplog.text


def test_deadline_exhaustion_after_empty_provider_is_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """An earlier empty result must not mask an untried remainder of the chain."""

    import deep_research.tools.web_tools as wt

    calls: list[str] = []

    async def handler(r: httpx.Request) -> httpx.Response:
        calls.append(str(r.url.host))
        if r.url.host == "html.duckduckgo.com":
            return httpx.Response(200, text="challenge-form")  # empty hits, no failure
        await asyncio.sleep(1)  # later providers cannot finish inside the chain deadline
        return httpx.Response(200, text="<html></html>")

    monkeypatch.setattr(wt, "_SEARCH_DEADLINE_SECONDS", 0.05)
    tool = WebSearchTool(
        provider="duckduckgo",
        http_client=client(handler),
        reliability=SearchReliability(
            SearchReliabilityConfig(
                max_retries=0, timeout_seconds=1.0, total_budget_seconds=1.0, backoff_seconds=0.0, max_backoff_seconds=0.0
            ),
            sleeper=no_sleep,
        ),
    )
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "SECRET_TOPIC", "limit": 5})))

    assert not res.success
    assert res.metadata["failure_kind"] == "timeout"
    assert len(calls) < 4  # the chain did not reach every provider


def test_all_providers_empty_is_a_successful_empty_result() -> None:
    """A fully traversed chain with no hits is the only legitimate empty success."""

    calls = 0

    def handler(r: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if r.url.host in ("html.duckduckgo.com", "lite.duckduckgo.com"):
            return httpx.Response(200, text="anomaly-modal")  # challenge -> no hits
        return httpx.Response(200, json={})  # Wikipedia / DDG Instant -> no hits

    tool = WebSearchTool(provider="duckduckgo", http_client=client(handler), reliability=reliability(0))
    res = run(tool.execute(ToolRequest(tool_name="s", parameters={"query": "SECRET_TOPIC", "limit": 5})))

    assert res.success
    assert res.metadata["result_count"] == 0
    assert res.metadata["provider"] is None
    assert calls == 4
