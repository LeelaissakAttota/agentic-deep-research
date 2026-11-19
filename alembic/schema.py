"""SQLAlchemy metadata for the P1 baseline. Alembic revisions are hand-reviewed against this."""

from __future__ import annotations

from sqlalchemy import BigInteger, Column, Double, Identity, Integer, MetaData, String, Table, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP

def _jsonb() -> JSONB:
    """JSONB as Alembic emits it, so autogenerate has nothing to add."""
    return JSONB(astext_type=Text)

metadata = MetaData()

Table(
    "schema_metadata",
    metadata,
    Column("component", String(64), primary_key=True),
    Column("version", Integer, nullable=False),
)

Table(
    "research_sessions",
    metadata,
    Column("session_id", String(36), primary_key=True),
    Column("request_id", String(36), nullable=False),
    Column("status", String(32), nullable=False),
    Column("schema_version", Integer, nullable=False),
    Column("saved_at", TIMESTAMP(timezone=True), nullable=False, index=True),
    Column("payload", _jsonb(), nullable=False),
)

Table(
    "lessons",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("text", Text, nullable=False),
    Column("topic", Text, nullable=False),
    Column("evidence", Text),
    Column("run_id", Text),
    Column("created_at", Double),
    Column("confidence", Double),
    Column("usage_count", Integer, nullable=False, server_default=text("0")),
    Column("enabled", Integer, nullable=False, server_default=text("1")),
    Column("source", Text),
    Column("last_used_at", Double),
)

Table(
    "tool_stats",
    metadata,
    Column("tool", Text, primary_key=True),
    Column("calls", Integer),
    Column("successes", Integer),
    Column("total_ms", Double),
    Column("last_error", Text),
    Column("updated_at", Double),
)

Table(
    "runs",
    metadata,
    Column("run_id", Text, primary_key=True),
    Column("created_at", Double),
    Column("objective_chars", Integer),
    Column("topic", Text),
    Column("score", Double),
    Column("lessons_applied", Integer),
    Column("metrics", _jsonb()),
)

Table(
    "identity_versions",
    metadata,
    Column("version", Text, primary_key=True),
    Column("core_hash", Text, primary_key=True),
    Column("first_seen", Double),
)

Table(
    "chat",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("run_id", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("meta", _jsonb(), nullable=False, server_default=text("'{}'::jsonb")),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

Table(
    "kv",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", _jsonb(), nullable=False),
)

Table(
    "notes",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("run_id", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False),
)

Table(
    "reminders",
    metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("run_id", Text),
    Column("text", Text, nullable=False),
    Column("due", Text, nullable=False),
    Column("done", Integer, nullable=False, server_default=text("0")),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
)

Table(
    "shares",
    metadata,
    Column("id", Text, primary_key=True),
    Column("run_id", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("token_hash", Text, nullable=False),
    Column("html", Text, nullable=False),
    Column("created_at", TIMESTAMP(timezone=True), nullable=False),
    Column("revoked_at", TIMESTAMP(timezone=True)),
    Column("expires_at", TIMESTAMP(timezone=True)),
)

Table(
    "spans",
    metadata,
    Column("run_id", Text, primary_key=True),
    Column("span_id", Text, primary_key=True),
    Column("trace_id", Text),
    Column("parent_id", Text),
    Column("name", Text),
    Column("start_ns", BigInteger),
    Column("end_ns", BigInteger),
    Column("status", Text),
    Column("error", Text),
    Column("attrs", _jsonb()),
)
