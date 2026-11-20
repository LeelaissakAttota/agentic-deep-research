"""Provider-independent validation rules for persisted research session aggregates.

Kept separate from any storage adapter so the PostgreSQL repository has no dependency on a
local file backend. All rules are shared by the repository and its callers.
"""

from __future__ import annotations

import json

from pydantic import ValidationError

from deep_research.persistence.contracts import (
    CURRENT_SCHEMA_VERSION,
    PersistenceConflictError,
    PersistenceError,
    PersistenceSchemaError,
    ResearchSessionSnapshot,
    SecretDataError,
)
from deep_research.security import find_sensitive_data_path


def deserialize_snapshot(payload: str) -> ResearchSessionSnapshot:
    """Validate a stored JSON aggregate and reject unsupported schema versions."""
    try:
        snapshot = ResearchSessionSnapshot.model_validate_json(payload)
    except (ValidationError, ValueError) as exc:
        raise PersistenceSchemaError(
            "Stored research session is invalid",
            error_code="invalid_persisted_session",
        ) from exc
    if snapshot.schema_version != CURRENT_SCHEMA_VERSION:
        raise PersistenceSchemaError(
            f"Unsupported snapshot schema version: {snapshot.schema_version}"
        )
    return snapshot


def serialize_snapshot(snapshot: ResearchSessionSnapshot) -> str:
    """Serialize an aggregate to canonical JSON, rejecting secret-like fields."""
    try:
        payload_data = snapshot.model_dump(mode="json")
        sensitive_path = find_sensitive_data_path(payload_data, "snapshot")
        if sensitive_path is not None:
            raise SecretDataError(
                f"Refusing to persist secret-like field at {sensitive_path}",
                error_code="secret_data_rejected",
            )
        return json.dumps(
            payload_data,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except PersistenceError:
        raise
    except (TypeError, ValueError) as exc:
        raise PersistenceError(
            "Research session contains data that cannot be serialized safely",
            error_code="persistence_serialization_failed",
            details={"exception_type": type(exc).__name__},
        ) from exc


def ensure_history_is_immutable(
    existing: ResearchSessionSnapshot,
    replacement: ResearchSessionSnapshot,
) -> None:
    """Refuse any update that removes or mutates previously persisted evidence history."""
    for label, old_items, new_items in (
        ("source", existing.sources, replacement.sources),
        ("evidence", existing.evidence, replacement.evidence),
        ("claim", existing.claims, replacement.claims),
    ):
        new_by_id = {item.id: item for item in new_items}
        for old_item in old_items:
            new_item = new_by_id.get(old_item.id)
            if new_item is None or new_item != old_item:
                raise PersistenceConflictError(
                    f"Refusing to remove or mutate historical {label} {old_item.id}",
                    error_code="immutable_history_conflict",
                )
