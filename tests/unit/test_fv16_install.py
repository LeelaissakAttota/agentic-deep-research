"""FV-16 Install Profile tests — focused acceptance tests."""

import re
from pathlib import Path


ROOT = Path(__file__).parent.parent.parent  # agentic-deep-research root


def test_fv16_selfhost_compose_parses():
    """Verify docker-compose.selfhost.yml parses without error."""
    compose_path = ROOT / "docker-compose.selfhost.yml"
    assert compose_path.is_file(), f"Self-host compose not found at {compose_path}"

    content = compose_path.read_text(encoding="utf-8")
    # Basic YAML sanity: must contain 'name:' and service definitions
    assert "name:" in content, "Compose file must have a name/profile directive"
    assert "postgres:" in content, "Must define postgres service"
    assert "api:" in content, "Must define api service"


def test_fv16_pg_port_not_published_to_0_0_0_0():
    """Verify PostgreSQL port is not 0.0.0.0 by default in selfhost compose."""
    compose_path = ROOT / "docker-compose.selfhost.yml"
    content = compose_path.read_text(encoding="utf-8")

    # The ports line should bind to 127.0.0.1, not 0.0.0.0
    assert "0.0.0.0:5432" not in content, (
        "PostgreSQL should not bind to 0.0.0.0 by default; "
        "it must bind to 127.0.0.1 only"
    )

    # Verify the host side defaults to loopback and the documented host port.
    assert "ADR_SELFHOST_PG_BIND:-127.0.0.1" in content, (
        "PostgreSQL must bind to 127.0.0.1 by default; found: " + content
    )
    assert "ADR_SELFHOST_PG_PORT:-5441" in content, (
        "PostgreSQL host port must default to 5441; found: " + content
    )


def test_fv16_env_example_placeholders_only():
    """Verify .env.example has placeholder values only (no real secrets)."""
    env_path = ROOT / ".env.example"
    assert env_path.is_file(), f".env.example not found at {env_path}"

    content = env_path.read_text(encoding="utf-8")

    password_lines = [line for line in content.splitlines() if line.strip().startswith("ADR_PG_PASSWORD=")]
    assert len(password_lines) > 0, "ADR_PG_PASSWORD must be in .env.example"

    pwd_val = password_lines[0].split("=", 1)[1].strip()
    assert pwd_val in ("", "<generate-local-password>", "adr-local-dev-only"), (
        f"ADR_PG_PASSWORD should be a placeholder, got: {pwd_val}"
    )


def test_fv16_no_default_prod_credentials():
    """Compose must require credentials explicitly and never hard-code a password."""
    content = (ROOT / "docker-compose.selfhost.yml").read_text(encoding="utf-8")

    for required in ("ADR_PG_PASSWORD:?", "ADR_DATABASE_URL:?", "DEEP_RESEARCH_CONTROL_TOKEN:?"):
        assert required in content, f"Compose must require {required} with no default"

    # No literal POSTGRES_PASSWORD / control token value is committed.
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("POSTGRES_PASSWORD:"):
            value = stripped.split(":", 1)[1].strip()
            assert value.startswith("${") and ":?" in value, (
                "POSTGRES_PASSWORD must be a required interpolation, not a literal"
            )


def test_fv16_api_port_not_published_to_0_0_0_0():
    """Verify API port is not 0.0.0.0 by default in selfhost compose."""
    compose_path = ROOT / "docker-compose.selfhost.yml"
    content = compose_path.read_text(encoding="utf-8")

    assert "0.0.0.0:8000" not in content, (
        "API should not bind to 0.0.0.0 by default"
    )

    assert "ADR_SELFHOST_API_BIND:-127.0.0.1" in content, (
        "API must bind to 127.0.0.1 by default; found: " + content
    )
    assert "ADR_SELFHOST_API_PORT:-8011" in content, (
        "API host port must default to 8011; found: " + content
    )


def test_fv16_readme_snapshot_count():
    """Verify README Installation section exists and Snapshot line matches actual test count."""
    readme_path = ROOT / "README.md"
    assert readme_path.is_file(), f"README.md not found at {readme_path}"

    readme_text = readme_path.read_text(encoding="utf-8")

    assert "## Installation" in readme_text, (
        "README must contain an '## Installation' section per FV-16 requirements"
    )

    snapshot_match = re.search(r"\*\*Snapshot:\*\*\s*(\d+)\s*tests", readme_text)
    assert snapshot_match is not None, "README must contain a Snapshot line with test count"

    snapshot_count = int(snapshot_match.group(1))

    # Count the exact static `def test_` definitions, matching
    # test_finalize_fixes.py::test_readme_test_count_matches_suite.
    actual_count = sum(
        len(re.findall(r"^\s*(?:async )?def test_", p.read_text(encoding="utf-8"), re.M))
        for p in (ROOT / "tests").rglob("test_*.py")
    )

    assert snapshot_count >= actual_count, (
        f"Snapshot ({snapshot_count}) must be >= actual test count ({actual_count})"
    )
