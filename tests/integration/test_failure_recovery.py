"""Failure-recovery regression tests (P4/P5).

Offline by default: fakes/stubs only, no paid or live calls. The PostgreSQL
test skips itself unless ``ADR_TEST_DATABASE_URL`` points at a disposable
database; the gate runs the suite with ``adr_test_v2``.

The orchestrator's run loop converts every ordinary exception into a terminal
RuntimeControlError, so a *hard* crash (BaseException, as with a process kill)
is the case that leaves the last consistent checkpoint. The test raises a
private BaseException from the analysis stage for exactly that reason.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
import sqlalchemy as sa

from deep_research.core.agents.analysis_agent import AnalysisAgent
from deep_research.core.agents.evaluation_agent import EvaluationAgent, EvaluationResult
from deep_research.core.orchestration.master_research_orchestrator import (
    MasterResearchOrchestrator,
)
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research_request import ResearchRequest
from deep_research.domain.research.research_task import ResearchTask
from deep_research.models.model_gateway import ModelRequest
from deep_research.models.provider_recovery import FallbackPolicy
from deep_research.models.routed_gateway import ModelRoute, RoutedModelGateway
from deep_research.persistence.contracts import (
    PersistenceNotFoundError,
    ResearchSessionSnapshot,
)
from deep_research.runtime import ExecutionHarness, RuntimeLimits
from tests.conftest import _alembic_upgrade_head
from tests.unit.test_memory_long_term import _Repo
from tests.unit.test_provider_fallback import FakeGateway
from tests.unit.test_research_intelligence import make_orchestrator


class _RepoWithMissingLookup(_Repo):
    """In-memory repo that raises the adapter's not-found error for new sessions."""

    def load_session(self, session_id: uuid.UUID) -> ResearchSessionSnapshot:
        try:
            return super().load_session(session_id)
        except KeyError as exc:
            raise PersistenceNotFoundError("session not found") from exc


class _SimulatedProcessDeath(BaseException):
    """Stand-in for a hard crash: not caught by the run's Exception handling."""


async def _no_sleep(_delay: float) -> None:
    return None


def _harness() -> ExecutionHarness:
    limits = RuntimeLimits(
        max_research_time_seconds=300.0,
        max_model_calls_per_iteration=10,
        max_model_calls_total=200,
        max_tokens_per_call=1000,
        max_tokens_total=10_000,
        max_model_retry_attempts=0,
    )
    return ExecutionHarness(limits, sleeper=_no_sleep)


def _make(
    repo: _Repo,
    *,
    analysis: AsyncMock,
    evaluation: AsyncMock,
) -> tuple[MasterResearchOrchestrator, ResearchRequest]:
    orchestrator, request = make_orchestrator(repo)
    orchestrator.execution_harness = _harness()
    orchestrator.analysis_agent = MagicMock(spec=AnalysisAgent)
    orchestrator.analysis_agent.analyze = analysis
    orchestrator.evaluation_agent = MagicMock(spec=EvaluationAgent)
    orchestrator.evaluation_agent.evaluate = evaluation
    return orchestrator, request


@pytest.mark.asyncio
async def test_resume_after_mid_run_analysis_crash_completes_from_last_checkpoint() -> None:
    repo = _RepoWithMissingLookup()

    crashed_analysis = AsyncMock(side_effect=[{"summary": "first iteration"}, _SimulatedProcessDeath("process killed")])
    crashed_evaluation = AsyncMock(return_value=EvaluationResult("CONTINUE", confidence=0.4, gaps=["need more sources"]))
    crashed, request = _make(
        repo,
        analysis=crashed_analysis,
        evaluation=crashed_evaluation,
    )

    with pytest.raises(_SimulatedProcessDeath):
        await crashed.start_research(request)

    sessions = repo.list_sessions()
    assert len(sessions) == 1
    checkpoint = sessions[0]
    # The run died between iterations, so the persisted checkpoint is the
    # completed iteration: consistent, non-terminal, with runtime usage.
    assert checkpoint.state.status == "evaluating"
    assert len(checkpoint.plans) == 1
    finished_task = checkpoint.plans[0].tasks[0]
    assert finished_task.status == "completed"
    assert finished_task.id in checkpoint.state.completed_task_ids
    assert checkpoint.state.metadata["runtime"]["usage"]["tool_calls"] >= 1

    resumed, _resumed_request = _make(
        repo,
        analysis=AsyncMock(return_value={"summary": "recovered"}),
        evaluation=AsyncMock(return_value=EvaluationResult("COMPLETE", confidence=0.9)),
    )
    # A fresh iteration plan: proves resume continues instead of replaying
    # the finished plan (and the finished task) unchanged.
    plan_id = uuid.uuid4()
    new_task_id = uuid.uuid4()
    new_plan = ResearchPlan(
        id=plan_id,
        request_id=checkpoint.request.id,
        objective=checkpoint.request.objective,
        tasks=[
            ResearchTask(
                id=new_task_id,
                plan_id=plan_id,
                description="Second iteration task",
                objective="more evidence",
            )
        ],
    )
    resumed.planning_agent.create_plan = AsyncMock(return_value=new_plan)

    result = await resumed.resume_research(checkpoint.state.id)

    assert result.status == "completed"
    assert result.iteration_number == 1
    # Finished iteration is preserved exactly once: no replay, no duplicates.
    assert list(result.completed_task_ids) == [finished_task.id, new_task_id]
    assert len(result.evaluation_history) == 2
    assert [record.iteration_number for record in result.evaluation_history] == [0, 1]
    executed = [call.args[0].id for call in resumed.research_agent.execute_task.await_args_list]
    assert executed == [new_task_id]
    assert finished_task.id not in executed
    # Budget is restored from the checkpoint and then advanced, never reset.
    usage_before = checkpoint.state.metadata["runtime"]["usage"]
    usage_after = result.metadata["runtime"]["usage"]
    assert usage_after["tool_calls"] >= usage_before["tool_calls"]
    assert usage_after["elapsed_seconds"] >= usage_before["elapsed_seconds"]


