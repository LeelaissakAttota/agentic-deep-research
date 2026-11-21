"""P3-01 — opt-in, bearer-protected, loopback-only Prometheus scrape route."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from deep_research.api import main as api_main
from deep_research.observability.metrics import MetricsRegistry

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _get(path: str, *, headers: dict[str, str] | None = None, host: str = "127.0.0.1") -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=api_main.app, client=(host, 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get(path, headers=headers)

    return asyncio.run(send())


def _enabled_registry(*, secret: str | None = None) -> MetricsRegistry:
    registry = MetricsRegistry(enabled=True)
    kind = secret if secret is not None else "model"
    registry.increment("adr_operations_total", kind=kind)
    registry.observe("adr_operation_duration_seconds", 0.05, kind=kind)
    return registry


@pytest.fixture(autouse=True)
def _restore_metrics(monkeypatch: pytest.MonkeyPatch) -> Any:
    original = api_main.research_application.metrics
    monkeypatch.delenv("ADR_METRICS_SCRAPE_ENABLED", raising=False)
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_TOKEN", TOKEN)
    yield
    api_main.research_application.metrics = original


def test_metrics_route_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry())
    assert _get("/metrics", headers=AUTH).status_code == 404


def test_metrics_route_requires_valid_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_METRICS_SCRAPE_ENABLED", "true")
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry())
    assert _get("/metrics").status_code == 401
    assert _get("/metrics", headers={"Authorization": "Bearer " + "n" * 32}).status_code == 401


def test_metrics_route_fails_closed_when_token_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_METRICS_SCRAPE_ENABLED", "true")
    monkeypatch.delenv("DEEP_RESEARCH_CONTROL_TOKEN", raising=False)
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry())
    assert _get("/metrics", headers=AUTH).status_code == 503


def test_metrics_route_returns_prometheus_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_METRICS_SCRAPE_ENABLED", "true")
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry())
    response = _get("/metrics", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "# TYPE adr_operations_total counter" in response.text
    assert "# TYPE adr_operation_duration_seconds histogram" in response.text
    assert 'adr_operations_total{kind="model"} 1' in response.text
    assert 'adr_operation_duration_seconds_count{kind="model"} 1' in response.text


def test_metrics_route_is_loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_METRICS_SCRAPE_ENABLED", "true")
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry())
    assert _get("/metrics", headers=AUTH, host="203.0.113.5").status_code == 403
    assert _get("/metrics", headers=AUTH, host="::1").status_code == 200


def test_metrics_route_never_exposes_sensitive_content(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_METRICS_SCRAPE_ENABLED", "true")
    secret = "synthetic_sensitive_marker_for_test_only"
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry(secret=secret))
    response = _get("/metrics", headers=AUTH)
    assert response.status_code == 200
    assert secret not in response.text
    assert 'kind="unknown"' in response.text


def test_research_auth_boundary_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_METRICS_SCRAPE_ENABLED", "true")
    monkeypatch.setattr(api_main.research_application, "metrics", _enabled_registry())
    assert _get("/research/not-a-session").status_code == 401
