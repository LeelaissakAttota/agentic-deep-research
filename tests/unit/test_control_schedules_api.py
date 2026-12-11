"""Control API: /control/schedules routes (in-memory store, no database)."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any, cast

import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # starlette httpx deprecation notice
    from fastapi.testclient import TestClient

from deep_research.control import api as control_api
from deep_research.control.api import build_control_app
from deep_research.control.schedules_store import InMemoryScheduleStore
from deep_research.control.secrets_store import SecretStore
from deep_research.tenancy.context import TenantContext

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}", "X-Operator": "tester"}
BODY = {"name": "Gold daily", "query": "gold market news", "frequency": "daily", "minute": 0, "hour": 8}
FIELDS = {
    "id",
    "name",
    "query",
    "frequency",
    "minute",
    "hour",
    "weekday",
    "timezone",
    "enabled",
    "next_run_at",
    "last_run_at",
    "last_run_id",
    "last_status",
    "created_at",
    "updated_at",
}


class FakeAudit:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def record(self, event: dict[str, Any]) -> dict[str, Any]:
        self.events.append(event)
        return event

    def tail(self, limit: int = 200, run_id: str | None = None) -> list[dict[str, Any]]:
        return self.events[-limit:]


class FakeRun:
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id


class FakeManager:
    def __init__(self) -> None:
        self.audit = FakeAudit()
        self.created: list[tuple[dict[str, Any], dict[str, Any]]] = []

    def create(self, params: dict[str, Any], **kwargs: Any) -> FakeRun:
        self.created.append((params, kwargs))
        return FakeRun(f"run{len(self.created)}")


@pytest.fixture()
def api(tmp_path: Path) -> tuple[TestClient, FakeManager, InMemoryScheduleStore]:
    manager = FakeManager()
    store = InMemoryScheduleStore()
    secrets = SecretStore(tmp_path / "secrets.json", ("OPENROUTER_API_KEY",))
    app = build_control_app(cast(Any, manager), secrets, admin_token=TOKEN, title="deep-research", schedules=store)
    return TestClient(app), manager, store


def test_requires_token(api: tuple[TestClient, FakeManager, InMemoryScheduleStore]) -> None:
    client, _m, _s = api
    assert client.get("/control/schedules").status_code == 401
    assert client.post("/control/schedules", json=BODY).status_code == 401


def test_crud_round_trip_and_json_shape(api: tuple[TestClient, FakeManager, InMemoryScheduleStore]) -> None:
    client, manager, store = api
    created = client.post("/control/schedules", json=BODY, headers=H)
    assert created.status_code == 201, created.text
    item = created.json()
    assert set(item) == FIELDS
    assert item["timezone"] == "Asia/Kolkata" and item["enabled"] is True and item["weekday"] is None
    assert item["next_run_at"].endswith("Z") and item["created_at"].endswith("Z")
    sid = item["id"]
    listed = client.get("/control/schedules", headers=H).json()
    assert isinstance(listed, list) and [x["id"] for x in listed] == [sid]
    assert client.get(f"/control/schedules/{sid}", headers=H).json()["name"] == "Gold daily"
    patched = client.patch(f"/control/schedules/{sid}", json={"enabled": False}, headers=H)
    assert patched.status_code == 200 and patched.json()["enabled"] is False and patched.json()["next_run_at"] is None
    weekly = client.patch(f"/control/schedules/{sid}", json={"frequency": "weekly", "weekday": 0, "enabled": True}, headers=H).json()
    assert weekly["frequency"] == "weekly" and weekly["weekday"] == 0 and weekly["next_run_at"]
    deleted = client.delete(f"/control/schedules/{sid}", headers=H)
    assert deleted.status_code == 200 and deleted.json() == {"schedule_id": sid, "deleted": True}
    assert client.get(f"/control/schedules/{sid}", headers=H).status_code == 404
    events = [e["event"] for e in manager.audit.events]
    assert events == ["schedule_created", "schedule_updated", "schedule_updated", "schedule_deleted"]
    assert all(e["by"] == "tester" and e["schedule_id"] == sid for e in manager.audit.events)
    assert "gold market news" not in str(manager.audit.events)  # query text never lands in the audit log
    assert store.list("legacy") == []


@pytest.mark.parametrize(
    "body",
    [
        {**BODY, "frequency": "monthly"},
        {**BODY, "minute": 60},
        {**BODY, "hour": None},
        {**BODY, "frequency": "weekly"},
        {**BODY, "name": " "},
        {**BODY, "timezone": "Nowhere/City"},
        {**BODY, "cron": "* * * * *"},
        {k: v for k, v in BODY.items() if k != "query"},
    ],
)
def test_validation_errors_are_422(api: tuple[TestClient, FakeManager, InMemoryScheduleStore], body: dict[str, Any]) -> None:
    client, manager, _s = api
    assert client.post("/control/schedules", json=body, headers=H).status_code == 422
    assert manager.audit.events == []


def test_patch_validation_and_duplicates(api: tuple[TestClient, FakeManager, InMemoryScheduleStore]) -> None:
    client, _m, _s = api
    sid = client.post("/control/schedules", json=BODY, headers=H).json()["id"]
    client.post("/control/schedules", json={**BODY, "name": "Other"}, headers=H)
    assert client.patch(f"/control/schedules/{sid}", json={"minute": 99}, headers=H).status_code == 422
    assert client.patch(f"/control/schedules/{sid}", json={"name": None}, headers=H).status_code == 422
    assert client.patch(f"/control/schedules/{sid}", json={"bogus": 1}, headers=H).status_code == 422
    assert client.patch(f"/control/schedules/{sid}", json={"name": "Other"}, headers=H).status_code == 409
    assert client.post("/control/schedules", json=BODY, headers=H).status_code == 409


def test_unknown_or_malformed_ids_are_404(api: tuple[TestClient, FakeManager, InMemoryScheduleStore]) -> None:
    client, _m, _s = api
    for sid in ("00000000-0000-0000-0000-000000000000", "not-a-uuid"):
        assert client.get(f"/control/schedules/{sid}", headers=H).status_code == 404
        assert client.patch(f"/control/schedules/{sid}", json={"enabled": False}, headers=H).status_code == 404
        assert client.delete(f"/control/schedules/{sid}", headers=H).status_code == 404
        assert client.post(f"/control/schedules/{sid}/run-now", headers=H).status_code == 404


def test_run_now_uses_the_run_path_and_records_result(api: tuple[TestClient, FakeManager, InMemoryScheduleStore]) -> None:
    client, manager, _s = api
    sid = client.post("/control/schedules", json=BODY, headers=H).json()["id"]
    before = client.get(f"/control/schedules/{sid}", headers=H).json()["next_run_at"]
    resp = client.post(f"/control/schedules/{sid}/run-now", headers=H)
    assert resp.status_code == 201 and resp.json() == {"schedule_id": sid, "run_id": "run1"}
    assert manager.created == [({"objective": "gold market news"}, {})]  # legacy: no tenant kwargs, default mode
    item = client.get(f"/control/schedules/{sid}", headers=H).json()
    assert item["last_run_id"] == "run1" and item["last_status"] == "started" and item["last_run_at"]
    assert item["next_run_at"] == before  # run-now does not shift the regular slot
    assert manager.audit.events[-1] == {"event": "schedule_run_now", "schedule_id": sid, "by": "tester", "run_id": "run1"}


def test_other_tenant_sees_nothing_and_gets_404(
    api: tuple[TestClient, FakeManager, InMemoryScheduleStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, manager, store = api
    sid = client.post("/control/schedules", json=BODY, headers=H).json()["id"]
    monkeypatch.setattr(control_api, "get_tenant_context", lambda: TenantContext("tenant-b", "user-b"))
    assert client.get("/control/schedules", headers=H).json() == []
    assert client.get(f"/control/schedules/{sid}", headers=H).status_code == 404
    assert client.patch(f"/control/schedules/{sid}", json={"enabled": False}, headers=H).status_code == 404
    assert client.delete(f"/control/schedules/{sid}", headers=H).status_code == 404
    assert client.post(f"/control/schedules/{sid}/run-now", headers=H).status_code == 404
    mine = client.post("/control/schedules", json=BODY, headers=H).json()
    assert store.get("tenant-b", mine["id"]) is not None and store.get("legacy", mine["id"]) is None
    assert manager.audit.events[-1]["tenant_id"] == "tenant-b"
    client.post(f"/control/schedules/{mine['id']}/run-now", headers=H)
    assert manager.created[-1][1] == {"tenant_id": "tenant-b", "owner_user_id": "user-b"}


def test_tenant_bound_without_context_fails_closed(
    api: tuple[TestClient, FakeManager, InMemoryScheduleStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _m, _s = api
    monkeypatch.setattr("deep_research.tenancy.context.tenant_binding_required", lambda: True)
    assert client.get("/control/schedules", headers=H).status_code == 403
    assert client.post("/control/schedules", json=BODY, headers=H).status_code == 403


def test_missing_database_is_503_without_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.control import schedules_store

    def unavailable() -> Any:
        raise schedules_store.ScheduleStoreUnavailable("scheduled research requires ADR_DATABASE_URL (PostgreSQL)")

    monkeypatch.setattr(schedules_store.ScheduleStore, "from_env", staticmethod(unavailable))
    secrets = SecretStore(tmp_path / "secrets.json", ("OPENROUTER_API_KEY",))
    app = build_control_app(cast(Any, FakeManager()), secrets, admin_token=TOKEN, title="deep-research")
    resp = TestClient(app).get("/control/schedules", headers=H)
    assert resp.status_code == 503 and "ADR_DATABASE_URL" in resp.json()["detail"] and "postgresql://" not in resp.text
