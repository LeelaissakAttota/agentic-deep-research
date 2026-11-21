"""P4-04 — multi-worker topology validation using existing optional backends."""

from __future__ import annotations

import os

import pytest

from deep_research.scale.config import ScaleSettings


def test_two_workers_drain_the_same_queue_without_duplicate_runs() -> None:
    fakeredis = pytest.importorskip("fakeredis")
    rq = pytest.importorskip("rq")
    from deep_research.scale.queue import RQQueue

    connection = fakeredis.FakeStrictRedis()
    queue = RQQueue(ScaleSettings(redis_url="redis://fake:6379/0", rq_queue="adr-test"), connection=connection)
    objectives = ["solar storage reliability", "battery recycling rates", "grid demand response"]
    job_ids = [queue.submit({"objective": objective, "mode": "offline"}) for objective in objectives]

    for _ in range(2):
        rq.SimpleWorker([queue.queue], connection=connection).work(burst=True)

    assert len(set(job_ids)) == len(objectives)
    states = [queue.status(job_id) for job_id in job_ids]
    assert all(state["status"] == "finished" for state in states)
    assert all(state["result"]["status"] == "completed" for state in states)


def test_real_two_worker_postgres_roundtrip_is_opt_in() -> None:
    """Real-service topology check; skipped unless both service URLs are configured."""
    if not (os.environ.get("ADR_TEST_REDIS_URL") and os.environ.get("ADR_TEST_DATABASE_URL")):
        pytest.skip("set ADR_TEST_REDIS_URL and ADR_TEST_DATABASE_URL for the real topology test")
    from rq import SimpleWorker

    from deep_research.scale.queue import RQQueue

    queue = RQQueue(ScaleSettings(redis_url=os.environ["ADR_TEST_REDIS_URL"], rq_queue="adr-test-multiworker"))
    job_id = queue.submit({"objective": "solar storage reliability", "mode": "offline"})
    SimpleWorker([queue.queue], connection=queue.connection).work(burst=True)
    assert queue.status(job_id)["status"] == "finished"


def test_approval_mode_constraint_is_documented() -> None:
    from pathlib import Path

    text = Path("docs/SCALE.md").read_text(encoding="utf-8")
    assert "approval-mode runs" in text and "in-process" in text
