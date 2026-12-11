"""Safe API error handlers shared by the research API and the control API.

* 422 responses list field + reason only; the submitted input value is never echoed.
* ``PermissionError`` maps to a fixed 403, never the generic 500.
* 403 tenant denials return one fixed detail; tenant ids and session ids are never echoed.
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

# One fixed detail for every permission denial; it must not reveal tenant/session ids
# or which check failed. Shared constant (D7/F-09): a single generic body.
PERMISSION_DENIED_DETAIL = "permission denied"

# Backwards-compatible alias for the previous name; both point at the same value.
_TENANT_DENIED_DETAIL = PERMISSION_DENIED_DETAIL

# Client errors must never be retried as outages. Only fixed, credential-free
# details are returned; driver text, URLs and session ids are never echoed.
_NOT_FOUND_CODES = frozenset({"session_not_found", "not_found", "persistence_not_found"})
_CONFLICT_CODES = frozenset(
    {
        "resume_not_allowed",
        "persistence_conflict",
        "immutable_history_conflict",
    }
)
_SCHEMA_CODES = frozenset(
    {
        "persistence_schema",
        "invalid_persisted_session",
        "schema_mismatch",
        "unsupported_schema_version",
    }
)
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


def _audit_permission_denial() -> None:
    """Best-effort security-audit row for a tenant-bound permission denial.

    Everything is contained: engine creation, context lookup and the insert may
    all fail without changing the 403 status, body or timing-relevant behaviour.
    Legacy (unbound) denials produce no row. No identifiers are logged.
    """
    try:
        from deep_research.tenancy.audit import record_security_event
        from deep_research.tenancy.context import get_tenant_context, tenant_binding_required
        from deep_research.tenancy.db import tenancy_engine

        ctx = get_tenant_context()
        if ctx is None and not tenant_binding_required():
            return
        engine = tenancy_engine()
        if engine is None:
            return
        record_security_event(
            engine,
            tenant_id=ctx.tenant_id if ctx is not None else None,
            actor_user_id=ctx.user_id if ctx is not None else None,
            action="permission_denied",
        )
    except Exception as exc:  # noqa: BLE001 - never affect the client's 403
        logger.warning(
            "security_audit_write_failed",
            error_type=type(exc).__name__,
            action="permission_denied",
        )


def safe_validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    return [
        {
            "loc": [str(part) for part in error.get("loc", ())],
            "msg": str(error.get("msg", "invalid")),
            "type": str(error.get("type", "validation_error")),
        }
        for error in exc.errors()
    ]


# OpenAPI schema for the shared 403 permission-denied response (D7/F-09).
PERMISSION_DENIED_RESPONSE = {
    "description": "permission denied",
    "content": {
        "application/json": {
            "schema": {
                "type": "object",
                "properties": {"detail": {"type": "string", "example": PERMISSION_DENIED_DETAIL}},
                "required": ["detail"],
            }
        }
    },
}


def _install_permission_openapi(app: FastAPI) -> None:
    """Document the shared 403 ``permission denied`` response on every operation."""
    original_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        schema = original_openapi()
        for path_item in schema.get("paths", {}).values():
            if not isinstance(path_item, dict):
                continue
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                responses = operation.setdefault("responses", {})
                responses.setdefault("403", PERMISSION_DENIED_RESPONSE)
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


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

    @app.exception_handler(PermissionError)
    async def _permission_denied(request: Request, exc: PermissionError) -> JSONResponse:
        # Authorization failures are client-visible 403s, not crashes. The detail
        # is fixed (PERMISSION_DENIED_DETAIL): OS paths, tenant ids and driver text
        # are never echoed, so a caller cannot learn which check failed.
        logger.warning(
            "permission_denied",
            route=_route(request),
            method=request.method,
            status_code=403,
        )
        _audit_permission_denial()
        return JSONResponse(status_code=403, content={"detail": PERMISSION_DENIED_DETAIL})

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

    _install_permission_openapi(app)
