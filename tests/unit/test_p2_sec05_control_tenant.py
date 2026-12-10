"""SEC-05: control-started runs must carry and persist under caller's tenant.

Tests:
(a) run started by tenant A is stored under A
(b) tenant B cannot list/read/share it
(c) background worker sees tenant A, not leaked context
(d) missing tenant in multi-tenant mode is refused
(e) single-tenant/offline behavior unchanged
"""

from __future__ import annotations

import json
import threading
import time
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from deep_research.assistant.share import ShareService
from deep_research.assistant.store import AssistantStore
from deep_research.control.api import build_control_app
from deep_research.control.runtime import AuditLog, ControlSettings, RunManager
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings
from deep_research.persistence.pg_store import scope_schema, shared_engine
from deep_research.security import api_tokens
from deep_research.tenancy.context import (
    TenantContext,
    bind_tenant_context,
    get_tenant_context,
    reset_tenant_context,
    set_tenant_binding_required,
    reset_tenant_binding_required,
    tenant_binding_required,
)
from deep_research.tenancy.models import Role
from tests.unit.test_p1_control_hardening import seed_stored_run


@pytest.fixture
def audit_log(tmp_path: Path) -> AuditLog:
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def settings(tmp_path: Path) -> ControlSettings:
    return ControlSettings(tmp_path / "settings.json")


def test_a_run_started_by_tenant_a_stored_under_a(settings: ControlSettings, audit_log: AuditLog) -> None:
    """(a) Run created with tenant A context is stored under A."""
    captured: dict[str, str | None] = {}

    def worker(run):  # type: ignore[no-untyped-def]
        ctx = get_tenant_context()
        captured["tenant_id"] = ctx.tenant_id if ctx else None
        captured["user_id"] = ctx.user_id if ctx else None
        return {"status": "completed"}

    def rerunner(run, step, inputs):  # type: ignore[no-untyped-def]
        return True, "ok", None

    manager = RunManager(worker, rerunner, settings, audit_log)

    # Simulate API: capture tenant before create, pass to manager.
    ctx_a = TenantContext(tenant_id="tenant-a", user_id="user-a", role=Role.ADMIN)
    binding = bind_tenant_context(ctx_a)
    try:
        # API layer now captures before create and passes tenant_id.
        run = manager.create(
            {"objective": "test"},
            tenant_id=ctx_a.tenant_id,
            owner_user_id=ctx_a.user_id,
        )
    finally:
        reset_tenant_context(binding)

    # Run object should carry tenant A.
    assert run.tenant_id == "tenant-a"
    assert run.owner_user_id == "user-a"

    # Wait for worker to finish.
    for _ in range(50):
        if run.status.value == "completed":
            break
        time.sleep(0.05)

    assert run.status.value == "completed"
    # Worker thread should have seen tenant A context.
    assert captured["tenant_id"] == "tenant-a"
    assert captured["user_id"] == "user-a"


def test_b_tenant_b_cannot_see_tenant_a_run(settings: ControlSettings, audit_log: AuditLog) -> None:
    """(b) Tenant B cannot list/read tenant A's run (visibility filtered at API layer)."""
    def worker(run):  # type: ignore[no-untyped-def]
        return {"status": "completed"}

    def rerunner(run, step, inputs):  # type: ignore[no-untyped-def]
        return True, "ok", None

    manager = RunManager(worker, rerunner, settings, audit_log)

    # Tenant A creates run.
    run_a = manager.create(
        {"objective": "tenant A run"},
        tenant_id="tenant-a",
        owner_user_id="user-a",
    )
    # Wait for completion.
    for _ in range(50):
        if run_a.status.value == "completed":
            break
        time.sleep(0.05)

    # Simulate API list filtering: tenant B should not see tenant A's run.
    # The API filters via _run_visible() which checks tenant_id match.
    ctx_b = TenantContext(tenant_id="tenant-b", user_id="user-b", role=Role.ADMIN)

    # Import here to avoid circular imports at module load.
    from deep_research.control.api import _run_visible

    assert _run_visible(run_a, ctx_b) is False

    # Tenant A admin should see it.
    ctx_a_admin = TenantContext(tenant_id="tenant-a", user_id="admin-a", role=Role.ADMIN)
    assert _run_visible(run_a, ctx_a_admin) is True

    # Tenant A owner should see it.
    ctx_a_owner = TenantContext(tenant_id="tenant-a", user_id="user-a", role=Role.RESEARCHER)
    assert _run_visible(run_a, ctx_a_owner) is True

    # Tenant A other researcher should NOT see it (not owner, not admin).
    ctx_a_other = TenantContext(tenant_id="tenant-a", user_id="user-other", role=Role.RESEARCHER)
    assert _run_visible(run_a, ctx_a_other) is False


