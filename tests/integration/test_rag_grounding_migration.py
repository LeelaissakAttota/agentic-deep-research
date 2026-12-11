"""Alembic 0002 must add the grounded-RAG chunk table additively and cleanly."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from pg_gate import pg_importorskip, pg_skip

sa = pg_importorskip("sqlalchemy")
pg_importorskip("alembic")

from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402

from deep_research.persistence.schema import include_rag_schema  # noqa: E402
from deep_research.persistence.schema import rag_metadata as optional_metadata  # noqa: E402
from deep_research.rag.pg_store import PgVectorStore  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TABLE = "adr_rag_doc_chunks"


@pytest.fixture
def rag_schema(pg_test_url: str, monkeypatch: pytest.MonkeyPatch):
    schema = "adr_rag_mig_" + uuid4().hex
    bootstrap = sa.create_engine(pg_test_url)
    try:
        with bootstrap.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    finally:
        bootstrap.dispose()
    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    monkeypatch.setenv("ADR_DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    try:
        yield url, config
    finally:
        cleanup = sa.create_engine(pg_test_url)
        try:
            with cleanup.begin() as conn:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            cleanup.dispose()


def _require_pgvector(url: str) -> None:
    engine = sa.create_engine(url)
    try:
        if not PgVectorStore.available(engine):
            # In required CI (ADR_REQUIRE_PG=1) this is a failure with a clear
            # diagnostic, never a silent skip of the positive path.
            pg_skip("pgvector extension not installed on the test server")
    finally:
        engine.dispose()


def test_0002_upgrade_adds_grounded_chunk_table_with_provenance(rag_schema) -> None:
    url, config = rag_schema
    command.upgrade(config, "head")
    _require_pgvector(url)

    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tables = set(sa.inspect(conn).get_table_names())
            assert TABLE in tables
            columns = {col["name"] for col in sa.inspect(conn).get_columns(TABLE)}
            assert {"session_id", "source_url", "chunk_text", "embedding", "created_at", "citations"} <= columns
            indexes = {ix["name"] for ix in sa.inspect(conn).get_indexes(TABLE)}
            assert any("session" in name for name in indexes)
            pk = set(sa.inspect(conn).get_pk_constraint(TABLE)["constrained_columns"])
            assert pk == {"model", "chunk_id"}
            context = MigrationContext.configure(conn, opts={"include_object": include_rag_schema})
            diffs = compare_metadata(context, optional_metadata)
            assert diffs == [], diffs
    finally:
        engine.dispose()


def test_alembic_check_reports_no_drift_after_0002(rag_schema) -> None:
    url, config = rag_schema
    command.upgrade(config, "head")
    _require_pgvector(url)
    command.check(config)


def test_migration_backed_store_preserves_provenance(rag_schema) -> None:
    from deep_research.memory.embeddings import HashingEmbedder
    from deep_research.rag.config import RagSettings
    from deep_research.rag.pg_store import PgVectorStore
    from deep_research.rag.service import RagService

    url, config = rag_schema
    command.upgrade(config, "head")
    _require_pgvector(url)
    engine = sa.create_engine(url)
    try:
        store = PgVectorStore(engine, "hashing-64", session_id="session-1")
        assert PgVectorStore.available(engine) is True
        assert PgVectorStore.table_exists(engine) is True
        rag = RagService(RagSettings(_env_file=None, enabled=True), HashingEmbedder(64), store, "test")  # type: ignore[arg-type]
        report = {
            "content": "## Findings\nHeat pumps keep COP above 2 at -15 C [1]. Federal credits cover 30% [2].",
            "citations": [
                {"number": 1, "url": "https://example.test/one", "title": "One", "excerpt": "COP above 2"},
                {"number": 2, "url": "https://example.test/two", "title": "Two", "excerpt": "credits cover 30%"},
            ],
            "claim_scores": [],
        }
        assert rag.index_report("run-1", report, force=True) > 0
        hits = rag.search("Federal credits", k=3, run_id="run-1")
        assert hits
        assert all(hit.chunk.source_url for hit in hits)
        assert all(hit.chunk.citations for hit in hits)
        assert any(hit.chunk.source_url == "https://example.test/two" for hit in hits)
        assert store.count() == len(store.chunks("run-1"))
    finally:
        engine.dispose()


def test_pgvector_insert_retrieve_and_similarity_ranking(rag_schema) -> None:
    """Real PostgreSQL positive path: migrated table, vector insert, retrieval, cosine ranking."""
    from deep_research.rag.chunking import Chunk

    url, config = rag_schema
    command.upgrade(config, "head")
    _require_pgvector(url)
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            row = conn.execute(sa.text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).first()
        assert row is not None and row[0]
        assert PgVectorStore.table_exists(engine) is True

        store = PgVectorStore(engine, "deterministic-3d", session_id="ci-vector-session")
        first = Chunk(
            chunk_id="vec-a",
            run_id="run-vector",
            kind="report",
            ord=0,
            text="Heat pumps keep COP above two in field trials",
            citations=[1],
            title="A",
            section="Findings",
            source_url="https://example.test/a",
        )
        second = Chunk(
            chunk_id="vec-b",
            run_id="run-vector",
            kind="report",
            ord=1,
            text="Federal credits cover thirty percent of heat pump cost",
            citations=[2],
            title="B",
            section="Findings",
            source_url="https://example.test/b",
        )
        store.replace_run("run-vector", [first, second], [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])

        assert store.count() == 2
        stored = store.chunks("run-vector")
        assert [chunk.chunk_id for chunk in stored] == ["vec-a", "vec-b"]
        assert stored[0].text == first.text
        assert stored[0].source_url == "https://example.test/a"
        assert stored[1].citations == [2]

        hits = store.vector_search([1.0, 0.0, 0.0], k=2, run_id="run-vector")
        assert [chunk.chunk_id for chunk, _ in hits] == ["vec-a", "vec-b"]
        assert hits[0][1] > hits[1][1]
        assert hits[0][1] == pytest.approx(1.0, abs=1e-5)

        other = Chunk(
            chunk_id="vec-other",
            run_id="run-other",
            kind="report",
            ord=0,
            text="An unrelated run",
            citations=[],
            title="O",
            section="Findings",
            source_url="https://example.test/other",
        )
        store.replace_run("run-other", [other], [[0.0, 0.0, 1.0]])
        assert store.count() == 3
        scoped = store.vector_search([0.0, 0.0, 1.0], k=2, run_id="run-vector")
        assert {chunk.chunk_id for chunk, _ in scoped} == {"vec-a", "vec-b"}
        unscoped = store.vector_search([0.0, 0.0, 1.0], k=2)
        assert unscoped[0][0].chunk_id == "vec-other"
        assert unscoped[0][1] == pytest.approx(1.0, abs=1e-5)
    finally:
        engine.dispose()


def test_pgvector_store_isolates_prior_work_by_tenant(rag_schema) -> None:
    """F-02 on real PostgreSQL: tenant-scoped reads and non-null tenant writes."""
    from deep_research.rag.chunking import Chunk

    url, config = rag_schema
    command.upgrade(config, "head")
    _require_pgvector(url)
    engine = sa.create_engine(url)
    try:
        tenant_a = PgVectorStore(engine, "deterministic-3d", session_id="session-a", tenant_id="tenant-a")
        tenant_b = PgVectorStore(engine, "deterministic-3d", session_id="session-b", tenant_id="tenant-b")
        chunk_a = Chunk(
            chunk_id="chunk-a", run_id="run-a", kind="report", ord=0, text="tenant-a prior finding", title="A", section="Findings"
        )
        chunk_b = Chunk(chunk_id="chunk-b", run_id="run-b", kind="report", ord=0, text="tenant-b secret", title="B", section="Findings")
        tenant_a.replace_run("run-a", [chunk_a], [[1.0, 0.0, 0.0]])
        tenant_b.replace_run("run-b", [chunk_b], [[1.0, 0.0, 0.0]])

        # Same-tenant retrieval still works and never returns the other tenant.
        assert [c.chunk_id for c in tenant_a.chunks()] == ["chunk-a"]
        assert [c.chunk_id for c, _ in tenant_a.vector_search([1.0, 0.0, 0.0], k=5)] == ["chunk-a"]
        assert [c.chunk_id for c, _ in tenant_b.vector_search([1.0, 0.0, 0.0], k=5)] == ["chunk-b"]

        # Every auto-index write carries an explicit tenant, never NULL.
        with engine.connect() as conn:
            rows = conn.execute(
                sa.text(f"SELECT tenant_id, count(*) FROM {TABLE} WHERE model = 'deterministic-3d' GROUP BY tenant_id")
            ).all()
        assert dict(rows) == {"tenant-a": 1, "tenant-b": 1}
    finally:
        engine.dispose()


def test_extension_missing_guard_is_a_no_op() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("m0002", ROOT / "alembic/versions/0002_grounded_rag_chunks.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class NoExtension:
        def execute(self, *_args: object, **_kwargs: object) -> object:
            raise RuntimeError("vector extension is not installed")

    assert module._vector_available(NoExtension()) is False
