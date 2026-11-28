"""Alembic environment: PostgreSQL only, URL resolved from ADR_DATABASE_URL at runtime.

No URL, host, user or password is stored in alembic.ini or in this module. The
same URL validation used by the application is reused here, so Alembic can
never silently target a non-PostgreSQL backend.
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

import sqlalchemy as sa
from alembic import context
from sqlalchemy import pool

# Import the project from this worktree regardless of the caller's working directory.
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

from deep_research.persistence.schema import include_core_schema  # noqa: E402
from deep_research.persistence.schema import metadata as target_metadata  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import (  # noqa: E402
    normalize_database_url,
    userinfo_needs_encoding,
)

config = context.config

if config.config_file_name is not None:
    # Do not disable loggers already configured by the application/test suite.
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def _database_url() -> str:
    """Return the validated PostgreSQL URL from the environment, never logged."""
    raw = os.environ.get("ADR_DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError("ADR_DATABASE_URL is required for Alembic migrations (PostgreSQL only)")
    try:
        url = normalize_database_url(raw)
    except Exception:
        # Doctrine: never chain or echo the original exception, it may carry the URL.
        raise RuntimeError("ADR_DATABASE_URL must be a PostgreSQL URL for Alembic migrations") from None
    if userinfo_needs_encoding(url):
        raise RuntimeError("ADR_DATABASE_URL userinfo contains unencoded characters; percent-encode the password")
    return url


def run_migrations_offline() -> None:
    """Emit SQL without connecting (also requires the environment variable)."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        include_object=include_core_schema,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against the PostgreSQL database named by ADR_DATABASE_URL."""
    engine = sa.create_engine(_database_url(), poolclass=pool.NullPool, future=True)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                include_object=include_core_schema,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