@pytest.mark.asyncio
async def test_primary_model_timeout_falls_back_and_does_not_double_count_tokens() -> None:
    limits = RuntimeLimits(
        max_research_time_seconds=10.0,
        max_model_calls_per_iteration=10,
        max_model_calls_total=10,
        max_tokens_per_call=100,
        # Only the successful attempt's single token may be recorded: a
        # second charge would exceed this cap and fail the run.
        max_tokens_total=1,
        max_model_retry_attempts=0,
    )
    harness = ExecutionHarness(limits, sleeper=_no_sleep)
    harness.start_session()
    harness.begin_iteration()

    primary = FakeGateway("primary", TimeoutError("primary timed out"))
    secondary = FakeGateway("secondary")
    router = RoutedModelGateway(
        [ModelRoute("primary", primary), ModelRoute("secondary", secondary)],
        harness,
        fallback_policy=FallbackPolicy(chain=("primary", "secondary")),
    )

    response = await router.generate(ModelRequest(prompt="research", parameters={"max_tokens": 1}))

    assert response.model_id == "secondary"
    assert (primary.calls, secondary.calls) == (1, 1)
    assert router.last_outcome.successful_provider == "secondary"
    assert [record.failure_kind for record in router.last_outcome.fallbacks] == ["timeout"]

    usage = harness.budget.snapshot()
    # Two model calls were attempted (one per provider), but only the
    # successful response's tokens are recorded: no double count, no phantom
    # charge for the timed-out attempt.
    assert usage.model_calls == 2
    assert usage.tokens == 1


def test_transient_audit_write_failure_leaves_no_orphan_row(pg_schema: tuple[sa.Engine, str], pg_test_url: str) -> None:
    engine, schema = pg_schema
    schema_url = pg_test_url + ("&" if "?" in pg_test_url else "?") + f"options=-csearch_path%3D{schema}"
    _alembic_upgrade_head(schema_url)

    tenant = f"t-wpi-{uuid.uuid4().hex[:8]}"
    user = f"u-wpi-{uuid.uuid4().hex[:8]}"

    def count() -> int:
        with engine.connect() as conn:
            return int(
                conn.execute(
                    sa.text("SELECT count(*) FROM adr_audit_logs WHERE tenant_id = :t"),
                    {"t": tenant},
                ).scalar_one()
            )

    # A trigger turns the next INSERT into a transient (SQLSTATE 08006) failure.
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                """
                CREATE FUNCTION adr_wpi_fail_insert() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'simulated transient failure'
                        USING ERRCODE = '08006';
                END;
                $$;
                """
            )
        )
        conn.execute(
            sa.text(
                """
                CREATE TRIGGER adr_wpi_fail_insert_trg
                BEFORE INSERT ON adr_audit_logs
                FOR EACH ROW EXECUTE FUNCTION adr_wpi_fail_insert();
                """
            )
        )

    before = count()
    with pytest.raises(sa.exc.OperationalError):
        from deep_research.tenancy.audit import record_audit

        record_audit(
            engine,
            tenant_id=tenant,
            actor_user_id=user,
            action="permission_denied",
            outcome="denied",
        )

    # The failed write rolled back: no partial or orphan row.
    assert count() == before

    with engine.begin() as conn:
        conn.execute(sa.text("DROP TRIGGER adr_wpi_fail_insert_trg ON adr_audit_logs"))
        conn.execute(sa.text("DROP FUNCTION adr_wpi_fail_insert()"))

    audit_id = record_audit(
        engine,
        tenant_id=tenant,
        actor_user_id=user,
        action="permission_denied",
        outcome="denied",
    )
    assert count() == before + 1
    with engine.connect() as conn:
        row = conn.execute(
            sa.text("SELECT audit_id, tenant_id, action, outcome FROM adr_audit_logs WHERE audit_id = :a"),
            {"a": audit_id},
        ).one()
    assert row.tenant_id == tenant
    assert row.action == "permission_denied"
    assert row.outcome == "denied"
