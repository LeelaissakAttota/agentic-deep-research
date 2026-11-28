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
)

sa.Index(
    "ix_research_sessions_saved_at",
    research_sessions.c.saved_at.desc(),
    research_sessions.c.session_id.asc(),
)
