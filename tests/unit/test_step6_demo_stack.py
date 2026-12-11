"""Step 6: one-command demo wiring, docs hygiene and the Hugging Face env defaults."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def test_demo_profile_migrates_before_the_api_starts() -> None:
    services = _compose()["services"]
    migrate, api = services["migrate"], services["api-demo"]
    assert migrate["profiles"] == ["demo"] and api["profiles"] == ["demo"]
    assert migrate["command"] == ["/app/.venv/bin/alembic", "upgrade", "head"]
    assert migrate["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert api["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert services["postgres"]["environment"]["POSTGRES_DB"] == "adr_demo"
    migrate_url = migrate["environment"]["ADR_DATABASE_URL"]
    api_url = api["environment"]["ADR_DATABASE_URL"]
    assert migrate_url.endswith("@postgres:5432/adr_demo")
    assert "${ADR_PG_PASSWORD:?}" in migrate_url  # owner password placeholder, no stored secret
    assert api_url.endswith("@postgres:5432/adr_demo")
    assert "${ADR_APP_PASSWORD:?}" in api_url
    assert "adr_app" in api_url and "adr_app" not in migrate_url
    for service in (migrate, api):
        assert service["cap_drop"] == ["ALL"] and "no-new-privileges:true" in service["security_opt"]


def test_demo_api_is_offline_loopback_and_runs_hybrid_kg_rag() -> None:
    api = _compose()["services"]["api-demo"]
    env = api["environment"]
    assert env["DEEP_RESEARCH_RESEARCH_MODE"] == "offline"
    assert env["DEEP_RESEARCH_CONTROL_TOKEN"].startswith("${DEEP_RESEARCH_CONTROL_TOKEN:?")  # fail closed if unset
    assert {k: env[k] for k in ("ADR_RAG_ENABLED", "ADR_RAG_RESEARCH_CONTEXT", "ADR_RAG_AUTO_INDEX", "ADR_RAG_KG")} == {
        "ADR_RAG_ENABLED": "true",
        "ADR_RAG_RESEARCH_CONTEXT": "true",
        "ADR_RAG_AUTO_INDEX": "true",
        "ADR_RAG_KG": "true",
    }
    assert env["ADR_RAG_EMBEDDINGS"] == "hashing" and env["ADR_RAG_INDEX"] == "pgvector"
    assert all(str(port).startswith("127.0.0.1:") for port in api["ports"])
    assert not any("KEY" in name and not name.startswith("DEEP_RESEARCH_CONTROL") for name in env)


def test_image_ships_the_alembic_scripts_for_the_migrate_step() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY alembic.ini ./" in dockerfile and "COPY alembic ./alembic" in dockerfile
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert "alembic" not in ignored and "alembic/" not in ignored


def test_readme_has_no_dead_video_link_and_keeps_the_architecture_diagram() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "DASHBOARD_VIDEO_WALKTHROUGH" not in readme and ".mp4" not in readme
    assert "```mermaid" in readme and "Token ledger" in readme
    assert "docker compose --profile demo up --build api-demo" in readme
    for target in re.findall(r"\]\(((?:docs|data)/[^)#]+)\)", readme):
        assert (ROOT / target).exists(), target


def test_env_example_lists_demo_flags_as_names_without_secrets() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in ("ADR_RAG_KG", "ADR_RAG_EMBEDDINGS=hashing", "DEEP_RESEARCH_TOKEN_USAGE_STORE", "DEEP_RESEARCH_HITL_STORE"):
        assert name in text, name
    assert not re.search(r"sk-[A-Za-z0-9]{10,}|ghp_[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{12,}", text)


def test_quiet_hf_defaults_never_override_user_values(monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.memory.embeddings import quiet_hf_defaults

    monkeypatch.delenv("TOKENIZERS_PARALLELISM", raising=False)
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    quiet_hf_defaults()
    assert os.environ["TOKENIZERS_PARALLELISM"] == "false"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "0"  # explicit user choice wins


def test_local_model_loader_applies_the_hf_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    seen: dict[str, str | None] = {}

    class FakeST:
        def __init__(self, name: str) -> None:
            seen["parallelism"] = os.environ.get("TOKENIZERS_PARALLELISM")

        def get_embedding_dimension(self) -> int:
            return 3

    monkeypatch.delenv("TOKENIZERS_PARALLELISM", raising=False)
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=FakeST))
    from deep_research.rag.embedders import LocalSTEmbedder

    assert LocalSTEmbedder("fake-model").dimension == 3
    assert seen["parallelism"] == "false"
