"""P6-08: opt-in, per-client request rate limiting on the research API.

All tests are offline, deterministic and use a controllable clock (no sleeps).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from deep_research.api import main as api_main
from deep_research.api.research_service import ResearchRunResponse, ResearchSubmission
from deep_research.core.config import (
    DEFAULT_API_RATE_LIMIT_PER_CLIENT,
    DEFAULT_API_RATE_LIMIT_WINDOW_SECONDS,
    Settings,
)

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
BODY = {"objective": "Deterministic battery research"}


class FakeClock:
    """Monotonic-clock stand-in so window tests never sleep."""

    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def _request(
    host: str = "127.0.0.1",
    method: str = "POST",
    path: str = "/research",
    **kwargs: Any,
) -> httpx.Response:
    transport = httpx.ASGITransport(app=api_main.app, client=(host, 12345))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, **kwargs)


def _post(host: str = "127.0.0.1", **kwargs: Any) -> httpx.Response:
    return asyncio.run(_request(host, "POST", "/research", **kwargs))


@pytest.fixture(autouse=True)
def _isolated_api(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Hermetic API defaults; a fast fake submit keeps repeated requests cheap."""

    async def fake_submit(submission: ResearchSubmission) -> ResearchRunResponse:
        return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="completed")

    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 0)
    monkeypatch.setattr(api_main.settings, "api_rate_limit_window_seconds", 60.0)
    monkeypatch.setattr(api_main.settings, "api_max_body_bytes", 32 * 1024 * 1024)
    monkeypatch.setattr(api_main.settings, "api_max_concurrent_research", 2)
    monkeypatch.setattr(api_main.research_application, "submit", fake_submit)
    limiter = api_main._client_limiter
    limiter.reset()
    yield
    limiter.reset()


# --- 1. Threshold enforcement ------------------------------------------------


def test_threshold_enforcement_and_json_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 2)
    assert _post(json=BODY, headers=AUTH).status_code == 200
    assert _post(json=BODY, headers=AUTH).status_code == 200
    denied = _post(json=BODY, headers=AUTH)
    assert denied.status_code == 429
    assert denied.json() == {"detail": "too many requests for this client"}


# --- 2. Client isolation ----------------------------------------------------


def test_distinct_clients_have_independent_budgets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    assert _post(host="10.0.0.1", json=BODY, headers=AUTH).status_code == 200
    assert _post(host="10.0.0.1", json=BODY, headers=AUTH).status_code == 429
    assert _post(host="10.0.0.2", json=BODY, headers=AUTH).status_code == 200
    assert _post(host="10.0.0.1", json=BODY, headers=AUTH).status_code == 429


# --- 3. Disabled default ----------------------------------------------------


def test_disabled_by_default_keeps_existing_behavior() -> None:
    for _ in range(5):
        assert _post(json=BODY, headers=AUTH).status_code == 200
    assert api_main._client_limiter.size == 0


# --- 4. Authentication precedence ------------------------------------------


def test_unauthenticated_requests_do_not_consume_budgets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    assert _post(json=BODY).status_code == 401
    assert _post(json=BODY, headers={"Authorization": "Bearer " + "n" * 32}).status_code == 401
    assert api_main._client_limiter.size == 0
    assert _post(json=BODY, headers=AUTH).status_code == 200
    assert _post(json=BODY, headers=AUTH).status_code == 429


def test_unconfigured_auth_returns_503_even_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    assert _post(json=BODY, headers=AUTH).status_code == 503
    assert api_main._client_limiter.size == 0


def test_invalid_body_without_token_stays_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    assert _post(json={"objective": "   "}).status_code == 401


# --- 5. Configuration -------------------------------------------------------


def test_rate_limit_settings_defaults() -> None:
    settings = Settings()
    assert settings.api_rate_limit_per_client == DEFAULT_API_RATE_LIMIT_PER_CLIENT == 0
    assert settings.api_rate_limit_window_seconds == DEFAULT_API_RATE_LIMIT_WINDOW_SECONDS == 60.0


def test_rate_limit_settings_valid_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_RATE_LIMIT_PER_CLIENT", "7")
    monkeypatch.setenv("DEEP_RESEARCH_API_RATE_LIMIT_WINDOW_SECONDS", "30")
    settings = Settings()
    assert settings.api_rate_limit_per_client == 7
    assert settings.api_rate_limit_window_seconds == 30.0


def test_rate_limit_settings_blank_env_uses_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_RATE_LIMIT_PER_CLIENT", "")
    monkeypatch.setenv("DEEP_RESEARCH_API_RATE_LIMIT_WINDOW_SECONDS", "  ")
    settings = Settings()
    assert settings.api_rate_limit_per_client == 0
    assert settings.api_rate_limit_window_seconds == 60.0


