"""P7-01/P7-02: documented deployment topology matches the container files."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _compose() -> dict[str, object]:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_compose_services_are_loopback_only_and_profile_gated() -> None:
    compose = _compose()
    services = compose["services"]
    assert isinstance(services, dict)
    assert {"postgres", "redis", "minio", "minio-init", "otel-collector", "neo4j", "api"} <= set(services)
    for name, spec in services.items():
        assert isinstance(spec, dict)
        ports = spec.get("ports", [])
        assert isinstance(ports, list)
        for binding in ports:
            assert isinstance(binding, str) and binding.startswith("127.0.0.1:"), (name, binding)
    api = services["api"]
    assert isinstance(api, dict)
    assert api.get("profiles") == ["api"]
    assert api.get("build") == "."


def test_api_service_has_runtime_hardening_and_no_privilege_escalation() -> None:
    compose = _compose()
    services = compose["services"]
    assert isinstance(services, dict)
    api = services["api"]
    assert isinstance(api, dict)
    assert api.get("security_opt") == ["no-new-privileges:true"]
    assert api.get("cap_drop") == ["ALL"]
    assert api.get("pids_limit") == 256


def test_api_service_passes_database_url_and_waits_for_postgres() -> None:
    """The API receives ADR_DATABASE_URL from compose and never embeds credentials."""
    api = _compose()["services"]["api"]
    assert isinstance(api, dict)
    environment = api.get("environment")
    assert isinstance(environment, dict)
    assert environment.get("ADR_DATABASE_URL") == "${ADR_DATABASE_URL}"
    depends_on = api.get("depends_on")
    assert isinstance(depends_on, dict)
    assert depends_on.get("postgres") == {"condition": "service_healthy"}
    for value in environment.values():
        assert isinstance(value, str)
        assert "postgresql://" not in value and "postgresql+psycopg://" not in value


def test_demo_live_service_passes_database_url_and_waits_for_postgres() -> None:
    """The opt-in live demo API has the same mandatory PostgreSQL wiring as api."""
    services = _compose()["services"]
    assert isinstance(services, dict)
    demo = services.get("api-demo-live")
    assert isinstance(demo, dict)
    environment = demo.get("environment")
    assert isinstance(environment, dict)
    assert environment.get("ADR_DATABASE_URL") == "${ADR_DATABASE_URL}"
    assert demo.get("depends_on") == {"postgres": {"condition": "service_healthy"}}
    for value in environment.values():
        assert isinstance(value, str)
        assert "postgresql://" not in value and "postgresql+psycopg://" not in value


def test_dockerfile_runs_non_root_with_healthcheck() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.13-slim" in dockerfile
    assert "RUN useradd --create-home --uid 10001 appuser" in dockerfile
    assert "USER appuser" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/health" in dockerfile
    assert '"--host", "0.0.0.0"' in dockerfile
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in ignore


def test_runbook_documents_the_actual_topology() -> None:
    runbook = (ROOT / "docs" / "DEPLOYMENT.md").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for service in ("postgres", "redis", "minio", "otel-collector", "neo4j", "api"):
        assert service in runbook
    assert "127.0.0.1" in runbook and "no-new-privileges" in runbook
    assert "DEEP_RESEARCH_CONTROL_TOKEN" in runbook and "ADR_DATABASE_URL" in runbook
    assert "docker compose config" in runbook
    assert "127.0.0.1:${ADR_API_PORT:-8000}:8000" in compose
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "-p 127.0.0.1:8000:8000" in readme
