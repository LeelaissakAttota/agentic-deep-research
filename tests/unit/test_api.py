"""
Tests for the API endpoints.
"""

import asyncio
from typing import Any

import httpx
import pytest

from deep_research.api.main import app

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class _SyncASGIClient:
    """Minimal sync client over httpx.ASGITransport.

    Replaces ``fastapi.testclient.TestClient``, whose httpx backend is
    deprecated in Starlette (it now wants the separate ``httpx2`` package).
    """

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        async def _send() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
                return await c.request(method, url, **kwargs)

        return asyncio.run(_send())

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)


client = _SyncASGIClient()


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_check():
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_version_info():
    response = client.get("/version")
    assert response.status_code == 200
    data = response.json()
    from deep_research.core.config import settings

    assert data["app_name"] == settings.app_name
    assert data["version"] == settings.version
    assert data["environment"] == settings.environment


def test_research_submission_and_status_lookup_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    response = client.post(
        "/research",
        json={"objective": "Deterministic battery reliability research"},
        headers=AUTH,
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "completed"
    assert data["report"]["evidence_gathered"]
    assert data["report"]["sources_consulted"]
    assert data["runtime"]["usage"]["iterations_started"] == 1

    lookup = client.get(f"/research/{data['session_id']}", headers=AUTH)
    assert lookup.status_code == 200
    assert lookup.json() == data


def test_research_api_validates_input_and_returns_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    invalid = client.post("/research", json={"objective": "   "}, headers=AUTH)
    missing = client.get("/research/00000000-0000-0000-0000-000000000001", headers=AUTH)

    assert invalid.status_code == 422
    assert missing.status_code == 404
