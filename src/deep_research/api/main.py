"""
FastAPI application for the deep research assistant.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.types import ASGIApp, Receive, Scope, Send

from deep_research.api.research_service import (
    ResearchApplication,
    ResearchRunResponse,
    ResearchSubmission,
)
from deep_research.api.error_handlers import install_error_handlers
from deep_research.core.config import settings
from deep_research.observability.logging import configure_logging, get_logger
from deep_research.scale.config import ScaleSettings

# Configure logging
configure_logging()
logger = get_logger(__name__)

# Same minimum as control/api.py: a missing or shorter token never authorizes a call.
_MIN_TOKEN_CHARS = 16
_TOKEN_ENV = "DEEP_RESEARCH_CONTROL_TOKEN"
_AUTH_DETAIL = "invalid or missing bearer token"
_UNCONFIGURED_DETAIL = "research API bearer token is not configured"

_bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="bearerAuth",
    description="Bearer token from DEEP_RESEARCH_CONTROL_TOKEN (at least 16 characters).",
)


def research_auth_failure(authorization: str | None) -> HTTPException | None:
    """Return an HTTP error, or None when the bearer token matches.

    Mirrors ``control/api.py`` (``Bearer `` prefix, ``hmac.compare_digest``).
    Fail closed when ``DEEP_RESEARCH_CONTROL_TOKEN`` is missing or shorter than 16
    characters: the control API refuses to start in that case, and this process
    keeps ``/health`` up but will not run research.
    """
    configured = os.environ.get(_TOKEN_ENV, "")
    if len(configured) < _MIN_TOKEN_CHARS:
        return HTTPException(status_code=503, detail=_UNCONFIGURED_DETAIL)
    supplied = (authorization or "").removeprefix("Bearer ").strip().encode()
    if (
        not authorization
        or not authorization.startswith("Bearer ")
        or not hmac.compare_digest(supplied, configured.encode())
    ):
        return HTTPException(status_code=401, detail=_AUTH_DETAIL)
    return None


def require_research_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> None:
    """Dependency that publishes the OpenAPI bearer scheme and checks the header."""
    failure = research_auth_failure(request.headers.get("authorization"))
    if failure is not None:
        raise failure
    # ``credentials`` is what adds bearerAuth to the spec. The header check above is authoritative
    # (it matches the control API, including a case-sensitive ``Bearer `` prefix).
    if credentials is None and not request.headers.get("authorization"):
        raise HTTPException(status_code=401, detail=_AUTH_DETAIL)


class ResearchRunSemaphore:
    """Counting semaphore that rejects instead of queueing.

    ``POST /research`` holds one slot for the whole run. When ``api_max_concurrent_research``
    slots are taken, the next call fails immediately so the client gets HTTP 429.
    The check and increment do not await, and a ``threading.Lock`` covers the counter,
    so coroutines on one event loop cannot both pass a full limit.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.inflight = 0

    def acquire(self) -> bool:
        limit = settings.api_max_concurrent_research
        with self._lock:
            if self.inflight >= limit:
                return False
            self.inflight += 1
            return True

    def release(self) -> None:
        with self._lock:
            if self.inflight > 0:
                self.inflight -= 1


_runs = ResearchRunSemaphore()


def _requires_bearer(path: str) -> bool:
    return path == "/metrics" or path == "/research" or path.startswith("/research/")


def _header(scope: Scope, name: bytes) -> str | None:
    raw = scope.get("headers", [])
    if not isinstance(raw, list):
        return None
    for item in raw:
        if not isinstance(item, tuple) or len(item) != 2:
            continue
        key, value = item
        if isinstance(key, bytes) and key.lower() == name and isinstance(value, (bytes, bytearray)):
            return bytes(value).decode("latin-1")
    return None


def _content_length(scope: Scope) -> int | None:
    raw = _header(scope, b"content-length")
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value >= 0 else None


def _body_too_large(max_bytes: int) -> str:
    return f"request body too large (limit {max_bytes} bytes)"


def _replay(body: bytes) -> Receive:
    sent = False

    async def receive() -> dict[str, object]:
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive


async def _read_body(receive: Receive, max_bytes: int) -> bytes | None:
    """Buffer the request body. ``None`` means it exceeded ``max_bytes``."""
    body = bytearray()
    while True:
        message = await receive()
        kind = message.get("type")
        if kind == "http.disconnect":
            return bytes(body)
        if kind != "http.request":
            continue
        chunk = message.get("body", b"")
        if isinstance(chunk, bytearray):
            chunk = bytes(chunk)
        elif not isinstance(chunk, bytes):
            chunk = b""
        if len(body) + len(chunk) > max_bytes:
            return None
        body.extend(chunk)
        if not message.get("more_body", False):
            return bytes(body)


async def _send_json(send: Send, status: int, detail: str) -> None:
    payload = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload, "more_body": False})


