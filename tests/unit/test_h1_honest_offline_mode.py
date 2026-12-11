"""H1: honest offline/demo labelling and a real live demo profile.

These tests are intentionally offline and free: no search provider is called.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import uuid4

from pydantic import SecretStr

from deep_research.api.research_service import (
    ResearchApplication,
    ResearchSubmission,
    _normalize_report,
)
from deep_research.core.agents.live_analysis_agent import LiveAnalysisAgent
from deep_research.core.agents.live_research_agent import LiveResearchAgent
from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.core.config import Settings
from deep_research.demo import DEMO_BANNER
from deep_research.demo.agent import DeterministicResearchAgent
from deep_research.demo.tools import (
    DEMO_DOCUMENT_READER_TOOL_ID,
    DEMO_WEB_SEARCH_TOOL_ID,
    DemoDocumentReaderTool,
    DemoWebSearchTool,
)
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import ResearchState
from deep_research.tools.tool import ToolRequest
from deep_research.tools.web_tools import WebSearchTool

REPO = Path(__file__).resolve().parents[2]


# ----- renamed, explicitly synthetic tools -------------------------------------------------------


def test_demo_tools_have_unmistakable_identifiers_and_metadata() -> None:
    search = DemoWebSearchTool()
    definition = search.get_definition()
    assert definition.identifier == DEMO_WEB_SEARCH_TOOL_ID == "demo_web_search"
    assert "SYNTHETIC" in definition.description.upper()
    assert definition.network_required is False

    result = asyncio.run(search.execute(ToolRequest(tool_name=DEMO_WEB_SEARCH_TOOL_ID, parameters={"query": "fish", "limit": 3})))
    assert result.success and result.tool_name == "demo_web_search"
    assert result.metadata["synthetic"] is True
    assert result.metadata["research_mode"] == "offline"
    for row in result.output.results:  # type: ignore[union-attr]
        assert row["url"].startswith("https://example.com/")
        assert "SYNTHETIC DEMO DATA" in row["snippet"]

    reader = DemoDocumentReaderTool()
    assert reader.get_definition().identifier == DEMO_DOCUMENT_READER_TOOL_ID
    assert reader.name == "demo_document_reader"


def test_demo_agent_registers_only_named_demo_web_tools() -> None:
    agent = DeterministicResearchAgent()
    assert agent.registry.get_definition("web_search") is None
    assert agent.registry.get_definition("document_reader") is None
    assert agent.registry.get_definition(DEMO_WEB_SEARCH_TOOL_ID) is not None
    assert agent.registry.get_definition(DEMO_DOCUMENT_READER_TOOL_ID) is not None
    assert all(agent.registry.get_definition(t) is None for t in ("live_web_search", "live_web_fetch"))


# ----- live mode never uses the fake tools -------------------------------------------------------


def test_live_mode_never_uses_demo_tools(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    app = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="live",
            openrouter_api_key=SecretStr("offline-test-key"),
        )
    )
    # Keep the test network-free: no provider gateway is ever constructed.
    monkeypatch.setattr(app, "_bounded_gateway", lambda *a, **k: None)
    agent = app._build_research_agent()

    assert isinstance(agent, LiveResearchAgent)
    assert isinstance(agent.search_tool, WebSearchTool)
    assert not isinstance(agent.search_tool, (DemoWebSearchTool, DemoDocumentReaderTool))
    tools = [agent.search_tool, agent.fetch_tool, *agent.source_tools.values(), *agent.media_tools.values()]
    assert not any(isinstance(t, (DemoWebSearchTool, DemoDocumentReaderTool)) for t in tools)
    assert not any(getattr(t, "name", "").startswith("demo_") for t in tools)


def test_live_tools_never_expose_demo_identifiers_or_example_placeholders(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Live mode cannot surface synthetic demo data, even through a tool definition."""
    app = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="live",
            openrouter_api_key=SecretStr("offline-test-key"),
        )
    )
    monkeypatch.setattr(app, "_bounded_gateway", lambda *a, **k: None)
    agent = app._build_research_agent()
    tools = [agent.search_tool, agent.fetch_tool, *agent.source_tools.values(), *agent.media_tools.values()]
    definitions = [tool.get_definition() for tool in tools]
    assert not {d.identifier for d in definitions} & {"demo_web_search", "demo_document_reader"}
    for definition in definitions:
        assert not definition.identifier.startswith("demo_")
        assert "example.com" not in f"{definition.name} {definition.description}".lower()


