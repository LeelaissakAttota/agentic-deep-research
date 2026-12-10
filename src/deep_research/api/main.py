"""
FastAPI application for the deep research assistant.
"""
from __future__ import annotations

import ipaddress
import json
import re
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Callable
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
from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL, install_error_handlers
from deep_research.core.config import settings
from deep_research.observability.logging import configure_logging, get_logger
from deep_research.scale.config import ScaleSettings
from deep_research.security import api_tokens
from deep_research.tenancy.context import bind_tenant_context, reset_tenant_context
from deep_research.tenancy.authz import enforce_permission

# Configure logging
configure_logging()
logger = get_logger(__name__)

# The legacy single token keeps full admin scope; scoped tokens are additive (P7-05).
_AUTH_DETAIL = api_tokens.AUTH_DETAIL
_UNCONFIGURED_DETAIL = "research API bearer token is not configured"

_bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="bearerAuth",
    description="Bearer token from DEEP_RESEARCH_CONTROL_TOKEN (at least 16 characters).",
)


def _required_scope(path: str, method: str) -> str:
    """Map a protected route to its minimum scope (P7-05)."""
    if path == "/metrics" or path.startswith("/research/"):
        return api_tokens.SCOPE_READ
    return api_tokens.SCOPE_SUBMIT  # POST /research


_TENANT_DENIED_DETAIL = PERMISSION_DENIED_DETAIL


def research_authorization(
    authorization: str | None, required_scope: str = api_tokens.SCOPE_SUBMIT
) -> api_tokens.Authorized | api_tokens.AuthFailure:
    """Authorize a header without turning the result into an HTTP error."""
    return api_tokens.authorize(authorization, required_scope)


def research_auth_failure(
    authorization: str | None, required_scope: str = api_tokens.SCOPE_SUBMIT
) -> HTTPException | None:
    """Return an HTTP error, or None when the bearer token grants ``required_scope``.

    The legacy ``DEEP_RESEARCH_CONTROL_TOKEN`` keeps full admin scope (byte-identical
    ``hmac.compare_digest`` check). Optional ``DEEP_RESEARCH_API_TOKENS`` grants only
    the listed scopes: a recognized token without the required scope gets 403, an
    unknown token 401, and an unconfigured server 503 (fail closed, /health stays up).
    """
    result = research_authorization(authorization, required_scope)
    if isinstance(result, api_tokens.Authorized):
        return None
    detail = _UNCONFIGURED_DETAIL if result.status_code == 503 else result.detail
    return HTTPException(status_code=result.status_code, detail=detail)


def _establish_tenant_context(scope: Scope, authorized: api_tokens.Authorized) -> Any | None:
    """Bind an authenticated token to a verified tenant context.

    Tenant identity comes only from server-side token configuration. A client
    ``X-Tenant-Id`` header is accepted only when it matches that binding and the
    user has active membership; otherwise the request is denied. Returns a
    binding token (tenant context + tenant-bound marker) when a context was
    installed, or ``None`` for legacy self-hosted requests with no tenant binding.
    """
    identity = authorized.tenant
    if identity is None:
        return None
    if not identity.user_id:
        raise PermissionError(_TENANT_DENIED_DETAIL)
    from deep_research.tenancy.api import build_tenant_context
    from deep_research.tenancy.db import tenancy_engine

    engine = tenancy_engine()
    if engine is None:
        raise PermissionError(_TENANT_DENIED_DETAIL)
    ctx = build_tenant_context(
        engine,
        tenant_id=identity.tenant_id,
        user_id=identity.user_id,
        requested_tenant=_header(scope, b"x-tenant-id"),
    )
    # Mark the execution tenant-bound together with the context. If a later
    # caller loses the context, tenant-scoped operations fail closed instead of
    # silently degrading to unscoped/legacy access.
    return bind_tenant_context(ctx)


def _audit_tenant_denial(authorized: api_tokens.Authorized | None, action: str) -> None:
    """Best-effort security-audit row for a tenant-bound middleware rejection.

    Engine creation and the insert are fully contained: an audit failure never
    changes the 403 status/body nor introduces retries. Only the fixed event
    type and the error class are logged; tenant/user ids are never logged.
    """
    try:
        from deep_research.tenancy.audit import record_security_event
        from deep_research.tenancy.db import tenancy_engine

        engine = tenancy_engine()
        if engine is None:
            return
        identity = getattr(authorized, "tenant", None)
        record_security_event(
            engine,
            tenant_id=getattr(identity, "tenant_id", None),
            actor_user_id=getattr(identity, "user_id", None),
            action=action,
        )
    except Exception as exc:  # noqa: BLE001 - never affect the client's 403
        logger.warning(
            "security_audit_write_failed",
            error_type=type(exc).__name__,
            action=action,
        )


def require_research_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> None:
    """Dependency that publishes the OpenAPI bearer scheme and checks the header."""
    failure = research_auth_failure(
        request.headers.get("authorization"), _required_scope(request.url.path, request.method)
    )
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


