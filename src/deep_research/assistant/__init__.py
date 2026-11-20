"""Assistant features on top of finished reports: follow-up chat, profile, notes, reminders, sharing.

Everything is stored in PostgreSQL (same ``ADR_DATABASE_URL`` as research sessions), in a
schema derived from the logical id ``<memory_dir>/assistant.db`` (override with
``DEEP_RESEARCH_ASSISTANT_DB``). No local database file is created.
"""

from deep_research.assistant.store import AssistantStore, default_db_path

__all__ = ["AssistantStore", "default_db_path"]
