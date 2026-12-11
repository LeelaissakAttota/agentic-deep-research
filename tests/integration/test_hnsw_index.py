"""ADR-FV-04: real PostgreSQL evidence that the HNSW index exists and is used.

The RAG table deliberately uses an unbounded ``vector`` column (several models,
several dimensions), so Alembic 0007 adds a partial expression HNSW index at the
canonical 256-dimension hashing embedding size. This module verifies the index
definition, that ``EXPLAIN (ANALYZE, BUFFERS)`` selects it for the cosine query,
that a forced sequential scan does not, and that ANN recall stays complete on a
representative deterministic corpus.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from pg_gate import pg_importorskip, pg_skip

sa = pg_importorskip("sqlalchemy")
pg_importorskip("alembic")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from deep_research.rag.index import _vec_literal  # noqa: E402
from deep_research.rag.pg_store import _COLS, _HNSW_INDEX_DIM, TABLE  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
INDEX = "ix_adr_rag_doc_chunks_embedding_hnsw"
TENANT = "hnsw-tenant"
MODEL = "hnsw-256"


@pytest.fixture()
def hnsw_schema(pg_test_url: str, monkeypatch: pytest.MonkeyPatch):
    """Isolated schema with all migrations (including 0007) applied."""
    schema = "adr_hnsw_" + uuid4().hex
    bootstrap = sa.create_engine(pg_test_url)
    with bootstrap.begin() as conn:
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    bootstrap.dispose()
    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    monkeypatch.setenv("ADR_DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(config, "head")
    try:
        yield url
    finally:
        engine = sa.create_engine(pg_test_url)
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()


def _vector_type(conn: object) -> str:
    row = conn.execute(
        sa.text(  # type: ignore[attr-defined]
            "SELECT quote_ident(n.nspname) || '.vector' FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'"
        )
    ).first()
    if row is None:
        pg_skip("pgvector extension not installed on the test server")
    return str(row[0])


def _seed(conn: object, vector_type: str) -> None:
    """1500 diverse 256-dim rows so ANN recall is meaningful and ANN is worth it."""
    rows = []
    for g in range(1, 1501):
        vector = [float(((g * (i + 1)) % 997) / 997.0) for i in range(_HNSW_INDEX_DIM)]
        rows.append(
            {
                "id": f"chunk-{g}",
                "e": _vec_literal(vector),
                "o": g,
                "m": MODEL,
                "tn": TENANT,
            }
        )
    conn.execute(
        sa.text(
            f"INSERT INTO {TABLE} (chunk_id, session_id, run_id, model, source_url, kind, ord, "
            f"title, section, chunk_text, citations, embedding, tenant_id) "
            f"VALUES (:id, 'hnsw-session', 'hnsw-run', :m, 'https://example.test/x', 'report', :o, "
            f"'t', 's', 'text', '[]', CAST(:e AS {vector_type}), :tn)"
        ),
        rows,
    )
    conn.execute(sa.text(f"ANALYZE {TABLE}"))


def _explain(conn: object, vector_type: str) -> str:
    dims = str(_HNSW_INDEX_DIM)
    ranked = f"embedding::{vector_type}({dims})"
    # pgvector may live outside public (isolated test schemas install it there),
    # so resolve the operator and function from the extension's own schema just
    # as PgVectorStore does in production.
    schema = vector_type.rsplit(".", 1)[0]
    distance = f"OPERATOR({schema}.<=>)"
    dims_fn = f"{schema}.vector_dims"
    sql = (
        f"SELECT {_COLS}, 1 - ({ranked} {distance} CAST(:q AS {vector_type})) AS score "
        f"FROM {TABLE} WHERE model = '{MODEL}' AND {dims_fn}(embedding) = {dims} "
        f"ORDER BY {ranked} {distance} CAST(:q AS {vector_type}) LIMIT 10"
    )
    query = "[" + ",".join(["0.42"] * _HNSW_INDEX_DIM) + "]"
    plan = conn.execute(sa.text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) {sql}"), {"q": query}).all()
    return "\n".join(str(row[0]) for row in plan)


def test_hnsw_index_is_present_and_used(hnsw_schema: str) -> None:
    engine = sa.create_engine(hnsw_schema)
    try:
        with engine.begin() as conn:
            vector_type = _vector_type(conn)
            definition = conn.execute(sa.text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"), {"n": INDEX}).scalar()
            assert definition is not None
            assert "USING hnsw" in str(definition)
            assert "vector_cosine_ops" in str(definition)
            assert f"vector({_HNSW_INDEX_DIM})" in str(definition)
            assert "vector_dims(embedding)" in str(definition)

            conn.execute(sa.text(f"SET LOCAL app.current_tenant = '{TENANT}'"))
            _seed(conn, vector_type)
            ann_plan = _explain(conn, vector_type)
            assert f"Index Scan using {INDEX}" in ann_plan, f"HNSW index not used:\n{ann_plan}"

            # The same query with index scans disabled must fall back to a
            # sequential scan — evidence the index, not the planner's guess,
            # changed the path.
            conn.execute(sa.text("SET LOCAL enable_indexscan = off"))
            seq_plan = _explain(conn, vector_type)
            assert "Seq Scan" in seq_plan
            assert INDEX not in seq_plan
    finally:
        engine.dispose()


def test_ann_recall_matches_exact_search(hnsw_schema: str) -> None:
    engine = sa.create_engine(hnsw_schema)
    try:
        with engine.begin() as conn:
            vector_type = _vector_type(conn)
            conn.execute(sa.text(f"SET LOCAL app.current_tenant = '{TENANT}'"))
            _seed(conn, vector_type)
            # A real stored vector is the query: its own row is the unique
            # nearest neighbour, so recall can be asserted deterministically.
            query_vector = conn.execute(sa.text(f"SELECT embedding::text FROM {TABLE} WHERE chunk_id = 'chunk-1'")).scalar()
            ranked = f"embedding::{vector_type}({_HNSW_INDEX_DIM})"
            schema = vector_type.rsplit(".", 1)[0]
            op = f"OPERATOR({schema}.<=>)"
            dims_fn = f"{schema}.vector_dims"
            sql = (
                f"SELECT chunk_id FROM {TABLE} "
                f"WHERE model = '{MODEL}' AND {dims_fn}(embedding) = {_HNSW_INDEX_DIM} "
                f"ORDER BY {ranked} {op} CAST(:q AS {vector_type}) LIMIT 10"
            )
            ann = [r[0] for r in conn.execute(sa.text(sql), {"q": query_vector}).all()]
            conn.execute(sa.text("SET LOCAL enable_indexscan = off"))
            exact = [r[0] for r in conn.execute(sa.text(sql), {"q": query_vector}).all()]
            assert len(ann) == len(exact) == 10
            # g and g+997 produce identical vectors, so several top hits tie
            # exactly and their relative order is arbitrary. Compare set recall
            # (the meaningful ANN metric here), not the tie-broken ordering.
            assert set(ann) == set(exact), f"ANN recall@10 incomplete: ann={ann} exact={exact}"
            assert "chunk-1" in ann and "chunk-1" in exact
    finally:
        engine.dispose()
