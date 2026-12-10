"""Runtime auxiliary stores must not issue DDL (DATA-01).

Schema for assistant, learning and span rows lives in Alembic revision
``0008_aux_tenant_scope``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SOURCES = (
    "src/deep_research/persistence/pg_store.py",
    "src/deep_research/assistant/store.py",
    "src/deep_research/learning/lessons.py",
    "src/deep_research/scale/spanstore.py",
)
_BANNED = ("CREATE TABLE", "CREATE SCHEMA", "ALTER TABLE", "DROP TABLE", "DROP SCHEMA")


def test_aux_stores_do_not_issue_ddl() -> None:
    for rel in _SOURCES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for banned in _BANNED:
            assert banned not in text, f"{rel} contains {banned}"


def test_legacy_tenant_sentinel_matches_migration() -> None:
    from deep_research.persistence.pg_store import LEGACY_TENANT_ID

    migration = (ROOT / "alembic/versions/0008_aux_tenant_scope.py").read_text(encoding="utf-8")
    assert LEGACY_TENANT_ID == "legacy"
    assert 'LEGACY_TENANT_ID = "legacy"' in migration
