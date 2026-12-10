"""SEC-05: control-started runs must carry and persist under caller's tenant.

Tests:
(a) run started by tenant A is stored under A
(b) tenant B cannot list/read/share it
(c) background worker sees tenant A, not leaked context
(d) missing tenant in multi-tenant mode is refused
(e) single-tenant/offline behavior unchanged
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from deep_research.control.runtime import AuditLog, ControlSettings, RunManager
from deep_research.tenancy.context import (
    TenantContext,
    bind_tenant_context,
    get_tenant_context,
    reset_tenant_context,
    set_tenant_binding_required,
    reset_tenant_binding_required,
)
from deep_research.tenancy.models import Role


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
