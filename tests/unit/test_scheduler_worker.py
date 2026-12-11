"""Scheduled research worker: claim, start through the control path, record, no double-run."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from deep_research.control import scheduler
from deep_research.control.schedules_store import InMemoryScheduleStore, Schedule, ScheduleSpec, ScheduleStoreUnavailable

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 12, 11, 7, 0, tzinfo=IST)
DUE = datetime(2026, 12, 11, 8, 0, tzinfo=IST)


def _store(*tenants: str) -> InMemoryScheduleStore:
    store = InMemoryScheduleStore()
    for tenant in tenants:
        store.create(tenant, ScheduleSpec("gold", "gold market news", "daily", 0, 8), now=T0)
    return store


def test_run_due_starts_once_and_records_the_run() -> None:
    store = _store("legacy")
    calls: list[dict[str, Any]] = []

    def start(schedule: Schedule) -> str:
        calls.append(scheduler.run_params(schedule))
        return "run-1"

    result = scheduler.run_due(store, start, now=DUE, tenant_ids=("legacy",))
    assert result.claimed == 1 and result.started[0][1] == "run-1" and not result.failed
    assert calls == [{"objective": "gold market news"}]  # no mode/provider override: defaults stay offline
    row = store.list("legacy")[0]
    assert row.last_run_id == "run-1" and row.last_status == "started" and row.last_run_at == DUE
    # Same instant again: the slot was advanced in the claim, nothing runs twice.
    again = scheduler.run_due(store, start, now=DUE, tenant_ids=("legacy",))
    assert again.claimed == 0 and len(calls) == 1


def test_run_due_records_failures_and_continues() -> None:
    store = _store("legacy")
    store.create("legacy", ScheduleSpec("tea", "tea health", "daily", 0, 8), now=T0)

    def start(schedule: Schedule) -> str:
        if schedule.name == "gold":
            raise ConnectionError("secret-url-never-recorded")
        return "run-tea"

    result = scheduler.run_due(store, start, now=DUE, tenant_ids=("legacy",))
    assert len(result.started) == 1 and len(result.failed) == 1
    gold = next(s for s in store.list("legacy") if s.name == "gold")
    assert gold.last_status == "failed: ConnectionError" and gold.last_run_id is None
    assert "secret" not in (gold.last_status or "")


def test_run_due_only_serves_configured_tenants(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store("tenant-a", "tenant-b")
    monkeypatch.setenv("ADR_SCHEDULER_TENANTS", "tenant-b")
    started: list[str] = []
    scheduler.run_due(store, lambda s: started.append(s.tenant_id) or "r", now=DUE)
    assert started == ["tenant-b"]


def test_disabled_schedules_never_run() -> None:
    store = _store("legacy")
    item = store.list("legacy")[0]
    store.update("legacy", item.id, enabled=False, now=T0)
    assert scheduler.run_due(store, lambda s: "r", now=DUE + timedelta(days=3), tenant_ids=("legacy",)).claimed == 0


def test_control_api_starter_posts_existing_run_path() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"run_id": "abc123"})

    client = httpx.Client(base_url="http://control", transport=httpx.MockTransport(handler))
    starter = scheduler.ControlApiStarter("http://control", "t" * 32, client=client)
    item = _store("tenant-a").list("tenant-a")[0]
    assert starter(item) == "abc123"
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/control/runs"
    assert req.headers["X-Tenant-Id"] == "tenant-a" and req.headers["X-Operator"] == "scheduler"
    assert req.read() == b'{"params":{"objective":"gold market news"}}'


def test_control_api_starter_raises_on_http_error_without_body() -> None:
    client = httpx.Client(base_url="http://control", transport=httpx.MockTransport(lambda r: httpx.Response(403, json={"detail": "x"})))
    starter = scheduler.ControlApiStarter("http://control", "t" * 32, client=client)
    with pytest.raises(RuntimeError, match="answered 403"):
        starter(_store("legacy").list("legacy")[0])


def test_control_api_starter_needs_a_token() -> None:
    with pytest.raises(SystemExit):
        scheduler.ControlApiStarter("http://control", "short")


def test_manager_starter_maps_legacy_to_unbound() -> None:
    created: list[tuple[dict[str, Any], Any]] = []

    class Run:
        run_id = "r1"

    class Manager:
        def create(self, params: dict[str, Any], *, tenant_id: str | None = None) -> Run:
            created.append((params, tenant_id))
            return Run()

    start = scheduler.manager_starter(Manager())
    assert start(_store("legacy").list("legacy")[0]) == "r1"
    assert start(_store("tenant-a").list("tenant-a")[0]) == "r1"
    assert [t for _p, t in created] == [None, "tenant-a"]


def test_main_without_database_exits_2(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from deep_research.control import schedules_store

    def unavailable() -> Any:
        raise ScheduleStoreUnavailable("scheduled research requires ADR_DATABASE_URL (PostgreSQL)")

    monkeypatch.setattr(schedules_store.ScheduleStore, "from_env", staticmethod(unavailable))
    assert scheduler.main(["--once"]) == 2
    assert "requires ADR_DATABASE_URL" in capsys.readouterr().err


def test_main_requires_a_mode() -> None:
    with pytest.raises(SystemExit):
        scheduler.main([])