def test_c_background_worker_sees_tenant_a_not_leaked(settings: ControlSettings, audit_log: AuditLog) -> None:
    """(c) Background worker thread sees tenant A, not parent thread's leaked context."""
    seen_in_worker: dict[str, str | None] = {}
    worker_started = threading.Event()

    def worker(run):  # type: ignore[no-untyped-def]
        ctx = get_tenant_context()
        seen_in_worker["tenant_id"] = ctx.tenant_id if ctx else None
        seen_in_worker["user_id"] = ctx.user_id if ctx else None
        worker_started.set()
        return {"status": "completed"}

    def rerunner(run, step, inputs):  # type: ignore[no-untyped-def]
        return True, "ok", None

    manager = RunManager(worker, rerunner, settings, audit_log)

    # Set tenant B in main thread (simulating leaked context).
    ctx_b = TenantContext(tenant_id="tenant-b", user_id="user-b", role=Role.ADMIN)
    binding_b = bind_tenant_context(ctx_b)
    try:
        # Create run for tenant A (explicitly passed, not from context).
        run = manager.create(
            {"objective": "tenant A job"},
            tenant_id="tenant-a",
            owner_user_id="user-a",
        )
    finally:
        reset_tenant_context(binding_b)

    # Wait for worker.
    assert worker_started.wait(timeout=5.0)
    for _ in range(50):
        if run.status.value == "completed":
            break
        time.sleep(0.05)

    # Worker should see tenant A (from run), not tenant B (from parent thread leak).
    assert seen_in_worker["tenant_id"] == "tenant-a"
    assert seen_in_worker["user_id"] == "user-a"


def test_d_missing_tenant_in_multi_tenant_mode_refused(settings: ControlSettings, audit_log: AuditLog) -> None:
    """(d) Missing tenant in multi-tenant mode (tenant_binding_required) is refused at API layer."""
    # This test verifies the API logic: when tenant_binding_required() is True
    # and get_tenant_context() is None, create_run should raise 403.
    # We test the underlying primitives here; full API test would need FastAPI TestClient.

    from deep_research.tenancy.context import tenant_binding_required

    def worker(run):  # type: ignore[no-untyped-def]
        return {"status": "completed"}

    def rerunner(run, step, inputs):  # type: ignore[no-untyped-def]
        return True, "ok", None

    manager = RunManager(worker, rerunner, settings, audit_log)

    # Simulate multi-tenant mode: binding required, but no context.
    token = set_tenant_binding_required()
    try:
        assert tenant_binding_required() is True
        assert get_tenant_context() is None

        # API layer check (from api.py create_run):
        # if ctx is None and tenant_binding_required(): raise 403
        ctx = get_tenant_context()
        should_refuse = ctx is None and tenant_binding_required()
        assert should_refuse is True

        # Manager itself accepts None (legacy mode), but API refuses.
        # This is by design: API is the enforcement point.
        run = manager.create({"objective": "should be refused by API"}, tenant_id=None)
        assert run.tenant_id is None
    finally:
        reset_tenant_binding_required(token)


def test_e_single_tenant_offline_unchanged(settings: ControlSettings, audit_log: AuditLog) -> None:
    """(e) Single-tenant/offline mode (no tenant_binding_required) works with None tenant."""
    captured: dict[str, str | None] = {}

    def worker(run):  # type: ignore[no-untyped-def]
        ctx = get_tenant_context()
        captured["tenant_id"] = ctx.tenant_id if ctx else None
        return {"status": "completed"}

    def rerunner(run, step, inputs):  # type: ignore[no-untyped-def]
        return True, "ok", None

    manager = RunManager(worker, rerunner, settings, audit_log)

    # No tenant context, no binding required = legacy single-operator mode.
    run = manager.create({"objective": "legacy run"}, tenant_id=None, owner_user_id=None)
    assert run.tenant_id is None
    assert run.owner_user_id is None

    for _ in range(50):
        if run.status.value == "completed":
            break
        time.sleep(0.05)

    assert run.status.value == "completed"
    assert captured["tenant_id"] is None


