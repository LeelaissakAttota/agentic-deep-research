"""PostgreSQL storage for assistant features (chat history, profile, notes, reminders, shares).

The legacy path argument is a stable logical store key. Rows are tenant-scoped
(and stamped with the caller's user when a tenant context is present). The
tables and views are created by Alembic, not by this module. No local database
file is created, read, modified or deleted.

No secrets are stored: share links keep only a SHA-256 hash of their token.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from deep_research.persistence.pg_store import (
    ASSISTANT_KV,
    StoreConnection,
    assert_store_ready,
    store_connection,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_db_path(memory_dir: str | os.PathLike[str] | None = None) -> Path:
    """Legacy interface: ``DEEP_RESEARCH_ASSISTANT_DB`` or ``<memory_dir>/assistant.db``.

    The value is now a logical store identifier only (no file is used).
    """
    override = os.environ.get("DEEP_RESEARCH_ASSISTANT_DB")
    if override:
        return Path(override)
    return Path(memory_dir or "data") / "assistant.db"


class AssistantStore:
    """Thread-safe assistant store backed by PostgreSQL with a connection per operation."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        assert_store_ready("assistant", self.path, "chat")

    def connect(self) -> AbstractContextManager[StoreConnection]:
        return store_connection("assistant", self.path)

    # ----- chat --------------------------------------------------------------------------
    def add_chat(self, run_id: str, role: str, text: str, meta: dict[str, Any] | None = None) -> int:
        if role not in ("user", "assistant"):
            raise ValueError("role must be user or assistant")
        with self.connect() as db:
            cur = db.execute(
                "INSERT INTO chat (run_id, role, text, meta, created_at) VALUES (?, ?, ?, ?, ?) RETURNING id",
                (run_id, role, text, json.dumps(meta or {}), now_iso()),
            )
            row = cur.fetchone()
            assert row is not None  # INSERT ... RETURNING always yields one row
            return int(row[0])

    def chat_history(self, run_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM chat WHERE run_id = ? ORDER BY id DESC LIMIT ?", (run_id, limit)).fetchall()
        return [{**dict(r), "meta": json.loads(r["meta"])} for r in reversed(rows)]

    # ----- key/value (profile) -----------------------------------------------------------
    def get_json(self, key: str) -> Any:
        with self.connect() as db:
            row = db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None

    def put_json(self, key: str, value: Any) -> None:
        with self.connect() as db:
            db.execute(
                f"INSERT INTO {ASSISTANT_KV} (key, value) VALUES (?, ?) "
                "ON CONFLICT (tenant_id, store_key, key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )
