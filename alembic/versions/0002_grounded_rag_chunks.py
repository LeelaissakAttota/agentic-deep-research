"""Grounded RAG chunks: additive pgvector store with guarded extension creation.

When pgvector is not installed (or cannot be created), this migration is a no-op
and the application reports RAG as disabled. It never drops or rewrites data and
``downgrade()`` is intentionally empty, like the baseline.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0002_grounded_rag_chunks"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "adr_rag_doc_chunks"
_CREATE_TEMPLATE = (
    f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
    f"chunk_id VARCHAR(64) NOT NULL, "
    "session_id VARCHAR(64) NOT NULL, "
    "run_id VARCHAR(64) NOT NULL, "
    "model VARCHAR(200) NOT NULL, "
    "source_url TEXT NOT NULL, "
    "kind VARCHAR(16) NOT NULL, "
    "ord INTEGER NOT NULL, "
    "title TEXT NOT NULL, "
    "section TEXT NOT NULL, "
    "chunk_text TEXT NOT NULL, "
    "citations TEXT NOT NULL, "
    "embedding {vector_type} NOT NULL, "
    "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (model, chunk_id))"
)
_INDEX = f"CREATE INDEX IF NOT EXISTS ix_{_TABLE}_session_created ON {_TABLE} (session_id, created_at DESC)"


def _vector_available(conn: object) -> bool:
    """True only when the pgvector extension is present or can be created here."""
    try:
        if conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first() is not None:  # type: ignore[attr-defined]
            return True
        with conn.begin_nested():  # type: ignore[attr-defined]
            conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))  # type: ignore[attr-defined]
        return conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first() is not None  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - a missing extension/privilege disables RAG, never the app
        return False


def upgrade() -> None:
    if context.is_offline_mode():
        # One guarded DO block: the generated SQL is safe to apply to a database
        # with no pgvector extension (it simply creates nothing).
        op.execute(
            "DO $rag$ DECLARE vt text; BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'vector') THEN "
            "CREATE EXTENSION IF NOT EXISTS vector; "
            "SELECT quote_ident(n.nspname) || '.vector' INTO vt FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'; "
            f"EXECUTE format($ddl${_CREATE_TEMPLATE.replace('{vector_type}', '%s')}$ddl$, vt); "
            f"EXECUTE $ddl${_INDEX}$ddl$; "
            "END IF; END $rag$"
        )
        return

    conn = op.get_bind()
    if not _vector_available(conn):
        return
    row = conn.execute(
        sa.text(
            "SELECT quote_ident(n.nspname) || '.vector' FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'"
        )
    ).first()
    if row is None:  # pragma: no cover - _vector_available already checked it
        return
    op.execute(_CREATE_TEMPLATE.format(vector_type=row[0]))
    op.execute(_INDEX)


def downgrade() -> None:
    """Additive-only policy: never drop the table, index, extension or any row."""
    pass
