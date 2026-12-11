"""Step 4: KG retrieval stays inside the tenant's pgvector pool (real PostgreSQL + pgvector)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

sa = pytest.importorskip("sqlalchemy")

from deep_research.memory.embeddings import HashingEmbedder  # noqa: E402
from deep_research.rag.chunking import Chunk  # noqa: E402
from deep_research.rag.config import RagSettings  # noqa: E402
from deep_research.rag.pg_store import PgVectorStore  # noqa: E402
from deep_research.rag.service import RagService  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _migrate(pg_test_url: str, schema: str) -> None:
    from alembic import command
    from alembic.config import Config

    separator = "&" if "?" in pg_test_url else "?"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    prev = os.environ.get("ADR_DATABASE_URL")
    os.environ["ADR_DATABASE_URL"] = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ADR_DATABASE_URL", None)
        else:
            os.environ["ADR_DATABASE_URL"] = prev


def _chunk(cid: str, text: str) -> Chunk:
    return Chunk(chunk_id=cid, run_id=f"run-{cid}", kind="source", ord=0, text=text, citations=[1])


def test_kg_search_never_returns_another_tenants_chunk(pg_schema, pg_test_url: str) -> None:
    engine, schema = pg_schema
    _migrate(pg_test_url, schema)
    if not PgVectorStore.available(engine) or not PgVectorStore.table_exists(engine):
        pytest.skip("pgvector not available in this test database")
    emb = HashingEmbedder(64)
    settings = RagSettings(
        _env_file=None,
        enabled=True,
        embeddings="hashing",
        hashing_dim=64,  # type: ignore[call-arg]
        index="pgvector",
        kg=True,
        top_k=10,
    )
    store_a = PgVectorStore(engine, emb.name, "s", tenant_id="tenant-a")
    store_b = PgVectorStore(engine, emb.name, "s", tenant_id="tenant-b")
    a_chunks = [_chunk("a1", "Helios Labs develops the Aurora Cell."), _chunk("a2", "Aurora Cell is built in Norvik.")]
    b_chunks = [_chunk("b1", "Helios Labs secretly licenses the Zephyr Plant design to Aurora Cell rivals.")]
    store_a.replace_run("run-a", a_chunks, emb.embed([c.text for c in a_chunks]), doc_hash="a")
    store_b.replace_run("run-b", b_chunks, emb.embed([c.text for c in b_chunks]), doc_hash="b")

    hits = RagService(settings, emb, store_a).search("Helios Labs Zephyr Plant")
    ids = {h.chunk.chunk_id for h in hits}
    assert ids and ids <= {"a1", "a2"}
    assert "Zephyr" not in " ".join(h.chunk.text for h in hits)
    assert {h.chunk.chunk_id for h in RagService(settings, emb, store_b).search("Helios Labs")} == {"b1"}