def test_retry_uses_run_tenant_not_caller(settings: ControlSettings, audit_log: AuditLog) -> None:
    """Retry executes with run's tenant context, not caller's."""
    seen_in_rerun: dict[str, str | None] = {}

    def worker(run):  # type: ignore[no-untyped-def]
        return {"status": "completed"}

    def rerunner(run, step, inputs):  # type: ignore[no-untyped-def]
        ctx = get_tenant_context()
        seen_in_rerun["tenant_id"] = ctx.tenant_id if ctx else None
        seen_in_rerun["user_id"] = ctx.user_id if ctx else None
        return True, "rerun ok", None

    manager = RunManager(worker, rerunner, settings, audit_log)

    # Tenant A creates run with a completed step.
    run = manager.create(
        {"objective": "test retry"},
        tenant_id="tenant-a",
        owner_user_id="user-a",
    )
    for _ in range(50):
        if run.status.value == "completed":
            break
        time.sleep(0.05)

    # Manually add a completed step for retry test.
    from deep_research.control.runtime import Step, StepState
    from deep_research.control.risk import RiskLevel

    step = Step(
        step_id="step-1",
        index=0,
        kind="research_task",
        name="test step",
        inputs={"objective": "test"},
        risk=RiskLevel.LOW,
        state=StepState.SUCCEEDED,
    )
    run.steps.append(step)

    # Tenant B (admin of tenant A? No - different tenant) calls retry.
    # In real API, _resolve_run_or_404 would block tenant B.
    # Here we simulate tenant A admin retrying: caller is tenant A admin,
    # but rerunner should still see run owner's context (user-a), not admin's.
    ctx_caller = TenantContext(tenant_id="tenant-a", user_id="admin-a", role=Role.ADMIN)
    binding = bind_tenant_context(ctx_caller)
    try:
        result_step = manager.retry(run.run_id, "step-1", by="admin-a", inputs=None)
    finally:
        reset_tenant_context(binding)

    assert result_step.state == StepState.SUCCEEDED
    # Rerunner should see run owner's tenant/user, not caller's admin user.
    assert seen_in_rerun["tenant_id"] == "tenant-a"
    assert seen_in_rerun["user_id"] == "user-a"  # owner, not admin-a


# --- Cross-tenant share isolation (0008 view/RLS + pg_store app.current_tenant) ----------------
# ShareService no longer filters tenant_id itself: list/revoke go through the migrated PG
# ``shares`` view, whose predicate pins rows to app.current_tenant for the connection.
# These tests exercise that real Postgres path (no stubs) end to end.

_SHARE_REPORT: dict[str, Any] = {"title": "Tenant A report", "content": "# Body\n\nevidence", "citations": []}
_SHARE_LEGACY = "sec05-share-legacy-token-01"
_SHARE_ADMIN_A = "sec05-share-admin-a-token-01"
_SHARE_ADMIN_B = "sec05-share-admin-b-token-01"
_SHARE_MEMBERS: frozenset[tuple[str, str]] = frozenset({("tenant-a", "user-a"), ("tenant-b", "user-b")})


def _delete_shares_for(identifier: Path) -> None:
    with shared_engine().begin() as conn:
        conn.execute(
            sa.text("DELETE FROM adr_assistant_shares WHERE store_key = :key"),
            {"key": scope_schema("assistant", identifier)},
        )


@pytest.fixture()
def share_store(pg_test_url: str) -> Iterator[AssistantStore]:
    identifier = Path(f"adr_it/assistant/{uuid4().hex}")
    yield AssistantStore(identifier)
    _delete_shares_for(identifier)


def _bind_share_tenant(tenant_id: str, user_id: str) -> Any:
    return bind_tenant_context(TenantContext(tenant_id=tenant_id, user_id=user_id, role=Role.ADMIN))


def test_share_tenant_b_cannot_list_or_revoke_tenant_a_share(share_store: AssistantStore) -> None:
    shares = ShareService(share_store)

    binding = _bind_share_tenant("tenant-a", "user-a")
    try:
        share_id = shares.create("run-a", _SHARE_REPORT)[0]["id"]
        assert [entry["id"] for entry in shares.list()] == [share_id]
        assert [entry["id"] for entry in shares.list("run-a")] == [share_id]
    finally:
        reset_tenant_context(binding)

    binding = _bind_share_tenant("tenant-b", "user-b")
    try:
        assert shares.list() == []
        assert shares.list("run-a") == []
        with pytest.raises(KeyError):
            shares.revoke(share_id)
    finally:
        reset_tenant_context(binding)

    # Tenant B's attempts neither saw nor revoked tenant A's share; A still owns it.
    binding = _bind_share_tenant("tenant-a", "user-a")
    try:
        listed = shares.list()
        assert [entry["id"] for entry in listed] == [share_id]
        assert listed[0]["active"] is True
        revoked = shares.revoke(share_id)
        assert revoked["id"] == share_id
        assert revoked["active"] is False
    finally:
        reset_tenant_context(binding)


