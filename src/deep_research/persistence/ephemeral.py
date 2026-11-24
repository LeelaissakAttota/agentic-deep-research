"""Explicitly opt-in, in-memory session repository for deterministic offline runs (A-12).

This backend is NEVER selected automatically. PostgreSQL remains the mandatory default;
callers must ask for :class:`EphemeralSessionRepository` by name (via the
``ephemeral_session_repository`` setting wired through ``ResearchApplication``). There is
no silent fallback: a live/agentic run that requests it is rejected.

Storage is process-local and intentionally non-durable. It reuses the same validation,
secret-rejection and immutable-history rules as the PostgreSQL adapter so behaviour is
identical for the duration of an offline run.
"""

from __future__ import annotations

import threading
from uuid import UUID

from deep_research.persistence.contracts import (
    PersistenceNotFoundError,
    ResearchSessionRepository,
    ResearchSessionSnapshot,
)
from deep_research.persistence.rules import (
    deserialize_snapshot,
    ensure_history_is_immutable,
    serialize_snapshot,
)

DEFAULT_MAX_SESSIONS = 10_000


class EphemeralSessionRepository:
    """Bounded, thread-safe in-memory implementation of ``ResearchSessionRepository``.

    Snapshots are stored as canonical JSON (the same representation PostgreSQL uses),
    which deep-copies them on write/read and re-applies schema/secret validation.
    """

    def __init__(self, *, max_sessions: int = DEFAULT_MAX_SESSIONS) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be at least 1")
        self.max_sessions = max_sessions
        self._payloads: dict[str, str] = {}
        self._tokens: dict[str, str] = {}
        self._lock = threading.RLock()

    def initialize(self) -> None:
        """No schema to create; present to satisfy the repository protocol."""
        return None

    def save_session(self, snapshot: ResearchSessionSnapshot) -> None:
        payload = serialize_snapshot(snapshot)
        key = str(snapshot.state.id)
        with self._lock:
            existing = self._payloads.get(key)
            if existing is not None:
                ensure_history_is_immutable(deserialize_snapshot(existing), snapshot)
            self._payloads[key] = payload
            self._tokens[key] = snapshot.saved_at.isoformat()
            # Keep the offline run bounded even when many sessions are submitted.
            while len(self._payloads) > self.max_sessions:
                oldest = next(iter(self._payloads))
                del self._payloads[oldest]
                self._tokens.pop(oldest, None)

    def load_session(self, session_id: UUID) -> ResearchSessionSnapshot:
        with self._lock:
            payload = self._payloads.get(str(session_id))
        if payload is None:
            raise PersistenceNotFoundError(
                f"Research session not found: {session_id}", error_code="session_not_found"
            )
        return deserialize_snapshot(payload)

    def session_saved_at(self, session_id: UUID) -> str | None:
        """Cheap change token for the read cache, mirroring the PostgreSQL adapter."""
        with self._lock:
            return self._tokens.get(str(session_id))

    def list_sessions(self, limit: int = 100) -> list[ResearchSessionSnapshot]:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        with self._lock:
            snapshots = [deserialize_snapshot(p) for p in self._payloads.values()]
        # Newest first; deterministic session-id tie-break (same order as PostgreSQL).
        snapshots.sort(key=lambda item: str(item.state.id))
        snapshots.sort(key=lambda item: item.saved_at, reverse=True)
        return snapshots[:limit]

    def delete_session(self, session_id: UUID) -> bool:
        key = str(session_id)
        with self._lock:
            existed = self._payloads.pop(key, None) is not None
            self._tokens.pop(key, None)
            return existed

    def clear(self) -> None:
        """Drop all sessions (useful for deterministic offline test fixtures)."""
        with self._lock:
            self._payloads.clear()
            self._tokens.clear()


# Runtime-checkable protocol compliance (caught at import time, not mid-run).
_: ResearchSessionRepository = EphemeralSessionRepository()