def _forwarded_client_ip(scope: Scope, trusted: int) -> str | None:
    """Read the client IP from a validated X-Forwarded-For chain, or None.

    Security rules (all fail closed to the authenticated peer):

    * exactly one X-Forwarded-For header is accepted -- duplicate headers are a
      classic request-smuggling way to make proxies and the app disagree;
    * the rightmost ``trusted`` hops must be parseable IP addresses and the
      rightmost hop must be the connected peer (the proxy next to this app);
    * chain length is bounded to ``trusted + 2``: one real client, up to
      ``trusted`` proxies, and at most one client-supplied prefix entry. A
      longer chain means the client injected entries and cannot be trusted.
    """
    values = [
        value for name, value in (scope.get("headers") or [])
        if name.lower() == b"x-forwarded-for"
    ]
    if len(values) != 1:
        return None
    raw = values[0]
    if isinstance(raw, (bytes, bytearray)):
        forwarded = raw.decode("latin-1", errors="replace")
    elif isinstance(raw, str):
        forwarded = raw
    else:
        return None
    parts = [part.strip() for part in forwarded.split(",") if part.strip()]
    if not trusted + 1 <= len(parts) <= trusted + 2:
        return None
    for hop in parts[-trusted:]:
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return None
    client = scope.get("client")
    peer_host = client[0] if isinstance(client, (tuple, list)) and client else None
    peer = peer_host.strip().lower() if isinstance(peer_host, str) else None
    if peer is None or parts[-1].lower() != peer:
        return None
    # With N trusted proxies the rightmost N hops are theirs; the client is
    # the next address to the left (the address their proxy appended).
    index = len(parts) - trusted - 1
    candidate = parts[index]
    try:
        ipaddress.ip_address(candidate)
        return candidate
    except ValueError:
        return candidate if re.fullmatch(r"[A-Za-z0-9.\-]{1,256}", candidate) else None


def _peer_client_key(scope: Scope) -> str:
    """Derive a bounded client key from the peer host, optionally behind trusted proxies.

    ``X-Forwarded-For`` is ignored unless ``DEEP_RESEARCH_API_TRUSTED_PROXY_COUNT``
    is explicitly set. When configured, the client is read N positions from the
    right of a validated IP chain, so a browser cannot inject a bucket of its
    choosing. Missing or malformed peers collapse to one fixed sentinel: bounded,
    never an unlimited bucket, and never a bypass.
    """
    host: str | None = None
    trusted = getattr(settings, "api_trusted_proxy_count", 0)
    if trusted > 0:
        host = _forwarded_client_ip(scope, trusted)
    if host is None:
        client = scope.get("client")
        if isinstance(client, (tuple, list)) and client and isinstance(client[0], str):
            host = client[0]
    if isinstance(host, str):
        normalized = host.strip().lower()
        if 0 < len(normalized) <= 256:
            return "host:" + normalized
    return "host:unknown-peer"


class ClientRateLimiter:
    """Bounded, fixed-window, in-process per-client request limiter (P6-08).

    Enabled only when ``settings.api_rate_limit_per_client > 0``. For a limit of
    N in W seconds, a client's first N requests within a window are accepted and
    the N+1-th receives HTTP 429; the window starts at the client's first request
    and resets once W seconds have elapsed. State is keyed by authenticated peer
    host, guarded by a ``threading.Lock``, capped at ``MAX_CLIENTS`` buckets, and
    purged of expired buckets on every check. No network, database or new
    dependency is used. The lock is never held across an awaited handler.
    """

    MAX_CLIENTS = 4096

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = MAX_CLIENTS,
    ) -> None:
        self._clock = clock
        self._max_clients = max(1, int(max_clients))
        self._lock = threading.Lock()
        self._state: dict[str, tuple[float, int]] = {}

    @property
    def size(self) -> int:
        """Number of currently tracked client buckets (never exceeds the cap)."""
        with self._lock:
            return len(self._state)

    def reset(self) -> None:
        """Drop all buckets (test/process-restart helper; not exposed over HTTP)."""
        with self._lock:
            self._state.clear()

    def _purge_expired(self, now: float, window: float) -> None:
        """Remove buckets whose fixed window has fully elapsed."""
        cutoff = now - window
        expired = [key for key, (start, _) in self._state.items() if start <= cutoff]
        for key in expired:
            del self._state[key]

    def allow(self, key: str) -> bool:
        """Return True within budget, False when the request must be rejected.

        Settings are read on each call so opt-in config and test overrides take
        effect without rebuilding the limiter; the lock covers the full atomic
        check-and-increment. No awaited/downstream work happens inside the lock.
        """
        limit = settings.api_rate_limit_per_client
        if limit <= 0:  # default: disabled — unchanged behaviour, no state created
            return True
        window = float(settings.api_rate_limit_window_seconds)
        now = self._clock()
        with self._lock:
            self._purge_expired(now, window)
            entry = self._state.get(key)
            if entry is None:
                if len(self._state) >= self._max_clients:
                    return False  # fail closed when full: no silent bypass
                self._state[key] = (now, 1)
                return True
            start, count = entry
            if count >= limit:
                return False
            self._state[key] = (start, count + 1)
            return True