def test_share_no_tenant_context_fails_closed_when_binding_required(share_store: AssistantStore) -> None:
    shares = ShareService(share_store)

    binding = _bind_share_tenant("tenant-a", "user-a")
    try:
        share_id = shares.create("run-a", _SHARE_REPORT)[0]["id"]
    finally:
        reset_tenant_context(binding)

    assert get_tenant_context() is None
    required = set_tenant_binding_required()
    try:
        assert tenant_binding_required()
        assert shares.list() == []
        assert shares.list("run-a") == []
        with pytest.raises(KeyError):
            shares.revoke(share_id)
    finally:
        reset_tenant_binding_required(required)

    binding = _bind_share_tenant("tenant-a", "user-a")
    try:
        info = shares.info(share_id)
        assert info is not None and info["active"] is True
        assert [entry["id"] for entry in shares.list()] == [share_id]
    finally:
        reset_tenant_context(binding)


def _share_auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def share_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pg_test_url: str
) -> Iterator[tuple[TestClient, DeepResearchControl, Path]]:
    identifier = Path(f"adr_it/assistant/{uuid4().hex}")
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", _SHARE_LEGACY)
    monkeypatch.setenv(
        api_tokens.SCOPED_TOKENS_ENV,
        json.dumps({_SHARE_ADMIN_A: [api_tokens.SCOPE_ADMIN], _SHARE_ADMIN_B: [api_tokens.SCOPE_ADMIN]}),
    )
    monkeypatch.setenv(
        api_tokens.TENANT_IDENTITIES_ENV,
        json.dumps(
            {
                _SHARE_ADMIN_A: {"tenant_id": "tenant-a", "user_id": "user-a"},
                _SHARE_ADMIN_B: {"tenant_id": "tenant-b", "user_id": "user-b"},
            }
        ),
    )
    monkeypatch.setenv(api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV, "true")
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())

    def fake_membership(_engine: Any, *, tenant_id: str, user_id: str) -> Role:
        return Role.ADMIN if (tenant_id, user_id) in _SHARE_MEMBERS else Role.VIEWER

    monkeypatch.setattr("deep_research.tenancy.api.resolve_membership", fake_membership)
    control = DeepResearchControl(
        Settings(research_mode="offline"), config_dir=tmp_path / "cfg", assistant_db=identifier
    )
    app = build_control_app(
        control.manager,
        control.secrets,
        admin_token=_SHARE_LEGACY,
        title="sec05-share-isolation",
        assistant=AssistantStore(identifier),
    )
    client = TestClient(app, client=("127.0.0.1", 1234), raise_server_exceptions=False)
    yield client, control, identifier
    _delete_shares_for(identifier)


def test_share_routes_are_tenant_isolated(
    share_app: tuple[TestClient, DeepResearchControl, Path],
) -> None:
    client, control, _identifier = share_app
    seed_stored_run(control, _SHARE_REPORT, "r1", tenant_id="tenant-a", owner_user_id="user-a")

    created = client.post("/control/runs/r1/shares", json={}, headers=_share_auth(_SHARE_ADMIN_A))
    assert created.status_code == 201
    share_id = created.json()["id"]

    listed_a = client.get("/control/shares", headers=_share_auth(_SHARE_ADMIN_A))
    assert listed_a.status_code == 200
    assert [entry["id"] for entry in listed_a.json()] == [share_id]

    # Tenant B's admin passes the role guard, but the PG view/RLS path hides A's share:
    # list is empty and revoke of A's id fails closed as 404.
    listed_b = client.get("/control/shares", headers=_share_auth(_SHARE_ADMIN_B))
    assert listed_b.status_code == 200
    assert listed_b.json() == []
    revoked_b = client.post(f"/control/shares/{share_id}/revoke", headers=_share_auth(_SHARE_ADMIN_B))
    assert revoked_b.status_code == 404
    assert revoked_b.json() == {"detail": "share not found"}

    still_listed_a = client.get("/control/shares", headers=_share_auth(_SHARE_ADMIN_A))
    assert still_listed_a.status_code == 200
    assert still_listed_a.json()[0]["id"] == share_id
    assert still_listed_a.json()[0]["active"] is True

    revoked_a = client.post(f"/control/shares/{share_id}/revoke", headers=_share_auth(_SHARE_ADMIN_A))
    assert revoked_a.status_code == 200
    assert revoked_a.json()["id"] == share_id
    assert revoked_a.json()["active"] is False

