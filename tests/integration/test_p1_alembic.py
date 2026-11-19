"""RT-6.10: the Alembic baseline upgrades, downgrades, and matches metadata."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_EXPECTED = {
    "schema_metadata",
    "research_sessions",
    "lessons",
    "tool_stats",
    "runs",
    "identity_versions",
    "chat",
    "kv",
    "notes",
    "reminders",
    "shares",
    "spans",
}


def _metadata():  # type: ignore[no-untyped-def]
    path = _ROOT / "alembic" / "schema.py"
    spec = importlib.util.spec_from_file_location("adr_pg_schema", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.metadata


def test_alembic_upgrade_downgrade_idempotent(pg_schema: dict[str, object]) -> None:
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import inspect, text
    from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP

    engine = pg_schema["engine"]
    schema = str(pg_schema["schema"])
    cfg = pg_schema["config"]

    def tables() -> set[str]:
        return set(inspect(engine).get_table_names(schema=schema))

    assert _EXPECTED <= tables()
    insp = inspect(engine)
    sessions = {col["name"]: col for col in insp.get_columns("research_sessions", schema=schema)}
    assert isinstance(sessions["payload"]["type"], JSONB)
    saved_at = sessions["saved_at"]["type"]
    assert isinstance(saved_at, TIMESTAMP) and saved_at.timezone is True
    runs = {col["name"]: col for col in insp.get_columns("runs", schema=schema)}
    assert isinstance(runs["metrics"]["type"], JSONB)
    chat = {col["name"]: col for col in insp.get_columns("chat", schema=schema)}
    assert isinstance(chat["meta"]["type"], JSONB)
    assert chat["id"].get("identity") is not None
    kv = {col["name"]: col for col in insp.get_columns("kv", schema=schema)}
    assert isinstance(kv["value"]["type"], JSONB)
    shares = {col["name"]: col for col in insp.get_columns("shares", schema=schema)}
    assert "expires_at" in shares
    spans_pk = insp.get_pk_constraint("spans", schema=schema)["constrained_columns"]
    assert spans_pk == ["run_id", "span_id"]
    spans = {col["name"]: col for col in insp.get_columns("spans", schema=schema)}
    assert isinstance(spans["attrs"]["type"], JSONB)

    def diffs() -> list[object]:
        with engine.connect() as conn:  # type: ignore[attr-defined]
            conn.execute(text(f'SET search_path TO "{schema}"'))
            ctx = MigrationContext.configure(
                conn,
                opts={
                    "compare_type": True,
                    "version_table_schema": schema,
                    "include_object": lambda _obj, name, type_, _reflected, _compare_to: not (
                        type_ == "table" and name == "alembic_version"
                    ),
                },
            )
            return list(compare_metadata(ctx, _metadata()))

    with engine.connect() as conn:  # type: ignore[attr-defined]
        conn.execute(text(f'SET search_path TO "{schema}"'))
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "20261119_0001"
        assert conn.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'")).scalar() == "vector"
    assert diffs() == []

    command.downgrade(cfg, "base")  # type: ignore[arg-type]
    assert _EXPECTED.isdisjoint(tables())
    command.upgrade(cfg, "head")  # type: ignore[arg-type]
    assert _EXPECTED <= tables()
    command.upgrade(cfg, "head")  # type: ignore[arg-type]
    assert _EXPECTED <= tables()
    assert diffs() == []
