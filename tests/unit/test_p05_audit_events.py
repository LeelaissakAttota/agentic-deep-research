"""P0-5: one best-effort security-audit row on tenant-bound 403 denials."""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deep_research.api import main
from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL, install_error_handlers
from deep_research.security.api_tokens import Authorized, TenantIdentity
from deep_research.tenancy.context import TenantContext

TENANT = "tenant-audit-1"
USER = "user-audit-1"
SECRET = "never-in-response-or-row-1234567890"


def _patch_engine(monkeypatch: pytest.MonkeyPatch, engine: Any) -> None:
    monkeypatch.setattr("deep_research.tenancy.db.tenancy_engine", lambda: engine)


def _permission_app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/denied")
    async def denied() -> None:
        raise PermissionError(f"cross-tenant {TENANT} {USER} {SECRET}")

    return app


def test_permission_denied_writes_one_security_audit_row(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from deep_research.tenancy import audit as audit_module

    calls: list[dict[str, Any]] = []
    mock = Mock(side_effect=lambda *_args, **kwargs: calls.append(kwargs) or "audit-1")
    monkeypatch.setattr(audit_module, "record_audit", mock)
    _patch_engine(monkeypatch, object())

    ctx = TenantContext(tenant_id=TENANT, user_id=USER)
    monkeypatch.setattr("deep_research.tenancy.context.get_tenant_context", lambda: ctx)
    monkeypatch.setattr("deep_research.tenancy.context.tenant_binding_required", lambda: True)

    response = TestClient(_permission_app()).get("/denied")

    assert response.status_code == 403
    assert response.json() == {"detail": PERMISSION_DENIED_DETAIL}
    assert SECRET not in response.text
    assert TENANT not in response.text
    assert USER not in response.text
    assert len(calls) == 1
    row = calls[0]
    assert row["tenant_id"] == TENANT
    assert row["actor_user_id"] == USER
    assert row["action"] == "permission_denied"
    assert row["outcome"] == "denied"
    assert row["resource_type"] == "http_request"
    assert row["resource_id"] is None
    assert "metadata" not in row or not row["metadata"]


def test_audit_failure_does_not_change_403_or_body(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from deep_research.tenancy import audit as audit_module

    monkeypatch.setattr(
        audit_module,
        "record_audit",
        Mock(side_effect=RuntimeError(f"audit db down {SECRET}")),
    )
    _patch_engine(monkeypatch, object())
    ctx = TenantContext(tenant_id=TENANT, user_id=USER)
    monkeypatch.setattr("deep_research.tenancy.context.get_tenant_context", lambda: ctx)

    response = TestClient(_permission_app()).get("/denied")

    assert response.status_code == 403
    assert response.json() == {"detail": PERMISSION_DENIED_DETAIL}
    assert SECRET not in response.text


def test_unbound_permission_denial_writes_no_row(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from deep_research.tenancy import audit as audit_module

    mock = Mock(return_value="audit-1")
    monkeypatch.setattr(audit_module, "record_audit", mock)
    _patch_engine(monkeypatch, object())
    monkeypatch.setattr("deep_research.tenancy.context.get_tenant_context", lambda: None)
    monkeypatch.setattr("deep_research.tenancy.context.tenant_binding_required", lambda: False)

    response = TestClient(_permission_app()).get("/denied")

    assert response.status_code == 403
    assert response.json() == {"detail": PERMISSION_DENIED_DETAIL}
    mock.assert_not_called()


def test_tenant_auth_rejection_writes_audit_row(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from deep_research.tenancy import audit as audit_module

    calls: list[dict[str, Any]] = []
    mock = Mock(side_effect=lambda *_args, **kwargs: calls.append(kwargs) or "audit-2")
    monkeypatch.setattr(audit_module, "record_audit", mock)
    _patch_engine(monkeypatch, object())

    authorized = Authorized(scopes=frozenset(), tenant=TenantIdentity(tenant_id=TENANT, user_id=USER))
    monkeypatch.setattr(main, "_requires_bearer", lambda _path: True)
    monkeypatch.setattr(main, "research_authorization", lambda *_a, **_k: authorized)

    def _reject(_scope: Any, _authorized: Any) -> Any:
        raise PermissionError(f"cross-tenant {TENANT} {SECRET}")

    monkeypatch.setattr(main, "_establish_tenant_context", _reject)

    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    async def inner(_scope: Any, _receive: Any, _send: Any) -> None:
        pytest.fail("denied request must not reach the application")

    scope = {
        "type": "http",
        "path": "/research/submit",
        "method": "POST",
        "headers": [(b"authorization", b"Bearer token")],
        "client": ("127.0.0.1", 1234),
    }
    asyncio.run(main.ResearchGuardMiddleware(inner)(scope, receive, send))

    start = next(m for m in messages if m["type"] == "http.response.start")
    body = next(m for m in messages if m["type"] == "http.response.body")
    assert start["status"] == 403
    assert json.loads(body["body"]) == {"detail": PERMISSION_DENIED_DETAIL}
    assert SECRET not in body["body"].decode()
    assert TENANT not in body["body"].decode()
    assert len(calls) == 1
    assert calls[0]["tenant_id"] == TENANT
    assert calls[0]["actor_user_id"] == USER
    assert calls[0]["action"] == "cross_tenant_denied"
    assert calls[0]["outcome"] == "denied"


def test_middleware_audit_failure_keeps_403(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from deep_research.tenancy import audit as audit_module

    monkeypatch.setattr(audit_module, "record_audit", Mock(side_effect=RuntimeError(f"db {SECRET}")))
    _patch_engine(monkeypatch, object())
    authorized = Authorized(scopes=frozenset(), tenant=TenantIdentity(tenant_id=TENANT, user_id=USER))
    monkeypatch.setattr(main, "_requires_bearer", lambda _path: True)
    monkeypatch.setattr(main, "research_authorization", lambda *_a, **_k: authorized)

    def _reject(_scope: Any, _authorized: Any) -> Any:
        raise PermissionError("cross-tenant")

    monkeypatch.setattr(main, "_establish_tenant_context", _reject)
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    async def inner(_scope: Any, _receive: Any, _send: Any) -> None:
        pytest.fail("denied request must not reach the application")

    scope = {"type": "http", "path": "/research/submit", "method": "POST", "headers": []}
    asyncio.run(main.ResearchGuardMiddleware(inner)(scope, receive, send))

    start = next(m for m in messages if m["type"] == "http.response.start")
    body = next(m for m in messages if m["type"] == "http.response.body")
    assert start["status"] == 403
    assert json.loads(body["body"]) == {"detail": PERMISSION_DENIED_DETAIL}
    assert SECRET not in body["body"].decode()


def test_record_audit_uses_tenant_transaction_for_scoped_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.tenancy import audit as audit_module

    seen: list[Any] = []

    class _Conn:
        def execute(self, statement: Any) -> None:
            seen.append(statement)

    @contextmanager
    def _fake_tenant_transaction(engine: Any, tenant_id: str) -> Any:
        seen.append(("begin", engine, tenant_id))
        yield _Conn()

    monkeypatch.setattr(audit_module, "tenant_transaction", _fake_tenant_transaction)
    engine = object()
    audit_id = audit_module.record_audit(
        engine,
        tenant_id=TENANT,
        actor_user_id=USER,
        action="permission_denied",
        outcome="denied",
    )

    assert isinstance(audit_id, str)
    assert seen[0] == ("begin", engine, TENANT)
    assert len(seen) == 2