def test_offline_planner_assigns_demo_tools_and_live_planner_does_not() -> None:
    from deep_research.core.agents.planning_agent import DeterministicPlanningAgent
    from deep_research.domain.research_request import ResearchRequest

    request = ResearchRequest(objective="What are the benefits of solar?")
    state = ResearchState(request_id=uuid4())
    offline_plan = asyncio.run(DeterministicPlanningAgent(web_tool="demo_web_search").create_plan(request, state))
    live_plan = asyncio.run(DeterministicPlanningAgent(web_tool="web_search").create_plan(request, state))
    assert offline_plan.tasks and all(t.assigned_tool == "demo_web_search" for t in offline_plan.tasks)
    assert live_plan.tasks and all(t.assigned_tool == "web_search" for t in live_plan.tasks)

    service_source = (REPO / "src" / "deep_research" / "api" / "research_service.py").read_text(encoding="utf-8")
    assert '"web_search" if self.settings.research_mode == "live" else "demo_web_search"' in service_source


# ----- offline reports are labelled end to end ---------------------------------------------------


def test_offline_report_is_synthetic_from_header_to_coverage() -> None:
    app = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="offline",
            ephemeral_session_repository=True,
            long_term_memory="off",
            self_improvement=False,
        )
    )
    response = asyncio.run(app.submit(ResearchSubmission(objective="Benefits of community solar")))

    assert response.status == "completed", response.error
    assert response.synthetic is True
    assert response.research_mode == "offline"
    assert response.agent_mode == "deterministic"
    report = response.report or {}
    assert report["synthetic"] is True
    assert report["research_mode"] == "offline"
    assert str(report["content"]).startswith(f"**{DEMO_BANNER}**")
    claims = report["claims"]
    assert isinstance(claims, list)
    assert all(isinstance(c, dict) and c["confidence"] == 0.0 for c in claims)
    coverage = report["coverage"]
    assert isinstance(coverage, dict)
    assert coverage["synthetic"] is True
    assert coverage["question_counts"]["not answered (demo)"] == len(coverage["questions"])
    assert all(q["status"] == "not answered (demo)" and q["confidence"] == 0.0 for q in coverage["questions"])
    assert "confidence: 0.0" in str(report["content"])


def test_live_report_agent_does_not_mark_a_live_report_synthetic() -> None:
    report = asyncio.run(
        DeterministicReportAgent(synthetic=False).generate_report(
            ResearchState(request_id=uuid4()), {"claims": [], "summary": "Real findings"}
        )
    )
    assert report["synthetic"] is False
    assert report["research_mode"] == "live"
    assert not str(report["content"]).startswith(DEMO_BANNER)


def test_live_run_with_empty_findings_is_honest_and_never_demo() -> None:
    """Bugbot HIGH: no live excerpts must yield an honest live report, not demo claims."""
    state = ResearchState(request_id=uuid4())
    state.metadata["objective"] = "What is the evidence for community solar?"
    plan = ResearchPlan(request_id=uuid4(), objective=str(state.metadata["objective"]), tasks=[])
    analysis = asyncio.run(LiveAnalysisAgent().analyze(state, plan))
    assert analysis["analysis_mode"] == "live_no_evidence"
    assert analysis["claims"] == []
    assert analysis["summary"] == "No live evidence found for this question"

    report = asyncio.run(DeterministicReportAgent(synthetic=False).generate_report(state, analysis, plan=plan))
    assert report["synthetic"] is False
    assert report["research_mode"] == "live"
    assert report["claims"] == []
    assert "demo" not in str(report).casefold()
    coverage = report["coverage"]
    assert coverage["question_counts"]["not answered (no live evidence)"] == len(coverage["questions"])
    assert all(q["status"] == "not answered (no live evidence)" and q["confidence"] == 0.0 for q in coverage["questions"])
    assert coverage["evidence_coverage"]["confidence"] == 0.0


