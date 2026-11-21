"""P4-03 — opt-in advisory live citation verification."""

from __future__ import annotations

import asyncio

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.tools.tool import ToolResult
from deep_research.verification.live import live_verify


class _Fetcher:
    def __init__(self, *, text: str | None = "Solar storage reliability improved in the field study.",
                 error: str | None = None) -> None:
        self.text, self.error, self.calls = text, error, []

    async def execute(self, request: object) -> ToolResult:  # type: ignore[override]
        self.calls.append(request)
        return ToolResult(success=self.text is not None, output=self.text,
                          error=self.error or "", tool_name="web_fetch")


def _report() -> dict[str, object]:
    return {
        "content": "Solar storage reliability improved [1].",
        "citations": [{"number": 1, "url": "https://example.com/study", "title": "study"}],
    }


def test_opt_in_defaults_off() -> None:
    settings = Settings(_env_file=None)
    assert settings.live_citation_verification is False
    assert settings.live_verify_max_sources == 5


def test_disabled_performs_no_network() -> None:
    fetcher = _Fetcher()
    result = asyncio.run(live_verify(_report(), {1: "evidence"}, fetcher=None))
    assert result["status"] == "disabled" and result["blocking"] is False
    assert fetcher.calls == []


def test_fake_fetch_is_advisory_and_does_not_rewrite_report() -> None:
    report = _report()
    report["verification"] = {"original": True}
    fetcher = _Fetcher()
    advisory = asyncio.run(live_verify(report, {1: "evidence"}, fetcher=fetcher))
    assert advisory["status"] == "checked" and advisory["checked"] == 1
    assert advisory["blocking"] is False
    assert advisory["results"][0]["method"] == "live-heuristic"
    assert report["verification"] == {"original": True}
    assert "live_verification" not in report  # caller decides where to store it


def test_blocked_or_missing_url_is_unavailable_not_fact() -> None:
    report = {"content": "claim [1].", "citations": [{"number": 1, "url": "http://169.254.169.254/x"}]}
    fetcher = _Fetcher(text=None, error="blocked_url")
    result = asyncio.run(live_verify(report, {}, fetcher=fetcher))
    assert result["status"] == "inconclusive"
    assert result["results"][0]["reason"] == "blocked_url"
    assert fetcher.calls  # request attempted through SSRF-guarded fetcher, not raw network


def test_agent_stores_live_verification_separately() -> None:
    agent = DeterministicReportAgent(live_verify=True, live_fetcher=_Fetcher())
    assert agent.live_verify is True and agent.live_fetcher is not None
