"""Session rules live in their own module; the SQLAlchemy adapter does not import SQLite."""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from types import ModuleType

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_ADAPTER = _ROOT / "src" / "deep_research" / "persistence" / "sqlalchemy_repository.py"


def test_sqlalchemy_adapter_does_not_import_sqlite_repository() -> None:
    source = _ADAPTER.read_text(encoding="utf-8")
    assert "sqlite_repository" not in source
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert "sqlite_repository" not in (node.module or "")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert "sqlite_repository" not in alias.name

    import deep_research.persistence.sqlalchemy_repository as adapter

    # Package __init__ may still load the SQLite adapter. This module must not.
    assert "sqlite_repository" not in adapter.__dict__
    assert not any(
        isinstance(value, ModuleType) and value.__name__.endswith("sqlite_repository")
        for value in adapter.__dict__.values()
    )
    sqlite_mod = sys.modules.get("deep_research.persistence.sqlite_repository")
    if sqlite_mod is not None:
        assert sqlite_mod not in adapter.__dict__.values()


def test_sqlite_wrapper_delegates_to_session_rules() -> None:
    from deep_research.persistence.contracts import PersistenceConflictError
    from deep_research.persistence.session_rules import (
        deserialize,
        ensure_history_is_immutable,
        serialize,
    )
    from deep_research.persistence.sqlite_repository import SQLiteResearchRepository
    from tests.unit.test_research_intelligence import make_snapshot

    snapshot = make_snapshot()
    payload = serialize(snapshot)
    assert SQLiteResearchRepository._serialize(snapshot) == payload
    assert deserialize(payload) == snapshot
    assert SQLiteResearchRepository._deserialize(payload) == snapshot
    changed = snapshot.model_copy(deep=True)
    changed.evidence[0].content = "rewritten"
    with pytest.raises(PersistenceConflictError, match="historical evidence"):
        ensure_history_is_immutable(snapshot, changed)
    with pytest.raises(PersistenceConflictError, match="historical evidence"):
        SQLiteResearchRepository._ensure_history_is_immutable(snapshot, changed)