@pytest.mark.parametrize("raw", ["-1", "10001"])
def test_invalid_rate_limit_value_rejected(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_RATE_LIMIT_PER_CLIENT", raw)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("raw", ["0", "-1", "86401"])
def test_invalid_window_value_rejected(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_API_RATE_LIMIT_WINDOW_SECONDS", raw)
    with pytest.raises(ValidationError):
        Settings()


# --- 6. Missing / malformed client identity ---------------------------------


def test_peer_client_key_ignores_forwarded_header_and_is_bounded() -> None:
    assert (
        api_main._peer_client_key(
            {"client": ("10.0.0.9", 123), "headers": [(b"x-forwarded-for", b"9.9.9.9")]}
        )
        == "host:10.0.0.9"
    )
    assert api_main._peer_client_key({"client": None}) == "host:unknown-peer"
    assert api_main._peer_client_key({"client": ("x" * 500, 1)}) == "host:unknown-peer"


@pytest.mark.asyncio
async def test_malformed_identity_uses_one_bounded_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    limiter = api_main.ClientRateLimiter(clock=FakeClock().monotonic)
    monkeypatch.setattr(api_main, "_client_limiter", limiter)

    async def call(client: object) -> int:
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/research",
            "raw_path": b"/research",
            "query_string": b"",
            "headers": [
                (b"content-type", b"application/json"),
                (b"authorization", f"Bearer {TOKEN}".encode()),
            ],
            "client": client,
            "server": ("testserver", 80),
        }

        async def receive() -> dict[str, object]:
            return {
                "type": "http.request",
                "body": b'{"objective":"Deterministic battery research"}',
                "more_body": False,
            }

        status: list[int] = []

        async def send(message: dict[str, object]) -> None:
            if message.get("type") == "http.response.start":
                code = message.get("status")
                if isinstance(code, int):
                    status.append(code)

        await api_main.app(scope, receive, send)
        return status[0]

    malformed: list[object] = [None, "not-a-tuple", (), (123, 80), ("x" * 500, 1)]
    assert await call(malformed[0]) == 200
    for identity in malformed[1:]:
        assert await call(identity) == 429  # shared sentinel: no unlimited bypass
    assert limiter.size == 1


# --- 7. Bounded state and deterministic time --------------------------------


def test_bounded_state_fails_closed_when_full_and_purges_when_expired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    clock = FakeClock()
    limiter = api_main.ClientRateLimiter(clock=clock.monotonic, max_clients=2)
    monkeypatch.setattr(api_main, "_client_limiter", limiter)

    assert _post(host="10.1.0.1", json=BODY, headers=AUTH).status_code == 200
    assert _post(host="10.1.0.2", json=BODY, headers=AUTH).status_code == 200
    assert limiter.size == 2
    assert _post(host="10.1.0.3", json=BODY, headers=AUTH).status_code == 429
    assert limiter.size == 2  # no bypass, no unbounded growth

    clock.advance(61)  # no real sleep
    assert _post(host="10.1.0.3", json=BODY, headers=AUTH).status_code == 200
    assert limiter.size <= 2


def test_window_expiry_restores_budget_with_controlled_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    clock = FakeClock()
    monkeypatch.setattr(
        api_main, "_client_limiter", api_main.ClientRateLimiter(clock=clock.monotonic, max_clients=8)
    )

    assert _post(host="10.2.0.1", json=BODY, headers=AUTH).status_code == 200
    assert _post(host="10.2.0.1", json=BODY, headers=AUTH).status_code == 429
    clock.advance(59)
    assert _post(host="10.2.0.1", json=BODY, headers=AUTH).status_code == 429
    clock.advance(2)
    assert _post(host="10.2.0.1", json=BODY, headers=AUTH).status_code == 200


def test_limiter_exception_fails_closed_without_leaking_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)

    class Broken:
        def allow(self, key: str) -> bool:
            raise RuntimeError("secret internal detail")

    monkeypatch.setattr(api_main, "_client_limiter", Broken())
    denied = _post(json=BODY, headers=AUTH)
    assert denied.status_code == 429
    assert "secret internal detail" not in denied.text


# --- 9. Regression ----------------------------------------------------------


def test_existing_body_cap_still_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 1)
    monkeypatch.setattr(api_main.settings, "api_max_body_bytes", 80)
    payload = b'{"objective":"' + b"x" * 120 + b'"}'
    response = asyncio.run(
        _request(
            "127.0.0.1",
            "POST",
            "/research",
            content=payload,
            headers={**AUTH, "content-type": "application/json"},
        )
    )
    assert response.status_code == 413
    assert "too large" in response.json()["detail"]


@pytest.mark.asyncio
async def test_global_concurrency_429_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.settings, "api_rate_limit_per_client", 0)
    monkeypatch.setattr(api_main.settings, "api_max_concurrent_research", 1)
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow(submission: ResearchSubmission) -> ResearchRunResponse:
        started.set()
        await release.wait()
        return ResearchRunResponse(session_id=uuid4(), request_id=uuid4(), status="completed")

    monkeypatch.setattr(api_main.research_application, "submit", slow)
    first: asyncio.Task[httpx.Response] | None = None
    try:
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            first = asyncio.create_task(http.post("/research", json=BODY, headers=AUTH))
            await asyncio.wait_for(started.wait(), timeout=5)
            second = await http.post("/research", json=BODY, headers=AUTH)
            assert second.status_code == 429
            assert second.json()["detail"] == "too many concurrent research runs"
            release.set()
            assert (await first).status_code == 200
    finally:
        release.set()
        if first is not None and not first.done():
            first.cancel()
            try:
                await first
            except asyncio.CancelledError:
                pass
        assert api_main._runs.inflight == 0


def test_openapi_contract_unchanged() -> None:
    on_disk = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))
    assert on_disk == api_main.app.openapi()
