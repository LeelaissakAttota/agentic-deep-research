"""P7-05: scoped API tokens, legacy single-token regression, fail-closed auth.

All tests are offline and mock-only: the research application's submit/get are
stubbed so no orchestrator, database or network is involved.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest

from deep_research.api import main as api_main
from deep_research.api.research_service import ResearchRunResponse, ResearchSubmission

LEGACY = "t" * 32
SUBMIT_TOKEN = "submit-scoped-token-0001"
READ_TOKEN = "read-scoped-token-00001"
ADMIN_TOKEN = "admin-scoped-token-0001"
UNKNOWN_TOKEN = "unknown-scoped-token-01"
SHORT_TOKEN = "short"

SCOPED = {
    SUBMIT_TOKEN: ["research:submit"],
    READ_TOKEN: ["research:read"],
    ADMIN_TOKEN: ["control:admin"],
    UNKNOWN_TOKEN: ["bogus:scope"],
    SHORT_TOKEN: ["research:submit", "research:read"],
}
BODY = {"objective": "Deterministic battery research"}


def _response() -> ResearchRunResponse:
    return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="completed")


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=api_main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, **kwargs)


def _call(method: str, path: str, **kwargs: Any) -> httpx.Response:
    return asyncio.run(_request(method, path, **kwargs))


def _post(**kwargs: Any) -> httpx.Response:
    return _call("POST", "/research", **kwargs)


def _get(session_id: str = "00000000-0000-0000-0000-000000000001", **kwargs: Any) -> httpx.Response:
    return _call("GET", f"/research/{session_id}", **kwargs)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    async def fake_submit(submission: ResearchSubmission) -> ResearchRunResponse:
        return _response()

    def fake_get(session_id: object) -> ResearchRunResponse:
        return _response()

    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", LEGACY)
    monkeypatch.delenv("DEEP_RESEARCH_API_TOKENS", raising=False)
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 0)
    monkeypatch.setattr(api_main.research_application, "submit", fake_submit)
    monkeypatch.setattr(api_main.research_application, "get", fake_get)
    yield


def test_legacy_single_token_keeps_full_access() -> None:
    assert _post(json=BODY, headers=_auth(LEGACY)).status_code == 200
    assert _get(headers=_auth(LEGACY)).status_code == 200


def test_scoped_submit_token_allowed_on_submit_denied_on_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    assert _post(json=BODY, headers=_auth(SUBMIT_TOKEN)).status_code == 200
    denied = _get(headers=_auth(SUBMIT_TOKEN))
    assert denied.status_code == 403
    assert "scope" in denied.json()["detail"]


def test_scoped_read_token_allowed_on_read_denied_on_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    assert _get(headers=_auth(READ_TOKEN)).status_code == 200
    denied = _post(json=BODY, headers=_auth(READ_TOKEN))
    assert denied.status_code == 403


def test_unknown_scope_token_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    assert _post(json=BODY, headers=_auth(UNKNOWN_TOKEN)).status_code == 403
    assert _get(headers=_auth(UNKNOWN_TOKEN)).status_code == 403


def test_admin_scope_token_denied_on_research_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    assert _post(json=BODY, headers=_auth(ADMIN_TOKEN)).status_code == 403


def test_invalid_and_short_tokens_are_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    assert _post(json=BODY, headers=_auth("n" * 32)).status_code == 401
    assert _post(json=BODY, headers=_auth(SHORT_TOKEN)).status_code == 401  # <16 chars, ignored
    assert _post(json=BODY, headers={"Authorization": "bearer " + LEGACY}).status_code == 401


def test_no_token_is_401() -> None:
    assert _post(json=BODY).status_code == 401
    assert _get().status_code == 401


def test_unconfigured_503_but_health_contracts_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    denied = _post(json=BODY, headers=_auth(LEGACY))
    assert denied.status_code == 503
    assert denied.json()["detail"] == "research API bearer token is not configured"
    for path in ("/health", "/ready", "/version"):
        assert _call("GET", path).status_code == 200


def test_scoped_tokens_alone_satisfy_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    assert _post(json=BODY, headers=_auth(SUBMIT_TOKEN)).status_code == 200
    assert _get(headers=_auth(READ_TOKEN)).status_code == 200


def test_malformed_scoped_config_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", "{not json")
    assert _post(json=BODY, headers=_auth(LEGACY)).status_code == 200
    assert _post(json=BODY, headers=_auth(SUBMIT_TOKEN)).status_code == 401


def test_tokens_never_appear_in_error_bodies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_TOKENS", json.dumps(SCOPED))
    for token in (SUBMIT_TOKEN, READ_TOKEN, LEGACY):
        response = _post(json=BODY, headers=_auth("wrong-" + token))
        assert response.status_code == 401
        assert token not in response.text