class ResearchGuardMiddleware:
    """Bearer check on ``/research`` routes, then a hard request-body cap on every route."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not isinstance(path, str):
            path = ""
        if _requires_bearer(path):
            failure = research_auth_failure(_header(scope, b"authorization"))
            if failure is not None:
                logger.warning("research_auth_rejected", route=path, status_code=failure.status_code)
                await _send_json(send, failure.status_code, str(failure.detail))
                return
        max_bytes = int(settings.api_max_body_bytes)
        announced = _content_length(scope)
        if announced is not None and announced > max_bytes:
            logger.warning("request_body_rejected", route=path, status_code=413, limit=max_bytes)
            await _send_json(send, 413, _body_too_large(max_bytes))
            return
        body = await _read_body(receive, max_bytes)
        if body is None:
            logger.warning("request_body_rejected", route=path, status_code=413, limit=max_bytes)
            await _send_json(send, 413, _body_too_large(max_bytes))
            return
        await self.app(scope, _replay(body), send)


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="A Agentic Deep Research",
)
install_error_handlers(app)
research_application = ResearchApplication(settings)

_RESEARCH_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"description": "Invalid or missing bearer token"},
    503: {"description": "Bearer token is not configured"},
}


@app.get("/health", tags=["monitoring"])
async def health_check() -> JSONResponse:
    """
    Health check endpoint: returns 200 if the process is alive.
    """
    logger.debug("Health check requested")
    return JSONResponse(content={"status": "ok"}, status_code=200)


@app.get("/ready", tags=["monitoring"])
async def ready_check() -> JSONResponse:
    """
    Readiness check endpoint: returns 200 if the application foundation is ready.
    In Phase 1, we consider the application ready if the configuration is loaded.
    """
    logger.debug("Readiness check requested")
    # In a more complete implementation, we would check dependencies (e.g., database, external services).
    # For Phase 1, we assume that if the configuration is loaded, we are ready.
    return JSONResponse(content={"status": "ready"}, status_code=200)


@app.get("/version", tags=["monitoring"])
async def version_info() -> JSONResponse:
    """
    Version information endpoint.
    """
    logger.debug("Version info requested")
    return JSONResponse(
        content={
            "app_name": settings.app_name,
            "version": settings.version,
            "environment": settings.environment,
        },
        status_code=200,
    )


@app.get(
    "/metrics",
    tags=["monitoring"],
    dependencies=[Depends(require_research_token)],
    responses=_RESEARCH_RESPONSES,
)
async def prometheus_metrics(request: Request) -> PlainTextResponse:
    """Opt-in Prometheus exposition of the existing P2-06 registry (P3-01).

    Secure defaults: the route is disabled unless ``ADR_METRICS_SCRAPE_ENABLED``
    is true, requires the same bearer token as ``/research`` (enforced by both
    the route dependency and ``ResearchGuardMiddleware``), and accepts only
    loopback clients. No new metric names or labels are introduced — the body is
    exactly ``MetricsRegistry.render()``, which only emits allowlisted fields.
    """
    if not ScaleSettings().metrics_scrape_enabled:
        raise HTTPException(status_code=404, detail="metrics endpoint is disabled")
    client = request.client
    if client is None or client.host not in {"127.0.0.1", "::1", "localhost"}:
        raise HTTPException(status_code=403, detail="metrics endpoint is loopback-only")
    return PlainTextResponse(
        content=research_application.metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.post(
    "/research",
    tags=["research"],
    response_model=ResearchRunResponse,
    dependencies=[Depends(require_research_token)],
    responses={
        **_RESEARCH_RESPONSES,
        413: {"description": "Request body exceeds DEEP_RESEARCH_API_MAX_BODY_BYTES"},
        429: {"description": "Too many concurrent research runs"},
    },
)
async def submit_research(submission: ResearchSubmission) -> ResearchRunResponse:
    """Execute one bounded, zero-network deterministic research run."""
    if not _runs.acquire():
        raise HTTPException(status_code=429, detail="too many concurrent research runs")
    try:
        logger.info(
            "research_submitted",
            objective_chars=len(submission.objective),
            attachments=len(submission.attachments),
            metadata_keys=len(submission.metadata),
        )
        started = time.perf_counter()
        result = await research_application.submit(submission)
        logger.info(
            "research_finished",
            session_id=str(result.session_id),
            status=result.status,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return result
    finally:
        _runs.release()


@app.get(
    "/research/{session_id}",
    tags=["research"],
    response_model=ResearchRunResponse,
    dependencies=[Depends(require_research_token)],
    responses=_RESEARCH_RESPONSES,
)
async def get_research(session_id: UUID) -> ResearchRunResponse:
    """Return a process-local research result without exposing agent internals."""
    result = research_application.get(session_id)
    if result is None:
        logger.warning("research_session_not_found", session_id=str(session_id))
        raise HTTPException(status_code=404, detail="Research session not found")
    return result


app.add_middleware(ResearchGuardMiddleware)
