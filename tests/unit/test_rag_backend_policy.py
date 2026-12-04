"""Regression tests for A-06: one authoritative, PostgreSQL-first RAG backend policy."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from deep_research.rag.config import RagSettings
from deep_research.rag.index import LocalIndex
from deep_research.rag.pg_store import (
    PgVectorStore,
    RagStorageUnavailable,
    open_grounded_index,
)
from deep_research.rag.service import build_grounded_service, build_service


def _settings(tmp_path: Path, **kw: Any) -> RagSettings:
    kw.setdefault("index", "pgvector")
    kw.setdefault("enabled", True)
    return RagSettings(_env_file=None, index_dir=str(tmp_path / "idx"), **kw)  # type: ignore[call-arg]


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def first(self) -> Any:
        return self.value

    def scalar(self) -> Any:
        return self.value


class _Connection:
    def __init__(self, *, vector: bool, table: bool) -> None:
        self.vector = vector
        self.table = table

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(statement)
        if "FROM pg_extension" in sql:
            return _Result(("public",) if self.vector else None)
        if "to_regclass" in sql:
            return _Result("adr_rag_doc_chunks" if self.table else None)
        raise AssertionError(f"unexpected probe SQL: {sql}")

    def __enter__(self) -> _Connection:
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


class _Engine:
    def __init__(self, *, vector: bool = True, table: bool = True) -> None:
        self.vector = vector
        self.table = table

    def connect(self) -> _Connection:
        return _Connection(vector=self.vector, table=self.table)


class _Embedder:
    name = "probe-embedder"
    dimension = 2

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


def test_pgvector_with_migration_and_extension_available(tmp_path: Path) -> None:
    index, reason = open_grounded_index(
        _settings(tmp_path), "m", engine=_Engine(vector=True, table=True)
    )
    assert isinstance(index, PgVectorStore)
    assert reason == "pgvector (migration-backed)"


def test_pgvector_extension_missing_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(RagStorageUnavailable, match="pgvector extension not available"):
        open_grounded_index(_settings(tmp_path), "m", engine=_Engine(vector=False, table=True))


def test_required_migration_table_missing_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(RagStorageUnavailable, match="Alembic 0002 not applied"):
        open_grounded_index(_settings(tmp_path), "m", engine=_Engine(vector=True, table=False))


def test_pgvector_without_database_url_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deep_research.scale.config.ScaleSettings.secret", lambda self, name: "")
    with pytest.raises(RagStorageUnavailable, match="ADR_DATABASE_URL not set"):
        open_grounded_index(_settings(tmp_path), "m")


def test_pgvector_with_missing_dependency_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "deep_research.scale.config.ScaleSettings.secret",
        lambda self, name: "postgresql://user:pw@example.test/db",
    )
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *args, **kwargs: None if name == "psycopg" else real_find_spec(name, *args, **kwargs),
    )
    with pytest.raises(RagStorageUnavailable, match="postgres extra not installed"):
        open_grounded_index(_settings(tmp_path), "m")


def test_storage_error_does_not_leak_database_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_url = "postgresql://user:topsecret@example.test/db"

    def _broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(secret_url)

    monkeypatch.setattr("deep_research.rag.pg_store.sa.create_engine", _broken)
    monkeypatch.setattr(
        "deep_research.scale.config.ScaleSettings.secret", lambda self, name: secret_url
    )
    with pytest.raises(RagStorageUnavailable) as caught:
        open_grounded_index(_settings(tmp_path), "m")
    assert "topsecret" not in str(caught.value)
    assert "example.test" not in str(caught.value)


def test_auto_mode_local_fallback_is_explicit(tmp_path: Path) -> None:
    index, reason = open_grounded_index(
        _settings(tmp_path, index="auto"), "m", engine=_Engine(vector=False)
    )
    assert isinstance(index, LocalIndex)
    assert "using local index" in reason
    assert "pgvector extension not available" in reason


def test_explicit_local_mode_needs_no_database(tmp_path: Path) -> None:
    index, reason = open_grounded_index(
        _settings(tmp_path, index="local"), "m", engine=_Engine()
    )
    assert isinstance(index, LocalIndex)
    assert reason == "ADR_RAG_INDEX=local"


def test_research_and_report_entry_points_use_the_same_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _Engine(vector=True, table=True)
    monkeypatch.setattr("deep_research.rag.pg_store.sa.create_engine", lambda *a, **kw: engine)
    monkeypatch.setattr(
        "deep_research.scale.config.ScaleSettings.secret",
        lambda self, name: "postgresql://user:pw@example.test/db",
    )
    monkeypatch.setattr("deep_research.rag.service.build_embedder", lambda _settings: _Embedder())

    research = build_service(_settings(tmp_path))
    report = build_grounded_service(_settings(tmp_path), session_id="session-1")

    assert research is not None and report is not None
    assert type(research.index) is PgVectorStore
    assert type(report.index) is PgVectorStore
    assert research.index is not report.index  # separate sessions, same backend class
    assert research.reason == report.reason == "pgvector (migration-backed)"
    assert build_service(_settings(tmp_path, enabled=False)) is None
    assert build_grounded_service(_settings(tmp_path, enabled=False)) is None
