"""ADR-FV-04: HNSW index for pgvector cosine retrieval on RAG chunks.

The retrieval paths ``rag/pg_store.py`` and ``rag/index.py`` rank chunks with
the pgvector cosine operator ``<=>`` and ``ORDER BY embedding <=> :q LIMIT k``.
Until this revision the only indexes on ``adr_rag_doc_chunks`` were btree
indexes on ``(session_id, created_at DESC)`` and ``tenant_id``, so that query
was always an exact sequential scan with a sort.

The ``embedding`` column is intentionally an *unbounded* ``vector`` because the
table serves several embedding models with different dimensions. pgvector HNSW
requires a fixed dimension, so a direct HNSW index on the column is impossible
(it fails with ``column does not have dimensions``). This revision therefore
adds a partial *expression* HNSW index over ``embedding::vector(256)`` for the
rows whose ``vector_dims(embedding) = 256``. 256 is the deterministic offline
hashing embedder dimension (``ADR_RAG_HASHING_DIM`` default), so the default
RAG path gains an ANN index while every other dimension keeps the existing
exact scan and remains writable.

``PgVectorStore.vector_search`` casts the left operand to ``vector(256)`` only
when the query has that dimension, which is what lets PostgreSQL use this
index; the cosine score is unchanged. Rows of other dimensions are untouched.

Additive and guarded: no-op when pgvector or the RAG table is absent; no
applied migration is rewritten. Reversible: ``downgrade()`` drops only this
optional index (``DROP INDEX IF EXISTS``); no table, column or row is touched.

Revision ID: 0007_hnsw_rag_embedding
Revises: 0006c_run_token_usage
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0007_hnsw_rag_embedding"
down_revision: str | None = "0006c_run_token_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "adr_rag_doc_chunks"
_INDEX = "ix_adr_rag_doc_chunks_embedding_hnsw"
#: Default ADR_RAG_HASHING_DIM. Rows of this dimension only are indexed.
_DIM = 256
# vector_cosine_ops is the opclass for the <=> operator used by both retrieval
# paths. The partial WHERE clause keeps non-256-dimension rows out of the index.
_CREATE_BASE = f"CREATE INDEX IF NOT EXISTS {_INDEX} ON {_TABLE} USING hnsw ((embedding::%s({_DIM})) %s) WHERE %s(embedding) = {_DIM}"


def _available(conn: object) -> bool:
    """True only when the vector extension AND the target table both exist."""
    try:
        row = conn.execute(
            sa.text(  # type: ignore[attr-defined]
                "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') AND to_regclass(:t) IS NOT NULL"
            ),
            {"t": _TABLE},
        ).first()
        return bool(row and row[0])
    except Exception:  # noqa: BLE001 - missing extension/table disables the ANN optimization, never the app
        return False


def _qualified_vector(conn: object) -> str | None:
    """Schema-qualified pgvector type (the extension may live outside public)."""
    row = conn.execute(
        sa.text(  # type: ignore[attr-defined]
            "SELECT quote_ident(n.nspname) || '.vector' FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'"
        )
    ).first()
    return str(row[0]) if row else None


def _qualified_extension_object(conn: object, name: str, fallback: str) -> str:
    """Schema-qualified pgvector function/opclass (extension may live outside public)."""
    row = conn.execute(
        sa.text(  # type: ignore[attr-defined]
            f"SELECT quote_ident(n.nspname) || '.{name}' FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'"
        )
    ).first()
    return str(row[0]) if row else fallback


def upgrade() -> None:
    if context.is_offline_mode():
        # Guarded DO block: safe SQL on servers without pgvector or without the
        # RAG table (it simply creates nothing). Type, opclass and function are
        # resolved at apply time from the extension's actual schema.
        op.execute(
            "DO $hnsw$ DECLARE vt text; oc text; df text; BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') "
            f"AND to_regclass('{_TABLE}') IS NOT NULL THEN "
            "SELECT quote_ident(n.nspname) || '.vector', "
            "quote_ident(n.nspname) || '.vector_cosine_ops', "
            "quote_ident(n.nspname) || '.vector_dims' "
            "INTO vt, oc, df FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = 'vector'; "
            f"EXECUTE format($ddl${_CREATE_BASE}$ddl$, vt, oc, df); "
            "END IF; END $hnsw$"
        )
        return

    if not _available(op.get_bind()):
        return
    conn = op.get_bind()
    vector_type = _qualified_vector(conn)
    if vector_type is None:  # pragma: no cover - _available already checked it
        return
    opclass = _qualified_extension_object(conn, "vector_cosine_ops", "public.vector_cosine_ops")
    dims_fn = _qualified_extension_object(conn, "vector_dims", "public.vector_dims")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {_INDEX} ON {_TABLE} "
        f"USING hnsw ((embedding::{vector_type}({_DIM})) {opclass}) "
        f"WHERE {dims_fn}(embedding) = {_DIM}"
    )


def downgrade() -> None:
    """Drop only the optional ANN index; research data is never touched."""
    if context.is_offline_mode():
        op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
        return
    conn = op.get_bind()
    try:
        present = bool(conn.execute(sa.text("SELECT to_regclass(:i) IS NOT NULL"), {"i": _INDEX}).scalar())
    except Exception:  # noqa: BLE001 - an unreadable catalog means there is nothing safe to drop
        return
    if present:
        op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
