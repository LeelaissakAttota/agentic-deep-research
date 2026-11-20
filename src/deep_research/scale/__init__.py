"""Optional scale-out backends (queue, Postgres, object storage, tracing, graph).

PostgreSQL is the **mandatory** session backend (`ADR_DATABASE_URL`); every other backend is **off by
default**. With no other ``ADR_*`` variables set, Agentic Deep Research uses local files and in-process runs.
Heavy dependencies for the optional backends are extras.
"""

from deep_research.scale.config import ScaleSettings, backend_status

__all__ = ["ScaleSettings", "backend_status"]
