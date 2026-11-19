"""Shared research-session snapshots for tests. No database."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import EvaluationRecord, ResearchState
from deep_research.domain.research.research_task import ResearchTask
from deep_research.domain.research_request import ResearchRequest
from deep_research.evidence.claim import Claim
from deep_research.evidence.evidence import Evidence
from deep_research.evidence.source import Source
from deep_research.persistence.contracts import ResearchSessionSnapshot

NOW = datetime(2026, 8, 13, 12, 0, tzinfo=UTC)


def make_snapshot(
    *,
    session_id: UUID = UUID(int=1000),
    request_id: UUID = UUID(int=1001),
) -> ResearchSessionSnapshot:
    request = ResearchRequest(
        id=request_id,
        objective="Evaluate solar battery storage reliability",
        created_at=NOW,
    )
    task = ResearchTask(
        id=UUID(int=1003),
        plan_id=UUID(int=1002),
        description="Find storage reliability evidence",
        objective="solar battery storage reliability",
        status="completed",
        created_at=NOW,
        completed_at=NOW,
    )
    plan = ResearchPlan(
        id=task.plan_id,
        request_id=request.id,
        objective=request.objective,
        tasks=[task],
        created_at=NOW,
        updated_at=NOW,
        status="completed",
        progress=1.0,
    )
    solar_source = Source(
        id=UUID(int=1004),
        url="https://example.com/solar-storage",
        title="Solar storage field study",
        retrieved_at=NOW,
    )
    unrelated_source = Source(
        id=UUID(int=1005),
        url="https://example.com/quantum",
        title="Quantum networking overview",
        retrieved_at=NOW,
    )
    solar_evidence = Evidence(
        id=UUID(int=1006),
        source_id=solar_source.id,
        content="Solar battery storage reliability improved in the field study.",
        extracted_at=NOW,
    )
    unrelated_evidence = Evidence(
        id=UUID(int=1007),
        source_id=unrelated_source.id,
        content="Quantum networking uses entangled photons.",
        extracted_at=NOW,
    )
    claim = Claim(
        id=UUID(int=1008),
        text="Field evidence supports improved solar storage reliability.",
        supported_by=[solar_evidence.id],
        confidence=0.9,
        created_at=NOW,
    )
    state = ResearchState(
        id=session_id,
        request_id=request.id,
        current_plan_id=plan.id,
        plan_history=[plan.id],
        completed_task_ids=[task.id],
        consulted_sources=[solar_source.id, unrelated_source.id],
        gathered_evidence=[solar_evidence.id, unrelated_evidence.id],
        generated_claims=[claim.id],
        created_at=NOW,
        updated_at=NOW,
        status="completed",
        iteration_number=1,
        evaluation_result="COMPLETE",
        last_evaluation_reasoning="Evidence threshold met",
        last_evaluation_confidence=0.9,
        evaluation_history=[
            EvaluationRecord(
                iteration_number=0,
                decision="CONTINUE",
                confidence=0.6,
                reasoning="Need reliability evidence",
                gaps=["Long-term storage reliability"],
            ),
            EvaluationRecord(
                iteration_number=1,
                decision="COMPLETE",
                confidence=0.9,
                reasoning="Evidence threshold met",
                gaps=[],
            ),
        ],
        status_history=[
            "initialized",
            "planning",
            "researching",
            "analyzing",
            "evaluating",
            "reporting",
            "completed",
        ],
    )
    return ResearchSessionSnapshot(
        request=request,
        state=state,
        plans=[plan],
        sources=[solar_source, unrelated_source],
        evidence=[solar_evidence, unrelated_evidence],
        claims=[claim],
        evidence_task_links={solar_evidence.id: [task.id]},
        report_metadata={"title": "Storage reliability report"},
        saved_at=NOW,
    )
