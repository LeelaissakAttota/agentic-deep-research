"""Scheduled research worker: start a research run for every due schedule.

Run it next to the control API (``python -m deep_research.control.server``)::

    python -m deep_research.control.scheduler --once
    python -m deep_research.control.scheduler --loop --interval 60

Each pass claims due rows from ``research_schedules`` (tenant by tenant, under
RLS, ``FOR UPDATE SKIP LOCKED``; the claim advances ``next_run_at`` in the same
transaction so a slot is never started twice, even with two workers) and starts
one run per claim through the existing ``POST /control/runs`` path. The run's
parameters are only ``{"objective": <query>}``: the research mode and every
provider setting stay at the control API's defaults (offline unless the
operator configured otherwise). The result (run id or a short error type) is
recorded on the schedule.

Environment: ``ADR_DATABASE_URL`` (PostgreSQL, migrated to 0009),
``DEEP_RESEARCH_CONTROL_URL`` (default ``http://127.0.0.1:8711``),
``DEEP_RESEARCH_CONTROL_TOKEN`` and ``ADR_SCHEDULER_TENANTS`` (comma separated,
default ``legacy``). No value of these is ever printed.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from deep_research.control.schedules_store import Schedule, ScheduleStoreProtocol, scheduler_tenants

logger = logging.getLogger(__name__)

DEFAULT_CONTROL_URL = "http://127.0.0.1:8711"
STATUS_STARTED = "started"

#: ``start_run(schedule) -> run_id``. Raises on failure.
RunStarter = Callable[[Schedule], str]


@dataclass(frozen=True)
class PassResult:
    """Outcome of one scheduler pass (ids only, never query text)."""

    started: tuple[tuple[str, str], ...] = ()
    failed: tuple[tuple[str, str], ...] = ()

    @property
    def claimed(self) -> int:
        return len(self.started) + len(self.failed)


def run_params(schedule: Schedule) -> dict[str, Any]:
    """Run parameters for a scheduled run: the query only; mode and providers stay at the defaults."""
    return {"objective": schedule.query}


def run_due(
    store: ScheduleStoreProtocol,
    start_run: RunStarter,
    *,
    now: datetime | None = None,
    limit: int = 10,
    tenant_ids: tuple[str, ...] | None = None,
) -> PassResult:
    """Claim due schedules once and start one run per claim; record each result."""
    at = now or datetime.now(timezone.utc)
    started: list[tuple[str, str]] = []
    failed: list[tuple[str, str]] = []
    for schedule in store.claim_due(at, limit, tenant_ids or scheduler_tenants()):
        try:
            run_id = str(start_run(schedule))
        except Exception as exc:  # one bad schedule must not stop the pass; record the type only
            status = f"failed: {type(exc).__name__}"
            store.record_result(schedule.tenant_id, schedule.id, None, status, at)
            failed.append((schedule.id, status))
            logger.warning("schedule_run_failed id=%s error=%s", schedule.id, type(exc).__name__)
            continue
        store.record_result(schedule.tenant_id, schedule.id, run_id, STATUS_STARTED, at)
        started.append((schedule.id, run_id))
    return PassResult(tuple(started), tuple(failed))


class ControlApiStarter:
    """Start runs through the control API (``POST /control/runs``), so they show in the dashboard."""

    def __init__(self, base_url: str | None = None, token: str | None = None, *, client: Any | None = None) -> None:
        import httpx

        self.base_url = (base_url or os.environ.get("DEEP_RESEARCH_CONTROL_URL") or DEFAULT_CONTROL_URL).rstrip("/")
        self._token = token if token is not None else os.environ.get("DEEP_RESEARCH_CONTROL_TOKEN", "")
        if len(self._token) < 16:
            raise SystemExit("DEEP_RESEARCH_CONTROL_TOKEN must be set (>=16 chars)")
        self._client = client or httpx.Client(base_url=self.base_url, timeout=30.0)

    def __call__(self, schedule: Schedule) -> str:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "X-Operator": "scheduler",
            # Only honoured for tenant-bound tokens (verified membership); ignored for the operator token.
            "X-Tenant-Id": schedule.tenant_id,
        }
        resp = self._client.post("/control/runs", json={"params": run_params(schedule)}, headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError(f"control API answered {resp.status_code}")
        run_id = resp.json().get("run_id")
        if not run_id:
            raise RuntimeError("control API returned no run id")
        return str(run_id)


def manager_starter(manager: Any) -> RunStarter:
    """In-process starter (same path as ``POST /control/runs``): tenant stamped from the schedule row."""
    from deep_research.persistence.pg_store import LEGACY_TENANT_ID

    def start(schedule: Schedule) -> str:
        tenant = None if schedule.tenant_id == LEGACY_TENANT_ID else schedule.tenant_id
        run = manager.create(run_params(schedule), tenant_id=tenant)
        return str(run.run_id)

    return start


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start research runs for due schedules (research_schedules).")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="run one pass and exit")
    mode.add_argument("--loop", action="store_true", help="run a pass every --interval seconds")
    parser.add_argument("--interval", type=float, default=60.0, help="seconds between passes (min 10)")
    parser.add_argument("--limit", type=int, default=10, help="max schedules started per pass")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    from deep_research.control.schedules_store import ScheduleStore, ScheduleStoreUnavailable

    try:
        store = ScheduleStore.from_env()
    except ScheduleStoreUnavailable as exc:
        print(f"scheduler: {exc}", file=sys.stderr)
        return 2
    starter = ControlApiStarter()
    interval = max(10.0, float(args.interval))
    while True:
        result = run_due(store, starter, limit=max(1, args.limit))
        logger.info("scheduler_pass claimed=%d started=%d failed=%d", result.claimed, len(result.started), len(result.failed))
        if args.once:
            return 1 if result.failed else 0
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
