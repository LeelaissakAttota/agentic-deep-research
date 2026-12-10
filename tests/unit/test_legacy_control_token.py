"""SEC-03: the legacy control token can be disabled and fails closed in
tenant mode.

``DEEP_RESEARCH_CONTROL_TOKEN`` grants full admin scope with no tenant
binding. These tests pin the policy in ``security/api_tokens.py``:

* disabled via setting -> 401 (even in single-user mode);
* tenant/scoped tokens configured -> legacy refused by default (fail
  closed), unless explicitly allowed in the environment;
* enabled single-user (no scoped/tenant tokens) -> works as before;
* startup warning is logged without any secret.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest

from deep_research.api import main as api_main
from deep_research.api.research_service import ResearchRunResponse, ResearchSubmission
from deep_research.core.config import Settings
from deep_research.security import api_tokens
from deep_research.security.api_tokens import (
    ALL_SCOPES,
    AuthFailure,
    Authorized,
    TenantIdentity,
    TokenRegistry,
    authorize,
)

LEGACY = "legacy-control-token-0001"
TENANT_TOKEN = "tenant-scoped-token-001"
SUBMIT_TOKEN = "submit-scoped-token-0001"
ALLOW_ENV = api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV
ALLOW_ENV_ALT = api_tokens.ALLOW_LEGACY_CONTROL_TOKEN_ENV_ALT
BODY = {"objective": "SEC-03 battery research"}


@pytest.fixture(autouse=True)
def _clean_allow_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ALLOW_ENV, raising=False)
    monkeypatch.delenv(ALLOW_ENV_ALT, raising=False)


def _single_user() -> TokenRegistry:
    return TokenRegistry(single=LEGACY, scoped={}, tenants={})


def _tenant_mode() -> TokenRegistry:
    return TokenRegistry(
        single=LEGACY,
        scoped={TENANT_TOKEN: frozenset({api_tokens.SCOPE_ADMIN})},
        tenants={TENANT_TOKEN: TenantIdentity(tenant_id="t1", user_id="u1")},
    )


# --- authorize() unit policy ---------------------------------------------------


def test_enabled_single_user_legacy_works() -> None:
    result = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_ADMIN, registry=_single_user())
    assert isinstance(result, Authorized)
    assert result.scopes == ALL_SCOPES
    assert result.tenant is None


def test_disabled_single_user_legacy_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_ENV, "false")
    result = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_ADMIN, registry=_single_user())
    assert isinstance(result, AuthFailure)
    assert result.status_code == 401
    assert LEGACY not in result.detail


def test_tenant_tokens_configured_legacy_refused_by_default() -> None:
    reg = _tenant_mode()
    denied = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_ADMIN, registry=reg)
    assert isinstance(denied, AuthFailure)
    assert denied.status_code == 401
    # The tenant-scoped token itself still works and keeps its binding.
    allowed = authorize(f"Bearer {TENANT_TOKEN}", api_tokens.SCOPE_ADMIN, registry=reg)
    assert isinstance(allowed, Authorized)
    assert allowed.tenant == TenantIdentity(tenant_id="t1", user_id="u1")


def test_tenant_mode_explicit_allow_env_legacy_works(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_ENV, "true")
    result = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_ADMIN, registry=_tenant_mode())
    assert isinstance(result, Authorized)
    assert result.scopes == ALL_SCOPES


def test_tenant_mode_explicit_allow_alt_env_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_ENV_ALT, "true")
    result = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_ADMIN, registry=_tenant_mode())
    assert isinstance(result, Authorized)


def test_tenant_mode_explicit_false_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_ENV, "false")
    reg = _tenant_mode()
    denied = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_ADMIN, registry=reg)
    assert isinstance(denied, AuthFailure)
    assert denied.status_code == 401
    allowed = authorize(f"Bearer {TENANT_TOKEN}", api_tokens.SCOPE_ADMIN, registry=reg)
    assert isinstance(allowed, Authorized)


def test_scoped_only_legacy_refused_by_default() -> None:
    reg = TokenRegistry(
        single=LEGACY,
        scoped={SUBMIT_TOKEN: frozenset({api_tokens.SCOPE_SUBMIT})},
        tenants={},
    )
    denied = authorize(f"Bearer {LEGACY}", api_tokens.SCOPE_SUBMIT, registry=reg)
    assert isinstance(denied, AuthFailure)
    assert denied.status_code == 401
    allowed = authorize(f"Bearer {SUBMIT_TOKEN}", api_tokens.SCOPE_SUBMIT, registry=reg)
    assert isinstance(allowed, Authorized)


# --- settings --------------------------------------------------------------------


def test_settings_allow_legacy_defaults_true_blank_and_false(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().allow_legacy_control_token is True
    monkeypatch.setenv(ALLOW_ENV, "")
    assert Settings().allow_legacy_control_token is True
    monkeypatch.setenv(ALLOW_ENV, "false")
    assert Settings().allow_legacy_control_token is False


# --- startup warning: present, secret-free ---------------------------------------


def test_startup_warning_enabled_no_secret(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="deep_research.security.api_tokens"):
        api_tokens.warn_legacy_token_status(registry=_single_user())
    assert "legacy control token is ENABLED" in caplog.text
    assert LEGACY not in caplog.text


def test_startup_warning_refused_no_secret(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="deep_research.security.api_tokens"):
        api_tokens.warn_legacy_token_status(registry=_tenant_mode())
    assert "legacy control token is REFUSED" in caplog.text
    assert LEGACY not in caplog.text
    assert TENANT_TOKEN not in caplog.text


# --- HTTP level (research API) -----------------------------------------------------


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=api_main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, **kwargs)


def _post(**kwargs: Any) -> httpx.Response:
    return asyncio.run(_request("POST", "/research", **kwargs))


@pytest.fixture(autouse=True)
def _stubbed_app(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    async def fake_submit(submission: ResearchSubmission) -> ResearchRunResponse:
        return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="completed")

    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 0)
    monkeypatch.setattr(api_main.research_application, "submit", fake_submit)
    yield


def test_http_single_user_legacy_works(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.delenv("DEEP_RESEARCH_API_TOKENS", raising=False)
    monkeypatch.delenv("DEEP_RESEARCH_API_TOKEN_TENANTS", raising=False)
    assert _post(json=BODY, headers=_auth(LEGACY)).status_code == 200


def test_http_legacy_disabled_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(ALLOW_ENV, "false")
    denied = _post(json=BODY, headers=_auth(LEGACY))
    assert denied.status_code == 401
    assert LEGACY not in denied.text


def test_http_tenant_mode_legacy_refused_scoped_token_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.setenv(
        "DEEP_RESEARCH_API_TOKENS",
        json.dumps({SUBMIT_TOKEN: ["research:submit"], TENANT_TOKEN: ["control:admin"]}),
    )
    monkeypatch.setenv(
        "DEEP_RESEARCH_API_TOKEN_TENANTS",
        json.dumps({TENANT_TOKEN: {"tenant_id": "t1", "user_id": "u1"}}),
    )
    denied = _post(json=BODY, headers=_auth(LEGACY))
    assert denied.status_code == 401
    assert LEGACY not in denied.text
    assert _post(json=BODY, headers=_auth(SUBMIT_TOKEN)).status_code == 200
