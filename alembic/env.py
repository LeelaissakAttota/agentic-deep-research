"""Alembic environment. Reads ADR_DATABASE_URL, or ADR_TEST_DATABASE_URL in tests.

The ini file keeps a placeholder URL. This module never prints the real URL.
"""

from __future__ import annotations

import importlib.util
import os
import re
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool, text

from deep_research.persistence.sqlalchemy_repository import open_database_engine

_SCHEMA_NAME = re.compile(r"adr_[a-z0-9_]+")


def _load_metadata():  # type: ignore[no-untyped-def]
    path = Path(__file__).resolve().parent / "schema.py"
    spec = importlib.util.spec_from_file_location("adr_pg_schema", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("alembic schema metadata is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.metadata


def _normalize(url: str) -> str:
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _database_url() -> str:
    url = os.environ.get("ADR_DATABASE_URL") or os.environ.get("ADR_TEST_DATABASE_URL")
    if not url or not url.strip():
        raise RuntimeError("ADR_DATABASE_URL is required")
    return _normalize(url.strip())


def _schema_name() -> str | None:
    raw = os.environ.get("ADR_ALEMBIC_SCHEMA", "").strip()
    if not raw:
        raw = context.get_x_argument(as_dictionary=True).get("schema", "").strip()
    if not raw:
        return None
    if not _SCHEMA_NAME.fullmatch(raw):
        raise RuntimeError("ADR_ALEMBIC_SCHEMA must match adr_[a-z0-9_]+")
    return raw


config = context.config
if config.config_file_name is not None:
    # Leave the application's loggers alone. The default disables them and
    # breaks later tests in the same process.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = _load_metadata()


def _include_object(obj: object, name: str, type_: str, reflected: bool, compare_to: object) -> bool:
    return not (type_ == "table" and name == "alembic_version")


def run_migrations_offline() -> None:
    url = _database_url()
    schema = _schema_name()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        version_table_schema=schema,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _database_url()
    # ConfigParser treats "%" as interpolation. Escape it; do not log the URL.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    schema = _schema_name()
    connectable = open_database_engine(url, poolclass=pool.NullPool, future=True)
    try:
        with connectable.connect() as connection:
            if schema is not None:
                connection.execute(text(f'SET search_path TO "{schema}"'))
                connection.commit()
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                version_table_schema=schema,
                include_object=_include_object,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
