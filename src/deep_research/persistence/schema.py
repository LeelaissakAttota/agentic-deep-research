"""Canonical SQLAlchemy metadata for the PostgreSQL research schema.

This is the single source of truth for the tables that both the application's
checked-in forward migration (:mod:`deep_research.persistence.migrations`) and
Alembic's baseline revision describe. Alembic autogenerates against this
metadata, so ``alembic check`` must report no drift after ``upgrade head``.

The definitions below mirror the non-destructive DDL in ``migrations.py``
exactly: the same columns, constraints, and the composite ``saved_at DESC,
session_id ASC`` index used by the bounded session listing query.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

metadata = sa.MetaData()

schema_metadata = sa.Table(
    "schema_metadata",
    metadata,
    sa.Column("component", sa.String(64), primary_key=True),
    sa.Column("version", sa.Integer, nullable=False),
)

research_sessions = sa.Table(
    "research_sessions",
    metadata,
    sa.Column("session_id", sa.String(36), primary_key=True),
    sa.Column("request_id", sa.String(36), nullable=False),
    sa.Column("status", sa.String(32), nullable=False),
    sa.Column("schema_version", sa.Integer, nullable=False),
    sa.Column("saved_at", sa.String(40), nullable=False),
    sa.Column("payload", sa.Text, nullable=False),
    sa.Column("tenant_id", sa.String(36), nullable=True),
)

sa.Index(
    "ix_research_sessions_saved_at",
    research_sessions.c.saved_at.desc(),
    research_sessions.c.session_id.asc(),
)
# Created by Alembic 0006 (tenant-scoped lookups); declared here so autogenerate/check sees no drift.
sa.Index("ix_research_sessions_tenant_id", research_sessions.c.tenant_id)


class VectorType(sa.types.UserDefinedType[Any]):
    """pgvector ``vector`` column (no new Python dependency; SQL is emitted verbatim)."""

    cache_ok = True

    def get_col_spec(self, **_: object) -> str:
        return "vector"


# The optional RAG table lives in its own MetaData: the core baseline check must
# stay clean on databases where pgvector is unavailable and revision 0002 is a
# no-op. Revision 0002 is additive and never drops data.
rag_metadata = sa.MetaData()
rag_doc_chunks = sa.Table(
    "adr_rag_doc_chunks",
    rag_metadata,
    sa.Column("chunk_id", sa.String(64), nullable=False),
    sa.Column("tenant_id", sa.String(36), nullable=True),
    sa.Column("session_id", sa.String(64), nullable=False),
    sa.Column("run_id", sa.String(64), nullable=False),
    sa.Column("model", sa.String(200), nullable=False),
    sa.Column("source_url", sa.Text, nullable=False, default=""),
    sa.Column("kind", sa.String(16), nullable=False, default="report"),
    sa.Column("ord", sa.Integer, nullable=False, default=0),
    sa.Column("title", sa.Text, nullable=False, default=""),
    sa.Column("section", sa.Text, nullable=False, default=""),
    sa.Column("chunk_text", sa.Text, nullable=False),
    sa.Column("citations", sa.Text, nullable=False, default="[]"),
    sa.Column("embedding", VectorType(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.PrimaryKeyConstraint("model", "chunk_id"),
)

sa.Index(
    "ix_adr_rag_doc_chunks_session_created",
    rag_doc_chunks.c.session_id,
    rag_doc_chunks.c.created_at.desc(),
)
# Created by Alembic 0006 (see research_sessions above).
sa.Index("ix_adr_rag_doc_chunks_tenant_id", rag_doc_chunks.c.tenant_id)
# ADR-FV-04 / Alembic 0007: partial expression HNSW index for the canonical
# 256-dimension hashing embeddings. Declared here so Alembic autogenerate/check
# reports no drift. The expression is textual to match the migration DDL.
sa.Index(
    "ix_adr_rag_doc_chunks_embedding_hnsw",
    sa.text("embedding::vector(256)"),
    _table=rag_doc_chunks,  # SQLAlchemy cannot infer a table from a pure text expression
    unique=False,
    postgresql_using="hnsw",
    postgresql_where=sa.text("vector_dims(embedding) = 256"),
)


def _table_name(object_: object, name: str | None) -> str | None:
    # Index and Column objects carry their parent table on `.table`; their own
    # `.name` is an index/column name and must not be used as the table filter.
    table = getattr(object_, "table", None)
    if table is not None:
        return getattr(table, "name", None)
    return name


def include_core_schema(
    object_: object,
    name: str | None,
    type_: str,  # noqa: ANN001 - Alembic callback
    reflected: bool,
    compare_to: object,
) -> bool:
    """Hide the optional pgvector table from core Alembic autogenerate/check.

    Revision 0002 is intentionally a no-op without pgvector, so a strict
    core-vs-DB comparison must not treat that table as drift. Its own
    ``rag_metadata`` is compared explicitly by the pgvector integration test.
    """
    table = _table_name(object_, name)
    if table == rag_doc_chunks.name:
        return False
    if table in ("adr_tenants", "adr_organizations", "adr_users", "adr_memberships", "adr_invitations", "adr_audit_logs", "adr_jobs"):
        return False
    if table in ("adr_hitl_audit", "adr_control_settings"):  # 0006b control-plane tables (raw SQL store)
        return False
    if table == "adr_run_token_usage":  # 0006c token ledger (raw SQL store, tenant RLS)
        return False
    if table == "research_schedules":  # 0009 scheduled research (raw SQL store, tenant RLS)
        return False
    # 0008 assistant / learning / span tables and their compatibility views.
    # Raw SQL plus RLS; not part of the core autogenerate metadata.
    if table in {
        "adr_assistant_chat",
        "adr_assistant_kv",
        "adr_assistant_notes",
        "adr_assistant_reminders",
        "adr_assistant_shares",
        "adr_lessons",
        "adr_tool_stats",
        "adr_learning_runs",
        "adr_identity_versions",
        "adr_spans",
        "chat",
        "kv",
        "notes",
        "reminders",
        "shares",
        "lessons",
        "tool_stats",
        "runs",
        "identity_versions",
        "spans",
    }:
        return False
    return True


def include_rag_schema(
    object_: object,
    name: str | None,
    type_: str,  # noqa: ANN001 - Alembic callback
    reflected: bool,
    compare_to: object,
) -> bool:
    """Keep only the optional pgvector table when comparing ``rag_metadata``."""
    return _table_name(object_, name) == rag_doc_chunks.name