def test_reloaded_pre_h1_offline_snapshot_keeps_demo_labels() -> None:
    """Bugbot MEDIUM: current live settings must not relabel a stored offline run."""
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Legacy offline report",
        "content": "Research Report: old demo output",
        "claims": [],
        "mode": "offline_deterministic",
        "sources_consulted": ["https://example.com/result/1"],
        "agent_mode": "unknown",
    }
    app = ResearchApplication(Settings(_env_file=None, research_mode="live"))
    response = app._response(state)

    assert response.synthetic is True
    assert response.research_mode == "offline"
    assert response.agent_mode == "unknown"
    assert response.report is not None
    assert response.report["synthetic"] is True
    assert response.report["research_mode"] == "offline"
    assert response.report["agent_mode"] == "unknown"


def test_reloaded_unknown_snapshot_never_claims_live() -> None:
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Legacy report",
        "content": "Some findings",
        "claims": [],
        "agent_mode": "unknown",
    }
    app = ResearchApplication(Settings(_env_file=None, research_mode="live"))
    response = app._response(state)

    assert response.synthetic is None
    assert response.research_mode == "unknown"
    assert response.agent_mode == "unknown"  # stored "unknown" is not rewritten by current policy
    assert response.report is not None
    assert response.report["synthetic"] is None
    assert response.report["research_mode"] == "unknown"
    assert response.report["agent_mode"] == "unknown"


def test_reloaded_explicit_live_snapshot_is_respected() -> None:
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Real report",
        "content": "Real findings",
        "claims": [],
        "synthetic": False,
        "research_mode": "live",
        "agent_mode": "llm_with_fallback",
    }
    app = ResearchApplication(Settings(_env_file=None, research_mode="offline"))
    response = app._response(state)
    assert response.synthetic is False
    assert response.research_mode == "live"
    assert response.agent_mode == "llm_with_fallback"


def test_reloaded_live_snapshot_mentioning_example_com_is_never_synthetic() -> None:
    """Bugbot MEDIUM: prose/citation-text mentions of example.com are not demo proof."""
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "What example.com says about the open web",
        "content": "This live report discusses example.com and similar domains in its text.",
        "claims": [],
        "citations": [
            {"number": 1, "url": "https://real-source.org/study", "title": "example.com overview"},
        ],
        "sources_consulted": ["https://real-source.org/study"],
        "agent_mode": "unknown",
    }
    response = ResearchApplication(Settings(_env_file=None, research_mode="live"))._response(state)
    assert response.synthetic is None
    assert response.research_mode == "unknown"
    assert response.report is not None
    assert response.report["synthetic"] is None
    assert response.report["research_mode"] == "unknown"


def test_reloaded_pre_h1_snapshot_with_structured_demo_signals_stays_offline() -> None:
    """Demo tool ids and demo-host citation URLs are strong structured signals."""
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Legacy offline report",
        "content": "old demo output",
        "claims": [],
        "tools": [DEMO_WEB_SEARCH_TOOL_ID],
        "tool_calls": [{"tool_name": DEMO_DOCUMENT_READER_TOOL_ID}],
        "citations": [{"number": 1, "url": "https://example.com/result/1", "title": "Result"}],
        "sources_consulted": [{"source": "example.com"}],
        "agent_mode": "unknown",
    }
    response = ResearchApplication(Settings(_env_file=None, research_mode="live"))._response(state)
    assert response.synthetic is True
    assert response.research_mode == "offline"
    assert response.agent_mode == "unknown"
    assert response.report is not None
    assert response.report["synthetic"] is True
    assert response.report["research_mode"] == "offline"


def test_reloaded_pre_h1_snapshot_with_string_list_demo_signals_stays_offline() -> None:
    """Bugbot follow-up: bare strings in tool/source lists retain their field name."""
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Legacy offline report",
        "content": "old demo output",
        "claims": [],
        "tools": [DEMO_WEB_SEARCH_TOOL_ID],
        "sources_consulted": ["https://example.com/result/1"],
        "agent_mode": "unknown",
    }
    response = ResearchApplication(Settings(_env_file=None, research_mode="live"))._response(state)
    assert response.synthetic is True
    assert response.research_mode == "offline"


