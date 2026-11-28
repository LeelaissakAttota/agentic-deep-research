"""A pgvector chunk index backed by Alembic revision 0002 (no runtime DDL).

The legacy :class:`~deep_research.rag.index.PgVectorIndex` creates its own tables
on first use. This store deliberately does not: the table and its index are
created by ``0002_grounded_rag_chunks``, and when pgvector or that migration is
missing :func:`open_grounded_index` falls back to the local index instead of
crashing. Embeddings are stored with pgvector's ``<=>`` operator.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from deep_research.persistence.schema import rag_doc_chunks
from deep_research.rag.chunking import Chunk
from deep_research.rag.config import RagSettings
from deep_research.rag.index import ChunkIndex, LocalIndex, _vec_literal

TABLE = rag_doc_chunks.name
_COLS = "chunk_id, run_id, session_id, source_url, kind, ord, title, section, chunk_text, citations"


class RagStorageUnavailable(RuntimeError):
    """RAG storage is not usable here; callers fall back to word overlap."""


def _vector_type(conn: Any) -> str | None:
    row = conn.execute(sa.text(
        "SELECT quote_ident(n.nspname) || '.vector' FROM pg_extension e "
        "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'"
    )).first()
    return str(row[0]) if row else None


class PgVectorStore:
    """Chunks in the migration-created pgvector table with exact cosine search."""

    name = "pgvector (migration-backed)"

    def __init__(self, engine: Any, model: str, session_id: str = "") -> None:
        self.engine = engine
        self.model = model
        self.session_id = session_id
        self._type: str | None = None

    @staticmethod
    def available(engine: Any) -> bool:
        """True when the pgvector extension is installed (never creates it)."""
        try:
            with engine.connect() as conn:
                return conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first() is not None
        except Exception:  # noqa: BLE001 - unreachable DB or missing privilege disables RAG
            return False

    @staticmethod
    def table_exists(engine: Any) -> bool:
        """True only when Alembic 0002 has actually created the chunk table."""
        try:
            with engine.connect() as conn:
                return conn.execute(sa.text("SELECT to_regclass(:t)"), {"t": TABLE}).scalar() is not None
        except Exception:  # noqa: BLE001 - unreachable DB disables RAG without a crash
            return False

    def _qualified_vector(self) -> str:
        if self._type is None:
            with self.engine.connect() as conn:
                self._type = _vector_type(conn)
        if not self._type:
            raise RagStorageUnavailable("pgvector extension not available")
        return self._type

    def _schema(self) -> str:
        return self._qualified_vector().rsplit(".", 1)[0]

    def _distance_op(self) -> str:
        return f"OPERATOR({self._schema()}.<=>)"

    def _dims_fn(self) -> str:
        return f"{self._schema()}.vector_dims"

    @staticmethod
    def _chunk(row: Any) -> Chunk:
        m = row._mapping
        return Chunk(
            str(m["chunk_id"]), str(m["run_id"]), str(m["kind"]), int(m["ord"]), str(m["chunk_text"]),
            [int(n) for n in json.loads(m["citations"])], str(m["title"]), str(m["section"]), "", str(m["source_url"]),
        )

    def doc_hash(self, run_id: str) -> str | None:
        # This table stores provenance, not report fingerprints: always re-index.
        return None

    def replace_run(self, run_id: str, chunks: list[Chunk], vectors: list[list[float]], doc_hash: str = "") -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors differ in length")
        session = self.session_id or run_id
        vector_type = self._qualified_vector()
        rows = [{
            "m": self.model, "s": session, "r": run_id, "id": c.chunk_id, "k": c.kind, "o": c.ord,
            "t": c.title, "sec": c.section, "u": c.source_url, "c": json.dumps(list(c.citations)),
            "x": c.text, "e": _vec_literal(v),
        } for c, v in zip(chunks, vectors)]
        with self.engine.begin() as conn:  # one transaction: no half-indexed run is visible
            conn.execute(sa.text(f"DELETE FROM {TABLE} WHERE model = :m AND session_id = :s AND run_id = :r"),
                         {"m": self.model, "s": session, "r": run_id})
            if rows:
                conn.execute(sa.text(
                    f"INSERT INTO {TABLE} (model, session_id, run_id, chunk_id, kind, ord, title, section, "
                    f"source_url, citations, chunk_text, embedding) "
                    f"VALUES (:m, :s, :r, :id, :k, :o, :t, :sec, :u, :c, :x, CAST(:e AS {vector_type}))"
                ), rows)

    def chunks(self, run_id: str | None = None) -> list[Chunk]:
        session = self.session_id or ""
        where = "model = :m"
        params: dict[str, Any] = {"m": self.model}
        if session:
            where += " AND session_id = :s"
            params["s"] = session
        if run_id is not None:
            where += " AND run_id = :r"
            params["r"] = run_id
        with self.engine.connect() as conn:
            rows = conn.execute(sa.text(f"SELECT {_COLS} FROM {TABLE} WHERE {where} ORDER BY run_id, ord"), params).all()
        return [self._chunk(row) for row in rows]

    def count(self) -> int:
        with self.engine.connect() as conn:
            return int(conn.execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE model = :m"),
                                    {"m": self.model}).scalar() or 0)

    def vector_search(self, vector: list[float], k: int, run_id: str | None = None) -> list[tuple[Chunk, float]]:
        if k <= 0 or not vector:
            return []
        vector_type = self._qualified_vector()
        distance = self._distance_op()
        where = f"model = :m AND {self._dims_fn()}(embedding) = :d"
        params: dict[str, Any] = {"m": self.model, "d": len(vector), "e": _vec_literal(vector), "k": int(k)}
        if self.session_id:
            where += " AND session_id = :s"
            params["s"] = self.session_id
        if run_id is not None:
            where += " AND run_id = :r"
            params["r"] = run_id
        sql = (
            f"SELECT {_COLS}, 1 - (embedding {distance} CAST(:e AS {vector_type})) AS score FROM {TABLE} "
            f"WHERE {where} ORDER BY embedding {distance} CAST(:e AS {vector_type}) LIMIT :k"
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sa.text(sql), params).all()
        return [(self._chunk(row), float(row._mapping["score"])) for row in rows]


def open_grounded_index(settings: RagSettings, model: str, *, session_id: str = "",
                        database_url: str | None = None, engine: Any | None = None) -> tuple[ChunkIndex, str]:
    """``(index, reason)``: migration-backed pgvector when usable, else local."""
    local = LocalIndex(Path(settings.index_dir), model)
    if settings.index == "local":
        return local, "ADR_RAG_INDEX=local"
    try:
        if engine is None:
            if database_url is None:
                from deep_research.scale.config import ScaleSettings

                database_url = ScaleSettings().secret("database_url")
            if not database_url:
                return local, "ADR_DATABASE_URL not set"
            if importlib.util.find_spec("sqlalchemy") is None or importlib.util.find_spec("psycopg") is None:
                return local, "postgres extra not installed"
            from deep_research.persistence.sqlalchemy_repository import normalize_database_url

            engine = sa.create_engine(normalize_database_url(database_url), pool_pre_ping=True, future=True)
        if not PgVectorStore.available(engine):
            return local, "pgvector extension not available"
        if not PgVectorStore.table_exists(engine):
            return local, "Alembic 0002 not applied"
        return PgVectorStore(engine, model, session_id), "pgvector (migration-backed)"
    except Exception:  # noqa: BLE001 - never echo the URL or the original exception
        return local, "pgvector storage unavailable"
