"""Typed persistence failures map to non-retryable 4xx, never blanket 503s."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deep_research.api.error_handlers import install_error_handlers, persistence_error_status
from deep_research.api.research_service import ResearchApplication, ResearchSubmission
from deep_research.core.config import Settings
from deep_research.core.orchestration.master_research_orchestrator import ResumeNotAllowedError
from deep_research.persistence.contracts import (
    PersistenceConflictError,
    PersistenceError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
    SecretDataError,
)

SESSION_ID = "00000000-0000-4000-8000-000000000001"
_SECRET_MARKER = "never-echo-this-value"


@pytest.mark.parametrize(
    "exc,expected_status",
    [
        (PersistenceNotFoundError("missing", error_code="session_not_found"), 404),
        (ResumeNotAllowedError("terminal", error_code="resume_not_allowed"), 409),
        (PersistenceConflictError("conflict", error_code="immutable_history_conflict"), 409),
        (PersistenceSchemaError("schema", error_code="invalid_persisted_session"), 422),
        (SecretDataError("secret", error_code="secret_data_rejected"), 422),
        (
            PersistenceError(
                "duplicate",
                error_code="persistence_write_failed",
                details={"sqlstate": "23505"},
            ),
            409,
        ),
        (PersistenceError("down", error_code="database_unreachable"), 503),
        (PersistenceError("unconfigured", error_code="database_not_configured"), 503),
    ],
)
def test_persistence_error_status_mapping(exc: PersistenceError, expected_status: int) -> None:
    assert persistence_error_status(exc)[0] == expected_status


@pytest.mark.parametrize(
    "exc,expected_status,expected_detail",
    [
        (
            PersistenceNotFoundError(f"session {_SECRET_MARKER}", error_code="session_not_found"),
            404,
            "research session not found",
        ),
        (
            ResumeNotAllowedError(f"terminal {_SECRET_MARKER}", error_code="resume_not_allowed"),
            409,
            "conflict with current research state",
        ),
        (
            PersistenceConflictError(f"conflict {_SECRET_MARKER}", error_code="persistence_conflict"),
            409,
            "conflict with current research state",
        ),
        (
            PersistenceSchemaError(f"schema {_SECRET_MARKER}", error_code="persistence_schema"),
            422,
            "incompatible persisted research data",
        ),
        (
            PersistenceError(
                f"duplicate {_SECRET_MARKER}",
                error_code="persistence_write_failed",
                details={"sqlstate": "23505"},
            ),
            409,
            "conflict with current research state",
        ),
        (
            PersistenceError(f"down {_SECRET_MARKER}", error_code="database_unreachable"),
            503,
            "database unavailable",
        ),
        (
            PersistenceError(f"config {_SECRET_MARKER}", error_code="database_not_configured"),
            503,
            "database not configured",
        ),
    ],
)
def test_api_returns_typed_status_without_echoing_details(
    exc: PersistenceError, expected_status: int, expected_detail: str
) -> None:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise exc

    response = TestClient(app).get("/boom")
    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}
    assert _SECRET_MARKER not in response.text


class _FailingOrchestrator:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.step_gate: Any = None

    async def resume_research(self, _session_id: UUID) -> Any:
        raise self.error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,expected_type,expected_code",
    [
        (
            ResumeNotAllowedError("terminal session cannot be resumed", error_code="resume_not_allowed"),
            ResumeNotAllowedError,
            "resume_not_allowed",
        ),
        (
            PersistenceNotFoundError("missing session", error_code="session_not_found"),
            PersistenceNotFoundError,
            "session_not_found",
        ),
        (
            PersistenceConflictError("conflict", error_code="persistence_conflict"),
            PersistenceConflictError,
            "persistence_conflict",
        ),
        (
            PersistenceSchemaError("schema", error_code="persistence_schema"),
            PersistenceSchemaError,
            "persistence_schema",
        ),
    ],
)
async def test_submit_resume_path_preserves_typed_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
    error: Exception,
    expected_type: type[Exception],
    expected_code: str,
) -> None:
    settings = Settings(_env_file=None, resume_from_checkpoint=True, memory_dir=str(tmp_path))
    application = ResearchApplication(settings, max_sessions=1)
    monkeypatch.setattr(type(application), "learning", property(lambda self: None))
    monkeypatch.setattr(application, "_build_orchestrator", lambda: _FailingOrchestrator(error))
    submission = ResearchSubmission(objective="resume test", resume_session_id=UUID(SESSION_ID))

    with pytest.raises(expected_type) as caught:
        await application.submit(submission)
    assert getattr(caught.value, "error_code", None) == expected_code
