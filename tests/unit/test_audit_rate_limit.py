"""P4/P5: in-process rate limit for security-audit writes.

The limiter caps audit *rows* only. The 403 denial is decided before the audit
write, so a dropped row never turns a denial into a pass or changes the body.
"""

from __future__ import annotations

import threading
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL, install_error_handlers
from deep_research.tenancy import audit as audit_module
from deep_research.tenancy.audit import (
    AuditRateLimiter,
    record_security_event,
    reset_audit_rate_limiter,
)

TENANT = "tenant-rate-limit-1"
USER = "user-rate-limit-1"
SECRET = "must-not-appear-in-logs-1234567890"

_ENV = "ADR_AUDIT_RATE_LIMIT_PER_MIN"


@pytest.fixture(autouse=True)
def _isolate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "3")
    reset_audit_rate_limiter()
    yield
    reset_audit_rate_limiter()


def _patch_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.tenancy.context import TenantContext

    monkeypatch.setattr(
        "deep_research.tenancy.context.get_tenant_context",
        lambda: TenantContext(tenant_id=TENANT, user_id=USER),
    )
    monkeypatch.setattr("deep_research.tenancy.context.tenant_binding_required", lambda: True)


def _patch_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: object())


def _denial_app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/denied")
    async def denied() -> None:
        raise PermissionError(f"cross-tenant {TENANT} {USER} {SECRET}")

    return app


def _record(monkeypatch: pytest.MonkeyPatch, action: str = "permission_denied") -> list[dict]:
    writes: list[dict] = []

    def _fake_record_audit(*_args, **kwargs):
        writes.append(kwargs)
        return "audit-1"

    monkeypatch.setattr(audit_module, "record_audit", _fake_record_audit)
    return writes


def _write(**kwargs: object):
    return record_security_event(
        object(),
        tenant_id=TENANT,
        actor_user_id=USER,
        action="permission_denied",
        **kwargs,
    )


def test_under_limit_writes_every_row(monkeypatch: pytest.MonkeyPatch) -> None:
    writes = _record(monkeypatch)
    for _ in range(3):
        assert _write() == "audit-1"
    assert len(writes) == 3
    assert audit_module.audit_rate_limiter().dropped == 0


def test_over_limit_skips_rows_and_counts_drops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "2")
    reset_audit_rate_limiter()
    writes = _record(monkeypatch)

    for index in range(5):
        assert _write() == ("audit-1" if index < 2 else None)

    assert len(writes) == 2
    assert audit_module.audit_rate_limiter().dropped == 3


def test_window_resets_allows_writes_again() -> None:
    clock = {"now": 1_000.0}
    limiter = AuditRateLimiter(2, clock=lambda: clock["now"])

    assert limiter.check(("tenant", "event"))
    assert limiter.check(("tenant", "event"))
    assert not limiter.check(("tenant", "event"))
    assert limiter.dropped == 1

    clock["now"] += 60.0
    assert limiter.check(("tenant", "event"))
    assert limiter.dropped == 1


def test_limiter_keys_are_per_tenant_and_per_event() -> None:
    limiter = AuditRateLimiter(2)
    for _ in range(2):
        assert limiter.check(("tenant-a", "permission_denied"))
    assert not limiter.check(("tenant-a", "permission_denied"))
    assert limiter.check(("tenant-b", "permission_denied"))
    assert limiter.check(("tenant-a", "cross_tenant_denied"))


def test_zero_unlimits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "0")
    reset_audit_rate_limiter()
    writes = _record(monkeypatch)

    for _ in range(200):
        assert _write() == "audit-1"

    assert len(writes) == 200
    assert audit_module.audit_rate_limiter().dropped == 0


def test_default_limit_is_60(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_ENV, raising=False)
    reset_audit_rate_limiter()
    assert audit_module.audit_rate_limiter().limit == 60


@pytest.mark.parametrize("raw", ["not-a-number", "-5"])
def test_invalid_limit_falls_back_to_default(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv(_ENV, raw)
    reset_audit_rate_limiter()
    assert audit_module.audit_rate_limiter().limit == 60


def test_limiter_is_thread_safe() -> None:
    limiter = AuditRateLimiter(50)
    allowed: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(20):
            if limiter.check(("tenant", "event")):
                with lock:
                    allowed.append(1)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(allowed) == 50
    assert limiter.dropped == 150


def test_403_is_returned_when_an_audit_row_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "1")
    reset_audit_rate_limiter()
    writes = _record(monkeypatch)
    _patch_engine(monkeypatch)
    _patch_tenant(monkeypatch)

    responses = [TestClient(_denial_app()).get("/denied") for _ in range(4)]

    assert [response.status_code for response in responses] == [403, 403, 403, 403]
    assert all(response.json() == {"detail": PERMISSION_DENIED_DETAIL} for response in responses)
    assert len(writes) == 1
    assert audit_module.audit_rate_limiter().dropped == 3


def test_rate_limited_log_line_has_no_ids_or_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(_ENV, "1")
    reset_audit_rate_limiter()
    writes = _record(monkeypatch)
    fake_logger = Mock()
    monkeypatch.setattr(audit_module, "logger", fake_logger)

    for _ in range(3):
        _write()

    assert len(writes) == 1
    assert fake_logger.warning.call_count == 2
    call_args, call_kwargs = fake_logger.warning.call_args
    assert call_args[0] == "security_audit_rate_limited"
    assert call_kwargs["event_type"] == "permission_denied"
    assert call_kwargs["dropped"] == 2
    blob = repr(call_args) + repr(call_kwargs)
    for secret in (TENANT, USER, SECRET):
        assert secret not in blob
