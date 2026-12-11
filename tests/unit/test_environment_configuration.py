"""P7-03: environment template completeness and secret-safety checks."""

from __future__ import annotations

import re
from pathlib import Path

from deep_research.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_env_example_documents_all_api_settings() -> None:
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    fields = (
        "api_host",
        "api_port",
        "api_max_body_bytes",
        "api_max_concurrent_research",
        "api_rate_limit_per_client",
        "api_rate_limit_window_seconds",
    )
    for field in fields:
        assert f"DEEP_RESEARCH_{field.upper()}=" in template, field


def test_env_example_contains_no_real_secret_values() -> None:
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    secret_suffix = re.compile(r"(API_KEY|ACCESS_KEY|PASSWORD|SECRET|_TOKEN)$", re.I)
    # Owner-approved local-dev placeholders for `docker compose up`. They are
    # public by design and must never be used in a deployment.
    dev_defaults = {
        "ADR_PG_PASSWORD": "adr-local-dev-only",
        "ADR_MINIO_PASSWORD": "adr-local-dev-only",
        "ADR_NEO4J_PASSWORD": "adr-local-dev-only",
    }
    for line in template.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key in dev_defaults:
            assert value.strip().split("#")[0].strip() == dev_defaults[key], key
            continue
        if secret_suffix.search(key):
            assert not value.strip(), f"secret-like key has a value: {key}"


def test_rate_limit_defaults_from_settings() -> None:
    settings = Settings()
    assert settings.api_rate_limit_per_client == 0
    assert settings.api_rate_limit_window_seconds == 60.0
