"""P7-06: credential-free readiness diagnostics."""

from __future__ import annotations

import asyncio

import httpx

from deep_research.api import main as api_main
from deep_research.observability.readiness import readiness_snapshot


def test_snapshot_reports_only_booleans_and_bounded_details(monkeypatch) -> None:
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", "t" * 32)
    monkeypatch.setenv("ADR_DATABASE_URL", "postgresql://user:secret@db.invalid/adr")
    result = readiness_snapshot()
    assert result["ready"] is True
    assert {c["name"] for c in result["checks"]} == {"control_token", "postgres_url"}
    assert all(c["detail"] == "configured" for c in result["checks"])
    assert "secret" not in str(result) and "db.invalid" not in str(result)


def test_missing_dependencies_are_reported_without_secrets(monkeypatch) -> None:
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    result = readiness_snapshot()
    assert result["ready"] is False
    assert all(c["ready"] is False and c["detail"] == "unconfigured" for c in result["checks"])


def test_ready_endpoint_contract_unchanged() -> None:
    async def call() -> httpx.Response:
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get("/ready")

    response = asyncio.run(call())
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
