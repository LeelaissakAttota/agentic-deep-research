"""Bearer auth, body cap, and concurrency cap for the research API."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from deep_research.api import main as api_main
from deep_research.api.research_service import ResearchRunResponse, ResearchSubmission

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class _Client:
    def request(self, method: str, url: str, **kwargs: object) -> httpx.Response:
        async def _send() -> httpx.Response:
            transport = httpx.ASGITransport(app=api_main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                return await client.request(method, url, **kwargs)  # type: ignore[arg-type]

        return asyncio.run(_send())

    def get(self, url: str, **kwargs: object) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: object) -> httpx.Response:
        return self.request("POST", url, **kwargs)


client = _Client()


def test_health_and_docs_stay_open_without_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/version").status_code == 200
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    assert spec.json()["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
    assert client.get("/docs").status_code == 200


def test_research_rejects_missing_and_wrong_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    missing = client.post("/research", json={"objective": "microgrids"})
    wrong = client.post(
        "/research",
        json={"objective": "microgrids"},
        headers={"Authorization": "Bearer " + "n" * 32},
    )
    lowercase = client.post(
        "/research",
        json={"objective": "microgrids"},
        headers={"Authorization": f"bearer {TOKEN}"},
    )
    lookup = client.get("/research/00000000-0000-0000-0000-000000000001")
    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert lowercase.status_code == 401
    assert lookup.status_code == 401
    assert missing.json()["detail"] == "invalid or missing bearer token"
    # An invalid body must not leak a 422 before the token check.
    invalid = client.post("/research", json={"objective": "   "})
    assert invalid.status_code == 401


def test_research_accepts_the_configured_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    response = client.post("/research", json={"objective": "Deterministic battery research"}, headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    lookup = client.get(f"/research/{body['session_id']}", headers=AUTH)
    assert lookup.status_code == 200
    assert lookup.json()["session_id"] == body["session_id"]


@pytest.mark.parametrize("token", ["", "short-token", "x" * 15])
def test_research_fails_closed_when_token_is_not_configured(monkeypatch: pytest.MonkeyPatch, token: str) -> None:
    if token:
        monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", token)
    else:
        monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    no_header = client.post("/research", json={"objective": "should not run"})
    with_header = client.post(
        "/research",
        json={"objective": "should not run"},
        headers={"Authorization": f"Bearer {token or TOKEN}"},
    )
    assert no_header.status_code == 503
    assert with_header.status_code == 503
    assert no_header.json()["detail"] == "research API bearer token is not configured"
    assert "session_id" not in no_header.text
    assert client.get("/health").status_code == 200


def test_body_over_the_limit_returns_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    monkeypatch.setattr(api_main.settings, "api_max_body_bytes", 80)
    response = client.post(
        "/research",
        content=b'{"objective":"' + b"x" * 120 + b'"}',
        headers={**AUTH, "content-type": "application/json"},
    )
    assert response.status_code == 413
    assert "too large" in response.json()["detail"]
    assert "80" in response.json()["detail"]


@pytest.mark.asyncio
async def test_understated_content_length_is_still_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    monkeypatch.setattr(api_main.settings, "api_max_body_bytes", 32)
    payload = b'{"objective":"' + b"x" * 80 + b'"}'
    sent = False

    async def receive() -> dict[str, object]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": payload, "more_body": False}

    status: int | None = None

    async def send(message: dict[str, object]) -> None:
        nonlocal status
        if message.get("type") == "http.response.start":
            code = message.get("status")
            status = code if isinstance(code, int) else None

    scope = {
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
            (b"content-length", b"1"),
            (b"authorization", f"Bearer {TOKEN}".encode()),
        ],
        "client": ("127.0.0.1", 123),
        "server": ("testserver", 80),
    }
    await api_main.app(scope, receive, send)
    assert status == 413


@pytest.mark.asyncio
async def test_concurrency_limit_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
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
            first = asyncio.create_task(http.post("/research", json={"objective": "one"}, headers=AUTH))
            await asyncio.wait_for(started.wait(), timeout=5)
            second = await http.post("/research", json={"objective": "two"}, headers=AUTH)
            assert second.status_code == 429
            assert second.json()["detail"] == "too many concurrent research runs"
            release.set()
            done = await first
            assert done.status_code == 200
    finally:
        release.set()
        if first is not None and not first.done():
            first.cancel()
            try:
                await first
            except asyncio.CancelledError:
                pass
        assert api_main._runs.inflight == 0


def test_container_listens_inside_and_compose_publishes_loopback() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert '"--host", "0.0.0.0"' in dockerfile
    assert "127.0.0.1:${ADR_API_PORT:-8000}:8000" in compose
    assert 'profiles: ["api"]' in compose


def test_checked_in_openapi_matches_the_app() -> None:
    on_disk = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))
    spec = api_main.app.openapi()
    assert spec["components"]["securitySchemes"]["bearerAuth"]["type"] == "http"
    assert spec["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
    assert spec["paths"]["/research"]["post"]["security"] == [{"bearerAuth": []}]
    assert spec["paths"]["/research/{session_id}"]["get"]["security"] == [{"bearerAuth": []}]
    assert "security" not in spec["paths"]["/health"]["get"]
    assert "security" not in spec["paths"]["/ready"]["get"]
    assert "security" not in spec["paths"]["/version"]["get"]
    assert on_disk == spec
