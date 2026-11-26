"""P5-06: Evidence Coverage Report — additive, deterministic, offline tests."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import EvaluationRecord, ResearchState
from deep_research.domain.research.research_task import ResearchTask
from deep_research.domain.research_request import ResearchRequest
from deep_research.persistence.contracts import ResearchSessionSnapshot
from deep_research.verification.coverage import build_coverage, coverage_markdown, dedupe_gaps


def make_state(
    *,
    objective: str = "What are the main risks of RAG in production?",
    gaps: tuple[str, ...] = (),
    history: tuple[tuple[str, ...], ...] = (),
    completed: tuple[object, ...] = (),
    failed: tuple[object, ...] = (),
    evidence: tuple[object, ...] = (),
    partial: str | None = None,
    error: str | None = None,
) -> ResearchState:
    state = ResearchState(request_id=uuid4(), metadata={"objective": objective})
    state.gathered_evidence = list(evidence)
    state.consulted_sources = [uuid4() for _ in evidence]
    state.last_evaluation_gaps = list(gaps)
    state.completed_task_ids = list(completed)
    state.failed_task_ids = list(failed)
    state.error = error
    for i, batch in enumerate(history):
        state.evaluation_history.append(
            EvaluationRecord(
                iteration_number=i,
                decision="CONTINUE",
                confidence=0.5,
                gaps=list(batch),
            )
        )
    if partial:
        state.metadata["partial_report"] = partial
    return state


def make_plan(state: ResearchState, specs: list[dict[str, object]]) -> ResearchPlan:
    plan = ResearchPlan(
        request_id=state.request_id,
        objective=str(state.metadata["objective"]),
        tasks=[],
    )
    tasks: list[ResearchTask] = []
    for spec in specs:
        objective = str(spec["objective"])
        task = ResearchTask(
            plan_id=plan.id,
            objective=objective,
            description=str(spec.get("description") or objective),
            status=str(spec.get("status") or "pending"),
            evidence_gathered=list(spec.get("evidence") or []),  # type: ignore[arg-type]
            error=spec.get("error") if isinstance(spec.get("error"), str) else None,
        )
        tasks.append(task)
    plan.tasks = tasks
    return plan


REPORT_WITH_SOURCES = "## Findings\n\nRAG can leak private text [1].\n\n## Sources\n\n[1] A source - https://example.test"


def test_all_objectives_answered() -> None:
    evidence_a, evidence_b = uuid4(), uuid4()
    state = make_state(evidence=(evidence_a, evidence_b))
    plan = make_plan(
        state,
        [
            {"objective": "Define retrieval augmented generation", "status": "completed", "evidence": [evidence_a]},
            {"objective": "Identify production risks", "status": "completed", "evidence": [evidence_b]},
        ],
    )
    state.completed_task_ids = [task.id for task in plan.tasks]

    coverage = build_coverage(state, {"gaps": []}, {"content": REPORT_WITH_SOURCES}, plan=plan)

    assert coverage["question_counts"] == {"answered": 2, "partially_answered": 0, "unanswered": 0}
    assert [q["status"] for q in coverage["questions"]] == ["answered", "answered"]
    assert coverage["questions"][0]["evidence_ids"] == [str(evidence_a)]
    assert coverage["gaps"] == []


def test_partially_answered_objectives() -> None:
    state = make_state()
    plan = make_plan(
        state,
        [
            {"objective": "Complete task without linked evidence", "status": "completed", "evidence": []},
            {"objective": "Task currently in progress", "status": "in_progress"},
        ],
    )
    state.completed_task_ids = [plan.tasks[0].id]

    coverage = build_coverage(state, {}, {"content": "## Findings\n\ntext"}, plan=plan)

    assert coverage["question_counts"]["partially_answered"] == 2
    assert all(q["status"] == "partially_answered" for q in coverage["questions"])


def test_unanswered_objectives() -> None:
    state = make_state()
    plan = make_plan(
        state,
        [
            {"objective": "Failed task objective", "status": "failed", "error": "tool timeout"},
            {"objective": "Never started task", "status": "pending"},
        ],
    )
    state.failed_task_ids = [plan.tasks[0].id]

    coverage = build_coverage(state, {}, {"content": "## Findings\n\ntext"}, plan=plan)

    assert coverage["question_counts"]["unanswered"] == 2
    assert coverage["questions"][0]["note"] == "tool timeout"
    assert "unanswered" in coverage_markdown(coverage)


def test_no_gap_run_remains_useful() -> None:
    state = make_state(evidence=(uuid4(),))
    coverage = build_coverage(state, {}, {"content": "## Findings\n\nA claim [1]."}, plan=None)
    markdown = coverage_markdown(coverage)

    assert coverage["questions"][0]["status"] == "answered"
    assert coverage["gaps"] == []
    assert coverage["missing_evidence"] == []
    assert "No missing evidence or evaluation gaps were identified." in markdown
    assert "**Evaluation gaps**" not in markdown
    assert "## Evidence Coverage Report" in markdown


def test_partial_run_limitations_are_honest() -> None:
    state = make_state(partial="BUDGET: reported evidence gathered so far", failed=(uuid4(),))
    report = {"content": "## Findings\n\npartial", "partial": True, "partial_reason": "budget"}
    coverage = build_coverage(state, {}, report, plan=None)
    markdown = coverage_markdown(coverage)

    assert any(item.startswith("Partial report:") for item in coverage["limitations"])
    assert any("1 research task(s) failed" in item for item in coverage["limitations"])
    assert "Limitations and uncertainty" in markdown


def test_gap_deduplication_across_iterations() -> None:
    state = make_state(
        gaps=("More evidence needed", "more evidence needed"),
        history=(("Insufficient evidence gathered",), ("INSUFFICIENT  EVIDENCE GATHERED",)),
    )
    coverage = build_coverage(state, {"gaps": ["More evidence needed"]}, {"content": "text"}, plan=None)

    assert coverage["gaps"] == ["More evidence needed", "Insufficient evidence gathered"]
    assert dedupe_gaps(["A", "a", " A ", "", None, 7]) == ["A"]  # type: ignore[list-item]


def test_unverified_claim_reporting_does_not_rewrite_claims() -> None:
    verification = {
        "claims": [
            {"claim": "Supported statement.", "citations": [1], "verdict": "supported"},
            {"claim": "Unsupported statement.", "citations": [2], "verdict": "unsupported"},
            {"claim": "Contradicted statement.", "citations": [3], "verdict": "contradicted"},
            {"claim": "No evidence statement.", "citations": [], "verdict": "no_evidence"},
        ]
    }
    report = {"content": "text", "verification": verification}
    coverage = build_coverage(make_state(), {}, report, plan=None)

    assert [row["verdict"] for row in coverage["unverified_claims"]] == [
        "unsupported",
        "contradicted",
        "no_evidence",
    ]
    assert coverage["unverified_claims"][0]["text"] == "Unsupported statement."
    assert len(verification["claims"]) == 4  # original data untouched


def test_deterministic_output_across_repeated_runs() -> None:
    state = make_state(gaps=("Gap one",), evidence=(uuid4(),))
    plan = make_plan(state, [{"objective": "Question one", "status": "completed", "evidence": [uuid4()]}])
    report = {"content": REPORT_WITH_SOURCES}
    first = build_coverage(state, {"gaps": ["Gap one"]}, report, plan=plan)
    second = build_coverage(state, {"gaps": ["Gap one"]}, report, plan=plan)

    assert first == second
    assert coverage_markdown(first) == coverage_markdown(second)


def test_sensitive_content_is_redacted() -> None:
    secret = "sk-ant-abc123SECRET0123456789"
    state = make_state(gaps=(f"investigate api_key={secret}",))
    coverage = build_coverage(state, {}, {"content": "text"}, plan=None)
    markdown = coverage_markdown(coverage)

    assert secret not in markdown
    assert secret not in json.dumps(coverage)
    assert "[REDACTED]" in markdown


def test_generate_report_backward_compatibility_and_section_placement() -> None:
    state = make_state()
    report = __import__("asyncio").run(DeterministicReportAgent().generate_report(state, {"summary": "body", "claims": []}))

    for key in (
        "title",
        "content",
        "claims",
        "evidence_gathered",
        "sources_consulted",
        "iteration_count",
        "status",
        "citations",
    ):
        assert key in report
    assert str(report["content"]).startswith("**DEMO – synthetic data, not real research**\n\nbody")
    assert "coverage" in report
    assert "## Evidence Coverage Report" in report["content"]


def test_generate_report_inserts_section_before_sources() -> None:
    state = make_state()
    state.metadata["live_findings"] = [
        {
            "summary": "RAG can leak context [1].",
            "objective": "Identify production risks",
            "sources": [{"url": "https://example.test", "excerpt": "RAG leaks context.", "title": "Source"}],
        }
    ]
    report = __import__("asyncio").run(DeterministicReportAgent().generate_report(state, {"claims": [], "summary": "x"}))
    content = str(report["content"])

    assert "## Evidence Coverage Report" in content
    assert content.index("## Evidence Coverage Report") < content.index("## Sources")
    assert "verification" in report


def test_generate_report_passes_plan_through_optional_argument() -> None:
    state = make_state()
    plan = make_plan(state, [{"objective": "Planned question", "status": "completed", "evidence": [uuid4()]}])
    report = __import__("asyncio").run(
        DeterministicReportAgent().generate_report(state, {"claims": [], "summary": "x"}, plan=plan)
    )

    assert report["coverage"]["questions"][0]["text"] == "Planned question"
    assert report["coverage"]["question_counts"]["not answered (demo)"] == 1
    assert all(q["status"] == "not answered (demo)" and q["confidence"] == 0.0
               for q in report["coverage"]["questions"])


def test_coverage_survives_snapshot_round_trip() -> None:
    state = make_state(evidence=(uuid4(),))
    coverage = build_coverage(state, {}, {"content": "text"}, plan=None)
    request = ResearchRequest(id=state.request_id, objective=str(state.metadata["objective"]))
    snapshot = ResearchSessionSnapshot(request=request, state=state, report_metadata={"coverage": coverage})

    restored = ResearchSessionSnapshot.model_validate_json(snapshot.model_dump_json())

    assert restored.report_metadata["coverage"] == coverage


@pytest.mark.asyncio
async def test_coverage_is_async_safe_for_report_agent() -> None:
    state = make_state()
    report = await DeterministicReportAgent().generate_report(state, {"claims": [], "summary": "async body"})

    assert report["coverage"]["question_counts"]["answered"] in {0, 1}
    assert "## Evidence Coverage Report" in str(report["content"])


# --- F-08 regression tests -------------------------------------------------

def test_coverage_section_inserted_exactly_once_before_sources() -> None:
    state = make_state()
    state.metadata["live_findings"] = [
        {
            "summary": "A finding [1].",
            "sources": [{"url": "https://example.test", "excerpt": "Finding text.", "title": "S"}],
        }
    ]
    report = asyncio.run(DeterministicReportAgent().generate_report(state, {"claims": [], "summary": "x"}))
    content = str(report["content"])

    assert content.count("## Evidence Coverage Report") == 1
    assert content.index("## Evidence Coverage Report") < content.index("## Sources")


def test_advisory_failure_preserves_base_report_and_is_observable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "sk-ant-abc123SECRET0123456789"

    def boom(*args: object, **kwargs: object) -> object:
        raise RuntimeError(f"coverage failed with {secret}")

    monkeypatch.setattr("deep_research.verification.coverage.build_coverage", boom)
    report = asyncio.run(
        DeterministicReportAgent().generate_report(make_state(), {"claims": [], "summary": "original body"})
    )

    assert str(report["content"]).startswith("**DEMO – synthetic data, not real research**\n\noriginal body")
    assert "coverage" not in report
    assert report["coverage_error"] == {"operation": "evidence_coverage", "error_type": "RuntimeError"}
    captured = capsys.readouterr()
    assert "evidence_coverage_failed" in captured.out
    assert "RuntimeError" in captured.out
    assert secret not in captured.out
    assert secret not in json.dumps(report)


def test_advisory_markdown_failure_is_not_misreported(monkeypatch: pytest.MonkeyPatch) -> None:
    def bad_markdown(*args: object, **kwargs: object) -> str:
        raise ValueError("markdown failure")

    monkeypatch.setattr("deep_research.verification.coverage.coverage_markdown", bad_markdown)
    report = asyncio.run(DeterministicReportAgent().generate_report(make_state(), {"claims": [], "summary": "body"}))

    assert report["coverage"]["markdown_inserted"] is False
    assert "## Evidence Coverage Report" not in str(report["content"])
    assert report["coverage_error"]["error_type"] == "ValueError"
    assert str(report["content"]).startswith("**DEMO – synthetic data, not real research**\n\nbody")


def test_multi_plan_objectives_are_preserved_and_deduplicated() -> None:
    state = make_state(objective="Probe multi-plan", evidence=(uuid4(), uuid4(), uuid4()))
    plan_a = make_plan(
        state,
        [
            {"objective": "Original objective one", "status": "completed", "evidence": [state.gathered_evidence[0]]},
            {"objective": "Original objective two", "status": "completed", "evidence": [state.gathered_evidence[1]]},
        ],
    )
    state.completed_task_ids = [task.id for task in plan_a.tasks]
    plan_b = make_plan(
        state,
        [
            {"objective": "Original objective one", "status": "in_progress", "evidence": [state.gathered_evidence[0]]},
            {"objective": "Revised follow-up objective", "status": "pending"},
        ],
    )

    coverage = build_coverage(state, {"gaps": []}, {"content": "## Findings\n\ntext"}, plans=[plan_a, plan_b])

    assert [q["text"] for q in coverage["questions"]] == [
        "Original objective one",
        "Original objective two",
        "Revised follow-up objective",
    ]
    assert coverage["question_counts"] == {"answered": 2, "partially_answered": 0, "unanswered": 1}
    assert sum(coverage["question_counts"].values()) == len(coverage["questions"])


def test_completed_task_id_alone_does_not_prove_answer() -> None:
    state = make_state(evidence=(uuid4(),))
    plan = make_plan(state, [{"objective": "Stale evidence", "status": "completed", "evidence": [uuid4()]}])
    state.completed_task_ids = [task.id for task in plan.tasks]

    coverage = build_coverage(state, {}, {"content": "text"}, plans=[plan])

    assert coverage["questions"][0]["status"] == "partially_answered"


def test_long_distinct_gaps_are_not_lost() -> None:
    first = "A" * 299 + "FIRST"
    second = "A" * 299 + "SECOND"

    result = dedupe_gaps([first, second])

    assert len(result) == 2
    assert result[0].endswith("FIRST")
    assert result[1].endswith("SECOND")


def test_case_and_whitespace_variants_still_merge() -> None:
    assert dedupe_gaps(["More evidence needed", "more  evidence needed", "MORE EVIDENCE NEEDED"]) == [
        "More evidence needed"
    ]


def test_redacted_distinct_gaps_are_preserved_safely() -> None:
    first = "sk-ant-abc123SECRET0123456789"
    second = "sk-ant-xyz789SECRET9876543210"
    state = make_state(gaps=(f"investigate api_key={first}", f"investigate api_key={second}"))

    coverage = build_coverage(state, {}, {"content": "text"}, plan=None)
    markdown = coverage_markdown(coverage)

    assert len(coverage["gaps"]) == 2
    assert first not in json.dumps(coverage) and second not in json.dumps(coverage)
    assert first not in markdown and second not in markdown


def test_duplicate_markdown_sections_are_avoided() -> None:
    state = make_state(gaps=("Gap A", "Gap B"))
    coverage = build_coverage(state, {}, {"content": "text"}, plan=None)
    markdown = coverage_markdown(coverage)

    assert coverage["missing_evidence"] == coverage["gaps"]
    assert markdown.count("**Missing evidence and evaluation gaps**") == 1
    assert "**Evaluation gaps**" not in markdown
    assert markdown.count("- Gap A") == 1


def test_zero_score_limitation_is_explained() -> None:
    state = make_state(evidence=(uuid4(),))
    coverage = build_coverage(state, {}, {"content": "## Findings\n\nNo citations here."}, plan=None)

    assert coverage["evidence_coverage"]["cited_claims"] == 0
    assert "not meaningful" in coverage["evidence_coverage"]["score_note"]
    assert "not meaningful" in coverage_markdown(coverage)