def test_explicit_live_snapshot_mentioning_example_com_stays_live() -> None:
    """Explicit stored honesty fields always survive, even with example.com prose."""
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Real report about example.com",
        "content": "example.com was discussed in the text.",
        "claims": [],
        "synthetic": False,
        "research_mode": "live",
        "agent_mode": "llm_with_fallback",
    }
    response = ResearchApplication(Settings(_env_file=None, research_mode="offline"))._response(state)
    assert response.synthetic is False
    assert response.research_mode == "live"
    assert response.agent_mode == "llm_with_fallback"


def test_explicit_synthetic_snapshot_is_always_preserved() -> None:
    state = ResearchState(request_id=uuid4())
    state.metadata["report"] = {
        "title": "Demo report",
        "content": "synthetic output",
        "claims": [],
        "synthetic": True,
        "research_mode": "offline_demo",
        "agent_mode": "deterministic",
    }
    response = ResearchApplication(Settings(_env_file=None, research_mode="live"))._response(state)
    assert response.synthetic is True
    assert response.research_mode == "offline_demo"
    assert response.agent_mode == "deterministic"


def test_normalizer_does_not_invent_an_agent_mode() -> None:
    unknown = _normalize_report({"title": "x"})
    assert unknown["agent_mode"] == "unknown"


def test_reported_agent_mode_matches_the_effective_policy() -> None:
    offline = ResearchApplication(Settings(_env_file=None))
    assert offline.resolved_agent_mode == "deterministic"
    live_no_key = ResearchApplication(Settings(_env_file=None, research_mode="live"))
    assert live_no_key.resolved_agent_mode == "deterministic"
    live_key = ResearchApplication(Settings(_env_file=None, research_mode="live", openrouter_api_key=SecretStr("offline-test-key")))
    assert live_key.resolved_agent_mode == "llm_with_fallback"
    live_deterministic = ResearchApplication(
        Settings(
            _env_file=None,
            research_mode="live",
            agent_mode="deterministic",
            openrouter_api_key=SecretStr("offline-test-key"),
        )
    )
    assert live_deterministic.resolved_agent_mode == "deterministic"


# ----- demo/live profile + dashboard honesty -----------------------------------------------------


def test_demo_live_profile_is_opt_in_and_pins_live_mode() -> None:
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert "api-demo-live:" in compose
    assert 'profiles: ["demo-live"]' in compose
    assert "DEEP_RESEARCH_RESEARCH_MODE: live" in compose
    assert "DEEP_RESEARCH_RESEARCH_MODE: ${DEEP_RESEARCH_RESEARCH_MODE:-offline}" in compose
    env_example = (REPO / ".env.example").read_text(encoding="utf-8")
    assert "DEEP_RESEARCH_RESEARCH_MODE=offline" in env_example
    assert "docker compose --profile demo-live" in env_example


def test_dashboard_demo_mode_does_not_force_offline() -> None:
    app_source = (REPO / "src" / "deep_research" / "dashboard" / "app.py").read_text(encoding="utf-8")
    assert 'return "offline" if DEMO' not in app_source
    assert "def effective_mode() -> str:" in app_source
    assert 'return str(prefs.load()["default_mode"])' in app_source
    assert "Research: {e(active_mode)}" in app_source
    assert 'mode_label = "OFFLINE DEMO" if active_mode == "offline" else "LIVE"' in app_source
    assert DEMO_BANNER.split(" – ")[0] in app_source
    # The Interview/Demo Mode toggle was removed at the owner's request; the
    # header still shows the real mode independently of that stored preference.
    assert "It does NOT change the research mode" not in app_source


def test_readme_explains_synthetic_offline_and_real_live() -> None:
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert DEMO_BANNER in readme
    assert "demo_web_search" in readme
    assert "--profile demo-live" in readme
