"""Serialize, deserialize, and immutable-history rules for one session snapshot.

Both persistence adapters call these functions. They do not open a database.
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


def deserialize(payload: str) -> ResearchSessionSnapshot:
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


def serialize(snapshot: ResearchSessionSnapshot) -> str:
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