_client_limiter = ClientRateLimiter()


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

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:  # noqa: C901 - tenant middleware
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not isinstance(path, str):
            path = ""
        tenant_token: Any | None = None
        try:
            if _requires_bearer(path):
                method = scope.get("method", "")
                method = method if isinstance(method, str) else ""
                result = research_authorization(_header(scope, b"authorization"), _required_scope(path, method))
                if isinstance(result, api_tokens.AuthFailure):
                    detail = _UNCONFIGURED_DETAIL if result.status_code == 503 else result.detail
                    logger.warning("research_auth_rejected", route=path, status_code=result.status_code)
                    await _send_json(send, result.status_code, detail)
                    return
                try:
                    tenant_token = _establish_tenant_context(scope, result)
                except PermissionError:
                    logger.warning("tenant_auth_rejected", route=path, status_code=403)
                    _audit_tenant_denial(result, "cross_tenant_denied")
                    await _send_json(send, 403, _TENANT_DENIED_DETAIL)
                    return
                except Exception:
                    # Database or membership lookup failure: fail closed, never leak detail.
                    logger.warning("tenant_auth_error", route=path, status_code=403)
                    _audit_tenant_denial(result, "tenant_auth_rejected")
                    await _send_json(send, 403, _TENANT_DENIED_DETAIL)
                    return
                # P6-08: per-client rate limiting, only after authentication succeeds.
                # Client identity is the authenticated ASGI peer host (the shared
                # bearer token cannot distinguish clients; X-Forwarded-For is ignored).
                # Clients behind one reverse proxy share a host and therefore a bucket.
                # This runs before the body cap so rejected requests do no extra work.
                if settings.api_rate_limit_per_client > 0:
                    try:
                        allowed = _client_limiter.allow(_peer_client_key(scope))
                    except Exception as exc:
                        # Fail closed without leaking exception details or identity.
                        logger.warning(
                            "rate_limit_error", route=path, status_code=429, error_type=type(exc).__name__
                        )
                        allowed = False
                    if not allowed:
                        logger.warning("rate_limit_rejected", route=path, status_code=429)
                        await _send_json(send, 429, "too many requests for this client")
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
        finally:
            if tenant_token is not None:
                reset_tenant_context(tenant_token)


def _dispose_research_engine() -> None:
    """Release the lazily created SQLAlchemy pool on shutdown, never creating one just to close it.

    The repository is private to ``ResearchApplication``; this keeps the change local to
    the app lifecycle instead of forcing a repository into existence during shutdown.
    A dispose failure is logged, never raised into ASGI shutdown.
    """
    repo = vars(research_application).get("_session_repo")
    dispose = getattr(repo, "dispose", None)
    if not callable(dispose):
        return
    try:
        dispose()
    except Exception as exc:
        logger.warning("database_engine_dispose_failed", error_type=type(exc).__name__)


@asynccontextmanager
async def _research_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Fail fast at startup when the mandatory PostgreSQL URL is missing.

    This runs before any memory/data directory is created and never logs the URL.
    On shutdown the database engine is disposed exactly once.
    """
    ScaleSettings().require_database_url()
    api_tokens.warn_legacy_token_status()  # SEC-03: redacted startup warning
    try:
        yield
    finally:
        _dispose_research_engine()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="Agentic Deep Research",
    lifespan=_research_lifespan,
)
install_error_handlers(app)
research_application = ResearchApplication(settings)

_RESEARCH_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"description": "Invalid or missing bearer token"},
    403: {"description": "Tenant authorization failed (access denied)"},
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
    """Readiness: 200 only when PostgreSQL answers; 503 when it cannot.

    ``/health`` remains liveness-only. No URL, credential or driver text is echoed.
    """
    from deep_research.persistence.contracts import PersistenceError
    from deep_research.persistence.sqlalchemy_repository import DatabaseConfigurationError

    logger.debug("Readiness check requested")
    try:
        research_application.ping_database()
    except DatabaseConfigurationError:
        logger.warning("readiness_database_not_configured", status_code=503)
        return JSONResponse(
            content={"status": "not ready", "detail": "ADR_DATABASE_URL is required"},
            status_code=503,
        )
    except PersistenceError:
        logger.warning("readiness_database_unavailable", status_code=503)
        return JSONResponse(
            content={"status": "not ready", "detail": "database unavailable"}, status_code=503
        )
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
    # P0-4: a tenant-bound member needs ``research.create`` (RESEARCHER+). Checked
    # before a run slot is taken so a denied caller cannot consume capacity.
    enforce_permission("research.create")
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
    """Return a process-local research result without exposing agent internals.

    Cross-tenant access fails closed with a generic 403 (see the error handlers);
    the response never reveals whether the session exists under another tenant.
    """
    enforce_permission("research.read")  # P0-4: VIEWER+ for tenant-bound members
    result = research_application.get(session_id)
    if result is None:
        logger.warning("research_session_not_found", session_id=str(session_id))
        raise HTTPException(status_code=404, detail="Research session not found")
    return result


app.add_middleware(ResearchGuardMiddleware)
