"""Safe API error handlers shared by the research API and the control API.

* 422 responses list field + reason only; the submitted input value is never echoed.
* 4xx are logged with route, method and status; crashes log exception_where.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from deep_research.observability.logging import get_logger
from deep_research.observability.redaction import exception_where
from deep_research.core.orchestration.master_research_orchestrator import ResumeNotAllowedError
from deep_research.persistence.contracts import (
    PersistenceConflictError,
    PersistenceError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
    SecretDataError,
)

logger = get_logger("deep_research.api.errors")

# Client errors must never be retried as outages. Only fixed, credential-free
# details are returned; driver text, URLs and session ids are never echoed.
_NOT_FOUND_CODES = frozenset({"session_not_found", "not_found", "persistence_not_found"})
_CONFLICT_CODES = frozenset({
    "resume_not_allowed",
    "persistence_conflict",
    "immutable_history_conflict",
})
_SCHEMA_CODES = frozenset({
    "persistence_schema",
    "invalid_persisted_session",
    "schema_mismatch",
    "unsupported_schema_version",
})
_SECRET_CODES = frozenset({"secret_data_rejected"})
_DUPLICATE_SQLSTATE = "23505"


def persistence_error_status(exc: PersistenceError) -> tuple[int, str]:
    """Map a normalized persistence failure to a non-leaking HTTP status/detail.

    Missing sessions are 404s, resume/conflict (including a unique-violation
    SQLSTATE) are 409s, and unsupported persisted data is a 422. Only genuine
    connection/configuration failures remain retryable 503s.
    """
    code = str(getattr(exc, "error_code", "") or "")
    details = getattr(exc, "details", None) or {}
    sqlstate = str(details.get("sqlstate", "") or "") if isinstance(details, dict) else ""

    if isinstance(exc, PersistenceNotFoundError) or code in _NOT_FOUND_CODES:
        return 404, "research session not found"
    if isinstance(exc, (ResumeNotAllowedError, PersistenceConflictError)) or code in _CONFLICT_CODES:
        return 409, "conflict with current research state"
    if sqlstate == _DUPLICATE_SQLSTATE:
        return 409, "conflict with current research state"
    if isinstance(exc, PersistenceSchemaError) or code in _SCHEMA_CODES:
        return 422, "incompatible persisted research data"
    if isinstance(exc, SecretDataError) or code in _SECRET_CODES:
        return 422, "persisted data rejected"
    if code == "database_not_configured":
        return 503, "database not configured"
    return 503, "database unavailable"


def _route(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


def safe_validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    return [
        {
            "loc": [str(part) for part in error.get("loc", ())],
            "msg": str(error.get("msg", "invalid")),
            "type": str(error.get("type", "validation_error")),
        }
        for error in exc.errors()
    ]


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = safe_validation_details(exc)
        logger.warning(
            "request_validation_failed",
            route=_route(request),
            method=request.method,
            status_code=422,
            fields=[".".join(d["loc"]) for d in details],
            reasons=[d["type"] for d in details],
        )
        return JSONResponse(status_code=422, content={"detail": details})

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        log = logger.warning if exc.status_code < 500 else logger.error
        log(
            "http_error",
            route=_route(request),
            method=request.method,
            status_code=exc.status_code,
            detail=str(exc.detail),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(PersistenceError)
    async def _persistence(request: Request, exc: PersistenceError) -> JSONResponse:
        # Client-side persistence problems must not be retried as outages.
        # The detail is fixed: driver messages, URLs and session ids are never echoed.
        status_code, detail = persistence_error_status(exc)
        log = logger.warning if status_code < 500 else logger.error
        log(
            "persistence_request_failed",
            route=_route(request),
            method=request.method,
            error_code=str(getattr(exc, "error_code", "") or ""),
            status_code=status_code,
        )
        return JSONResponse(status_code=status_code, content={"detail": detail})

    @app.exception_handler(Exception)
    async def _crash(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled_exception",
            route=_route(request),
            method=request.method,
            error_type=type(exc).__name__,
            exception_where=exception_where(exc.__traceback__),
        )
        return JSONResponse(status_code=500, content={"detail": "internal server error"})
