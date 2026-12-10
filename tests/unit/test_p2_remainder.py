from __future__ import annotations

import asyncio
import re
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from deep_research.demo.sources import demo_live_findings, load_demo_sources
from deep_research.core.orchestration.master_research_orchestrator import MasterResearchOrchestrator
from deep_research.domain.research.research_state import ResearchState
from deep_research.runtime import ExecutionHarness, FailureKind, RuntimeControlError, RuntimeLimits
from deep_research.verification.publication_gate import apply_publication_gate, build_publication_gate


def test_partial_report_is_labeled_unverified_and_blocked() -> None:
    state = ResearchState(request_id=uuid4())
    report = {
        "content": "Findings from completed work.",
        "partial": True,
        "partial_reason": "timeout: research stage exceeded 2 seconds",
        "claims": [],
        "citations": [],
    }
    state.metadata["partial_report"] = report["partial_reason"]
    orchestrator = object.__new__(MasterResearchOrchestrator)
    orchestrator.research_state = state
    orchestrator._mark_partial_report(report)

    gate = build_publication_gate(report, state)
    apply_publication_gate(report, state)

    assert gate["status"] == "blocked"
    assert gate["verified"] is False
    assert report["verified"] is False
    assert report["publication_status"] == "blocked"
    assert "Partial report:" in report["content"]
    assert "timeout: research stage exceeded 2 seconds" in report["partial_reason"]


def test_partial_timeout_failure_is_exposed_in_report_runtime() -> None:
    state = ResearchState(request_id=uuid4(), metadata={"partial_report": "timeout: tool limit 0.01s",
                                                         "runtime": {"failure_count": 0}})
    orchestrator = object.__new__(MasterResearchOrchestrator)
    orchestrator.research_state = state
    orchestrator.execution_harness = None
    error = RuntimeControlError(
        "Tool operation 'search' timed out",
        failure_kind=FailureKind.TIMEOUT,
        operation="search",
        details={"stage": "tool", "limit_seconds": 0.01},
    )
    orchestrator._remember_runtime_failure(error)
    report = {"content": "Partial findings."}
    orchestrator._mark_partial_report(report)

    last_failure = report["runtime"]["last_failure"]
    assert last_failure["failure_kind"] == "timeout"
    assert last_failure["details"]["stage"] == "tool"
    assert last_failure["details"]["limit_seconds"] == 0.01


@pytest.mark.asyncio
async def test_only_reports_marked_partial_are_gated_again() -> None:
    async def reporting_result(
        report: dict[str, object], *, partial_reason: str | None = None
    ) -> dict[str, object]:
        state = ResearchState(request_id=uuid4(), status="reporting", status_history=["reporting"])
        if partial_reason is not None:
            state.metadata["partial_report"] = partial_reason
        orchestrator = object.__new__(MasterResearchOrchestrator)
        orchestrator.research_state = state
        orchestrator._analysis_result = {"summary": "analysis"}
        orchestrator._plan = None
        orchestrator._build_context = Mock(return_value=None)
        orchestrator._gate_phase = AsyncMock(return_value=None)
        orchestrator._invoke_report_agent = AsyncMock(return_value=report)
        orchestrator._gate_after = AsyncMock()
        orchestrator._record_handoff = Mock()

        await orchestrator._reporting_phase()
        return report

    complete = {"content": "complete report"}
    complete_result = await reporting_result(complete)
    assert complete_result == {"content": "complete report"}

    partial_result = await reporting_result(
        {"content": "partial findings"}, partial_reason="timeout: tool limit 0.01s"
    )
    assert partial_result["partial"] is True
    assert partial_result["partial_reason"] == "timeout: tool limit 0.01s"
    assert partial_result["publication_status"] == "blocked"
    assert partial_result["verified"] is False
    assert partial_result["publication"]["errors"][0]["code"] == "partial_report"


@pytest.mark.asyncio
async def test_timeout_reason_is_recorded_in_runtime_report() -> None:
    limits = RuntimeLimits(
        max_tool_call_time_seconds=0.01,
        max_tool_retry_attempts=0,
        retry_backoff_seconds=0,
        retry_backoff_max_seconds=0,
    )
    harness = ExecutionHarness(limits)
    harness.start_session()
    harness.begin_iteration()

    async def slow_call() -> str:
        await asyncio.sleep(0.1)
        return "late"

    with pytest.raises(RuntimeControlError) as raised:
        await harness.execute_tool("search", slow_call)

    assert getattr(raised.value, "failure_kind", None) is FailureKind.TIMEOUT
    failure = harness.report().last_failure
    assert failure is not None
    assert failure["failure_kind"] == "timeout"
    assert failure["operation"] == "search"
    assert failure["details"]["stage"] == "tool"
    assert failure["details"]["limit_seconds"] == pytest.approx(0.01)


def test_demo_citation_ids_resolve_to_generated_citations() -> None:
    findings = demo_live_findings()
    sources = findings[0]["sources"]
    summary = findings[0]["summary"]
    cited_ids = [int(value) for value in re.findall(r"\[(\d+)\]", summary)]
    citation_ids = list(range(1, len(sources) + 1))

    assert cited_ids == citation_ids
    assert len({source["source_id"] for source in sources}) == len(sources)
    assert len(load_demo_sources()) == len(sources)


def test_complete_offline_report_gate_behavior_is_unchanged() -> None:
    state = ResearchState(request_id=uuid4())
    report = {"content": "A complete offline report.", "claims": [], "citations": []}

    gate = build_publication_gate(report, state)

    assert gate["status"] == "verified"
    assert gate["verified"] is True
