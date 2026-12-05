"""Static checks for the restricted-role Docker demo wiring.

The test never starts a container or connects to a database. It parses
docker-compose.yml and pins the split documented in docs/DEMO.md:

* ``migrate`` runs as the owner/superuser ``adr`` with the owner password.
* ``api-demo`` runs as ``adr_app`` with ``ADR_DB_REQUIRE_RESTRICTED_ROLE=1``.
* No password is hardcoded in the compose file; both URLs use interpolation placeholders.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

_OWNER_URL = re.compile(
    r"postgresql\+psycopg://adr:\$\{ADR_PG_PASSWORD:\?\}@postgres:5432/adr_demo"
)
_APP_URL = re.compile(
    r"postgresql\+psycopg://adr_app:\$\{ADR_APP_PASSWORD:\?\}@postgres:5432/adr_demo"
)


def _compose() -> dict[str, object]:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    services = data.get("services")
    assert isinstance(services, dict)
    return services


def _service(name: str) -> dict[str, object]:
    services = _compose()
    spec = services.get(name)
    assert isinstance(spec, dict), f"missing service: {name}"
    return spec


def _environment(name: str) -> dict[str, str]:
    raw = _service(name).get("environment")
    assert isinstance(raw, dict), f"{name}.environment must be a mapping"
    return {str(key): str(value) for key, value in raw.items()}


def test_runtime_service_uses_adr_app_and_restricted_role_guard() -> None:
    env = _environment("api-demo")
    url = env["ADR_DATABASE_URL"]
    assert _APP_URL.fullmatch(url), url
    assert "ADR_PG_PASSWORD" not in url
    assert env["ADR_DB_REQUIRE_RESTRICTED_ROLE"] == "1"


def test_migration_service_uses_owner_not_adr_app() -> None:
    env = _environment("migrate")
    url = env["ADR_DATABASE_URL"]
    assert _OWNER_URL.fullmatch(url), url
    assert "adr_app" not in url


def test_demo_compose_has_no_hardcoded_passwords() -> None:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    urls = re.findall(r"postgresql(?:\+psycopg)?://\S+", text)
    assert urls, "expected at least one PostgreSQL URL in docker-compose.yml"
    for url in urls:
        # Every URL must carry the secret as an interpolation placeholder, not a literal.
        authority = url.split("@", 1)[0]
        assert "${" in authority, url
    assert "adr-local-dev-only" not in text
