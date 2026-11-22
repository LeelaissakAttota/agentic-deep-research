"""P6-02: opt-in SEC EDGAR connector. Fakes only - zero network/DNS calls."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

import httpx

from deep_research.domain.modality import Modality
from deep_research.tools.registry import (
    CONNECTOR_TOOL_IDS,
    build_connector_tools,
    default_registry,
    parse_connector_tools,
)
from deep_research.tools.sec_connector import (
    JUSTIFYING_QUESTION,
    SEC_CONNECTOR_ID,
    SecFilingsConnectorTool,
    is_sec_data_url,
)
from deep_research.tools.tool import ToolRequest

CIK_A = "320193"   # normalised to 0000320193
CIK_B = "0001018724"


def _payload(name: str, count: int = 2) -> dict[str, Any]:
    return {
        "name": name,
        "filings": {"recent": {
            "accessionNumber": [f"0000320193-24-0000{i}" for i in range(count)],
            "filingDate": [f"2024-0{i + 1}-02" for i in range(count)],
            "form": ["10-K" if i == 0 else "10-Q" for i in range(count)],
            "primaryDocument": [f"filing-{i}.htm" for i in range(count)],
        }},
    }


def _client(handler: Callable[[httpx.Request], httpx.Response], calls: list[httpx.Request]) -> httpx.AsyncClient:
    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)
    return httpx.AsyncClient(transport=httpx.MockTransport(wrapped))


def _run(tool: SecFilingsConnectorTool, **params: Any) -> Any:
    return asyncio.run(tool.execute(ToolRequest(tool_name=SEC_CONNECTOR_ID, parameters=params)))


def test_definition_is_opt_in_keyless_structured_data() -> None:
    tool = SecFilingsConnectorTool()
    definition = tool.get_definition()
    assert definition.identifier == SEC_CONNECTOR_ID
    assert definition.modality == Modality.STRUCTURED_DATA
    assert definition.cost_class == "FREE" and not definition.auth_required
    assert definition.metadata["opt_in"] is True and definition.metadata["keyless"] is True
    assert definition.metadata["justification_question"] == JUSTIFYING_QUESTION
    assert "two companies" in JUSTIFYING_QUESTION
    assert asyncio.run(tool.health_check()) is False


def test_disabled_connector_makes_no_network_call() -> None:
    calls: list[httpx.Request] = []
    tool = SecFilingsConnectorTool(http_client=_client(lambda r: httpx.Response(200, json={}), calls))
    result = _run(tool, cik_a=CIK_A, cik_b=CIK_B)
    assert result.success is False
    assert result.metadata["failure_kind"] == "disabled"
    assert calls == []


def test_compare_two_companies_uses_only_real_filings() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        name = "Alpha Corp" if "0000320193" in str(request.url) else "Beta Inc"
        return httpx.Response(200, json=_payload(name))

    result = _run(SecFilingsConnectorTool(enabled=True, http_client=_client(handler, calls)),
                  cik_a=CIK_A, cik_b=CIK_B, limit=2)
    assert result.success is True
    assert [str(c.url) for c in calls] == [
        "https://data.sec.gov/submissions/CIK0000320193.json",
        "https://data.sec.gov/submissions/CIK0001018724.json",
    ]
    assert all(c.headers["User-Agent"].startswith("deep-research") for c in calls)
    rows: list[dict[str, str]] = result.output.results
    assert len(rows) == 4
    assert [r["company"] for r in rows] == ["Alpha Corp"] * 2 + ["Beta Inc"] * 2
    assert [r["form"] for r in rows] == ["10-K", "10-Q", "10-K", "10-Q"]
    assert rows[0]["filing_date"] == "2024-01-02"
    assert rows[0]["accession_number"] == "0000320193-24-00000"
    assert rows[0]["url"].endswith("/00003201932400000/filing-0.htm")
    assert rows[0]["source_type"] == "structured_data" and rows[0]["provider"] == "sec_edgar"
    assert result.metadata["result_count"] == 4


def test_form_filter_and_limit_are_bounded() -> None:
    calls: list[httpx.Request] = []
    tool = SecFilingsConnectorTool(enabled=True, http_client=_client(
        lambda r: httpx.Response(200, json=_payload("Alpha Corp", count=5)), calls))
    result = _run(tool, cik_a=CIK_A, cik_b=CIK_B, form="10-q", limit=1)
    assert result.success is True
    assert all(r["form"] == "10-Q" for r in result.output.results)
    assert len(result.output.results) == 2  # one per company
    assert all("10-q" in r["content"].lower() or "10-Q" in r["content"] for r in result.output.results)


def test_invalid_input_rejected_without_network() -> None:
    calls: list[httpx.Request] = []
    tool = SecFilingsConnectorTool(enabled=True, http_client=_client(
        lambda r: httpx.Response(200, json={}), calls))
    for params in (
        {"cik_a": "not-a-cik", "cik_b": CIK_B},
        {"cik_a": CIK_A, "cik_b": CIK_A},
        {"cik_a": CIK_A},
    ):
        result = _run(tool, **params)
        assert result.success is False and result.metadata["failure_kind"] == "invalid_input"
    assert calls == []


def test_malformed_payload_fails_closed_without_fabrication() -> None:
    calls: list[httpx.Request] = []
    tool = SecFilingsConnectorTool(enabled=True, http_client=_client(
        lambda r: httpx.Response(200, json={"name": "Alpha Corp", "filings": {}}), calls))
    result = _run(tool, cik_a=CIK_A, cik_b=CIK_B)
    assert result.success is False
    assert result.metadata["failure_kind"] == "malformed_response"
    assert result.output is None
    assert "no data was fabricated" in result.error


def test_ssrf_guard_only_accepts_the_fixed_sec_host() -> None:
    assert is_sec_data_url("https://data.sec.gov/submissions/CIK0000320193.json") is True
    for bad in (
        "http://127.0.0.1:8080/submissions/CIK0000320193.json",
        "https://localhost/submissions/CIK0000320193.json",
        "https://data.sec.gov.evil.test/submissions/CIK1.json",
        "https://www.sec.gov/Archives/edgar/data/1/",
        "file:///etc/passwd",
        "",
    ):
        assert is_sec_data_url(bad) is False


def test_redirect_or_wrong_content_type_is_blocked() -> None:
    calls: list[httpx.Request] = []
    redirect = httpx.Response(302, headers={"Location": "https://example.com/steal"})
    result = _run(SecFilingsConnectorTool(enabled=True, http_client=_client(lambda r: redirect, calls)),
                  cik_a=CIK_A, cik_b=CIK_B)
    assert result.success is False and result.metadata["failure_kind"] == "blocked_url"
    assert len(calls) == 2  # one per company; the foreign redirect target is never fetched
    assert all(str(c.url).startswith("https://data.sec.gov/") for c in calls)

    calls.clear()
    text = httpx.Response(200, text="<html>not json</html>", headers={"content-type": "text/html"})
    result = _run(SecFilingsConnectorTool(enabled=True, http_client=_client(lambda r: text, calls)),
                  cik_a=CIK_A, cik_b=CIK_B)
    assert result.success is False and result.metadata["failure_kind"] == "unsupported_type"


def test_connector_is_opt_in_at_registry_level() -> None:
    assert CONNECTOR_TOOL_IDS == (SEC_CONNECTOR_ID,)
    assert parse_connector_tools(None) == [] and parse_connector_tools("off") == []
    assert parse_connector_tools("all") == list(CONNECTOR_TOOL_IDS)
    assert build_connector_tools() == {}
    assert list(build_connector_tools(["sec_filings"])) == [SEC_CONNECTOR_ID]
    assert SEC_CONNECTOR_ID not in default_registry().list_tools()
    assert SEC_CONNECTOR_ID in default_registry(connectors=["sec_filings"]).list_tools()
    cls = default_registry(connectors=["sec_filings"]).get(SEC_CONNECTOR_ID)
    assert cls is not None and asyncio.run(cls().health_check()) is True
