"""PostgreSQL-only session repository factory by default.

There is deliberately no file, SQLite, or automatic in-memory branch. When ``ADR_DATABASE_URL``
is missing the factory raises; it never silently disables persistence or selects another backend.
The opt-in :func:`build_ephemeral_session_repository` is an explicitly named choice for
deterministic offline runs only -- it is never selected implicitly.
"""

from __future__ import annotations

from deep_research.persistence.contracts import ResearchSessionRepository
from deep_research.persistence.sqlalchemy_repository import (
    DatabaseConfigurationError,
    SQLAlchemyResearchRepository,
)


def build_session_repository(database_url: str | None = None) -> ResearchSessionRepository:
    """Build the PostgreSQL repository, failing closed when configuration is missing.

    ``ADR_DATABASE_URL`` (via :class:`ScaleSettings`) is the canonical source.
    """
    if database_url is None:
        from deep_research.scale.config import ScaleSettings

        settings = ScaleSettings()
        database_url = settings.secret("database_url")
        pool_options = {
            "pool_size": settings.db_pool_size,
            "max_overflow": settings.db_max_overflow,
            "pool_timeout": settings.db_pool_timeout_seconds,
            "pool_recycle": settings.db_pool_recycle_seconds,
            "connect_timeout": settings.db_connect_timeout_seconds,
        }
    else:
        pool_options = {}
    if not database_url or not str(database_url).strip():
        raise DatabaseConfigurationError(
            "ADR_DATABASE_URL is required: PostgreSQL is the mandatory persistence backend "
            "and there is no fallback. Set ADR_DATABASE_URL to a PostgreSQL URL.",
            error_code="database_not_configured",
        )
    return SQLAlchemyResearchRepository(str(database_url), **pool_options)  # type: ignore[arg-type]


def build_ephemeral_session_repository(
    *, max_sessions: int = 10_000
) -> ResearchSessionRepository:
    """Build the opt-in in-memory repository (A-12).

    Explicit-by-name only: nothing calls this from ``build_session_repository`` and there
    is no runtime fallback. PostgreSQL stays mandatory unless a caller opts in through
    ``ResearchApplication`` with the named ``ephemeral_session_repository`` setting.
    """
    from deep_research.persistence.ephemeral import EphemeralSessionRepository

    return EphemeralSessionRepository(max_sessions=max_sessions)


def open_repository(target: str) -> ResearchSessionRepository:
    """Open a repository from a PostgreSQL URL (used by the migration CLI)."""
    return build_session_repository(str(target))
