"""Shared SQLAlchemy engine for the session repository."""

from __future__ import annotations

import re
from typing import Any

_SCHEMA_NAME = re.compile(r"adr_[a-z0-9_]+")


def session_engine_kwargs(
    url: str,
    connect_args: dict[str, Any],
    *,
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_timeout: float = 30.0,
    schema: str | None = None,
    application_name: str | None = None,
) -> dict[str, Any]:
    """Postgres pool is 5 / 10 / 30 unless the caller overrides it. SQLite is unpooled."""
    engine_connect = dict(connect_args)
    kwargs: dict[str, Any] = {"pool_pre_ping": True, "future": True, "connect_args": engine_connect}
    if url.startswith("postgresql"):
        kwargs["pool_size"] = pool_size
        kwargs["max_overflow"] = max_overflow
        kwargs["pool_timeout"] = pool_timeout
        if schema is not None:
            if not _SCHEMA_NAME.fullmatch(schema):
                raise ValueError("schema name is not allowed")
            engine_connect["options"] = f"-csearch_path={schema}"
        if application_name:
            engine_connect["application_name"] = application_name[:64]
    return kwargs


def create_session_engine(
    url: str,
    connect_args: dict[str, Any],
    *,
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_timeout: float = 30.0,
    schema: str | None = None,
    application_name: str | None = None,
) -> Any:
    """Open an engine. Callers that must redact failures use ``_create_engine`` instead."""
    import sqlalchemy as sa

    return sa.create_engine(
        url,
        **session_engine_kwargs(
            url,
            connect_args,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            schema=schema,
            application_name=application_name,
        ),
    )
