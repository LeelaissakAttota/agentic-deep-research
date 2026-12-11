"""Bearer-protected FastAPI control API (bind to 127.0.0.1 only)."""

from __future__ import annotations

import inspect
import json
import re
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.types import ASGIApp, Receive, Scope, Send

from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL, install_error_handlers
from deep_research.security import api_tokens
from deep_research.tenancy.context import bind_tenant_context, get_tenant_context, reset_tenant_context
from deep_research.tenancy.models import Role

from .runtime import RunManager
from .run_overrides import parse_run_overrides
from .secrets_store import SecretStore, mask

# A share URL can carry the token in the fragment instead of the query string so
# it never reaches browser history or reverse-proxy access logs. The fragment is
# not sent to the server, so this tiny same-origin page exchanges it for a
# header-authenticated request before showing the report.
_FRAGMENT_BOOTSTRAP = """<!doctype html><html><head><meta charset="utf-8"><title>Opening shared report…</title></head>
<body>Opening shared report…<script>
(function () {{
  var token = new URLSearchParams(location.hash.slice(1)).get('token') || '';
  if (!token) {{ document.body.textContent = 'Share link is missing its token.'; return; }}
  fetch(location.pathname + '?view=1', {{headers: {{'X-Share-Token': token}}, credentials: 'omit'}})
    .then(function (r) {{ if (!r.ok) {{ throw 0; }} return r.text(); }})
    .then(function (html) {{
      var parsed = new DOMParser().parseFromString(html, 'text/html');
      document.replaceChildren(parsed.documentElement);
    }})
    .catch(function () {{ document.body.textContent = 'Share link not found or revoked.'; }});
}})();
</script></body></html>"""


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    params: dict[str, Any] = Field(default_factory=dict)
    #: "Step-by-step approval" for this run only; None = use the saved setting (GET /control/settings).
    approval_mode: bool | None = None

    @field_validator("params")
    @classmethod
    def validate_per_run_overrides(cls, value: dict[str, Any]) -> dict[str, Any]:
        parse_run_overrides(value)
        return value


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=512)
    inputs: dict[str, Any] | None = None


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_mode: bool | None = None
    auto_approve_low_risk: bool | None = None


class ShareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # SEC-07: retained only so older dashboard clients keep working; the server
    # always ignores this value and shares the report stored on the owned run.
    report: dict[str, Any] | None = None
    expires_in_days: float | None = Field(default=None, ge=0, le=365)  # None = server default, 0 = never


class ArtifactBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report: dict[str, Any] | None = None  # for runs only kept by the dashboard


class ClipBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2000)
    title: str = Field(default="", max_length=500)
    selection: str = Field(default="", max_length=20_000)


LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


class _ControlTenantMiddleware:
    """Bind a verified tenant context for tenant-bound control tokens.

    The control API historically accepted one operator token and never installed
    a tenant context. Tenant-bound scoped tokens changed that: without this
    middleware, every ``get_tenant_context()``-dependent control path (artifact
    prefixes, shares, run ownership) silently degraded to unscoped access.
    Legacy/untenanted tokens are left in the documented single-operator mode.
    """

    def __init__(self, app: ASGIApp, *, admin_token: str) -> None:
        self.app = app
        self.admin_token = admin_token

    @staticmethod
    def _header(scope: Scope, name: bytes) -> str | None:
        for key, value in scope.get("headers", []):
            if key.lower() == name:
                return str(value.decode("latin-1"))
        return None

    def _identity(self, scope: Scope) -> api_tokens.TenantIdentity | None:
        result = api_tokens.authorize(
            self._header(scope, b"authorization"),
            api_tokens.SCOPE_ADMIN,
            single_token=self.admin_token,
        )
        return result.tenant if isinstance(result, api_tokens.Authorized) else None

    @staticmethod
    def _bind(scope: Scope, identity: api_tokens.TenantIdentity) -> Any:
        if not identity.user_id:
            raise PermissionError
        from deep_research.tenancy.api import build_tenant_context
        from deep_research.tenancy.db import tenancy_engine

        engine = tenancy_engine()
        if engine is None:
            raise PermissionError
        return bind_tenant_context(
            build_tenant_context(
                engine,
                tenant_id=identity.tenant_id,
                user_id=identity.user_id,
                requested_tenant=_ControlTenantMiddleware._header(scope, b"x-tenant-id"),
            )
        )

    @staticmethod
    async def _denied(send: Send) -> None:
        payload = json.dumps({"detail": PERMISSION_DENIED_DETAIL}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode("ascii"))],
            }
        )
        await send({"type": "http.response.body", "body": payload, "more_body": False})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        binding: Any | None = None
        try:
            if isinstance(path, str) and path.startswith("/control/") and path != "/control/health":
                identity = self._identity(scope)
                if identity is not None:
                    try:
                        binding = self._bind(scope, identity)
                    except Exception:  # noqa: BLE001 - any membership/DB failure fails closed
                        # Verified token but unverifiable membership: fail closed,
                        # never fall back to legacy/unscoped control access and
                        # never leak driver/exception detail to the caller.
                        await self._denied(send)
                        return
            await self.app(scope, receive, send)
        finally:
            if binding is not None:
                reset_tenant_context(binding)


class KeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(max_length=4096)


def _operator(x_operator: str | None) -> str:
    name = " ".join((x_operator or "dashboard").split())[:64]
    return name or "dashboard"


def build_control_app(  # noqa: C901 - flat route table
    manager: RunManager,
    secrets: SecretStore,
    *,
    admin_token: str,
    title: str,
    assistant: Any | None = None,
    share_ttl_days: float = 7.0,
    artifacts: Any | None = None,
    clips: Any | None = None,
    schedules: Any | None = None,
) -> FastAPI:
    if len(admin_token) < api_tokens.MIN_TOKEN_CHARS:
        raise ValueError("control admin token must be at least 16 characters")

    def require_token(authorization: str | None = Header(default=None)) -> None:
        # The admin token keeps the legacy full-scope path; scoped tokens from
        # DEEP_RESEARCH_API_TOKENS may also grant control:admin.
        result = api_tokens.authorize(authorization, api_tokens.SCOPE_ADMIN, single_token=admin_token)
        if isinstance(result, api_tokens.AuthFailure):
            raise HTTPException(status_code=result.status_code, detail=result.detail)

    def require_permission(permission: str) -> Any:
        """P0-4: a tenant-bound control token also needs the member role for ``permission``.

        The legacy admin token and untenanted scoped tokens keep the bearer-scope
        model (``control:admin``). A token bound to a tenant is resolved against
        its active membership; any failure (no user, no engine, no membership,
        insufficient role) raises ``PermissionError`` -> the generic 403 (D7).
        """

        def dependency(authorization: str | None = Header(default=None)) -> None:
            result = api_tokens.authorize(authorization, api_tokens.SCOPE_ADMIN, single_token=admin_token)
            if isinstance(result, api_tokens.AuthFailure):
                raise HTTPException(status_code=result.status_code, detail=result.detail)
            identity = result.tenant
            if identity is None:
                return
            _check_tenant_permission(identity, permission)

        return Depends(dependency)

    @asynccontextmanager
    async def _control_lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Run the opt-in one-time RAG backfill, then serve until shutdown.

        Replaces the deprecated ``@app.on_event("startup")`` hook. This app owns no
        long-lived resources, so there is nothing to release on shutdown.
        """
        api_tokens.warn_legacy_token_status(single_token=admin_token)  # SEC-03
        try:
            from deep_research.rag.config import RagSettings

            if RagSettings().backfill_on_start:
                from deep_research.cli import rag_backfill

                rag_backfill(None)
        except Exception as exc:  # noqa: BLE001 - startup indexing must not stop the API
            import logging

            logging.getLogger(__name__).warning("rag_backfill_on_start_failed: %s", type(exc).__name__)
        yield

    app = FastAPI(title=f"{title} control API", docs_url=None, redoc_url=None, openapi_url=None, lifespan=_control_lifespan)
    install_error_handlers(app)
    app.add_middleware(_ControlTenantMiddleware, admin_token=admin_token)
    auth = [Depends(require_token)]

    def run_or_404(run_id: str) -> Any:
        return _resolve_run_or_404(manager, run_id)

    @app.get("/control/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": title}

    @app.get("/control/settings", dependencies=[*auth, require_permission("provider.configure")])
    def get_settings() -> dict[str, bool]:
        return manager.settings.load()

    @app.put("/control/settings", dependencies=[*auth, require_permission("provider.configure")])
    def put_settings(body: SettingsBody, x_operator: str | None = Header(default=None)) -> dict[str, bool]:
        updated = manager.settings.update(approval_mode=body.approval_mode, auto_approve_low_risk=body.auto_approve_low_risk)
        manager.audit.record({"event": "settings_changed", "by": _operator(x_operator), **updated})
        return updated

    # D2: every tenant-bound run mutation needs RESEARCHER+. The legacy admin
    # token and untenanted scoped tokens keep the bearer-scope path unchanged.
    run_mutation = require_permission("research.create")
    run_read = require_permission("research.read")

    @app.post("/control/runs", dependencies=[*auth, run_mutation], status_code=201)
    def create_run(body: RunBody) -> dict[str, Any]:
        # SEC-05: capture tenant at request time BEFORE create() starts worker thread.
        # Fail closed in multi-tenant mode if tenant-bound but context missing.
        from deep_research.tenancy.context import tenant_binding_required

        ctx = get_tenant_context()
        if ctx is None and tenant_binding_required():
            raise HTTPException(status_code=403, detail=PERMISSION_DENIED_DETAIL)
        # The real RunManager accepts tenant kwargs so the identity is set
        # before its worker thread starts (threads do not inherit context
        # vars). Managers implementing only the pre-SEC-05 interface
        # (create(params, approval_mode=...)) keep working via the origin/main
        # stamp-after-create path below.
        tenant_kwargs: dict[str, Any] = {}
        stamps_after_create = ctx is not None
        if ctx is not None:
            params: Mapping[str, inspect.Parameter]
            try:
                params = inspect.signature(manager.create).parameters
            except (TypeError, ValueError):
                params = {}
            accepts_any = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
            if accepts_any or ("tenant_id" in params and "owner_user_id" in params):
                tenant_kwargs = {"tenant_id": ctx.tenant_id, "owner_user_id": ctx.user_id}
                stamps_after_create = False
        run = manager.create(body.params, approval_mode=body.approval_mode, **tenant_kwargs)
        if stamps_after_create and ctx is not None:
            # Stamp ownership from the verified context, never from a client field.
            run.tenant_id = ctx.tenant_id
            run.owner_user_id = ctx.user_id
        return run.to_dict()

    @app.get("/control/runs", dependencies=[*auth, run_read])
    def list_runs() -> list[dict[str, Any]]:
        ctx = get_tenant_context()
        runs = manager.list()
        if ctx is not None:
            runs = [r for r in runs if _run_visible(r, ctx)]
        return [r.to_dict(include_steps=False) for r in runs]

    @app.get("/control/runs/{run_id}", dependencies=[*auth, run_read])
    def get_run(run_id: str) -> dict[str, Any]:
        return dict(run_or_404(run_id).to_dict())

    @app.get("/control/runs/{run_id}/export", dependencies=[*auth, run_read])
    def export(run_id: str, format: str = Query(default="pdf", pattern="^(pdf|docx|pptx|json|md|html)$")) -> Response:
        from deep_research.export import FORMATS, ExportUnavailable, export_filename, export_report

        run = run_or_404(run_id)
        result = run.result if isinstance(run.result, dict) else {}
        report = result.get("report")
        if not isinstance(report, dict):
            raise HTTPException(status_code=409, detail="run has no report yet")
        try:
            body = export_report(report, format)
        except ExportUnavailable as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from None
        name = export_filename(report, format, run_id)
        return Response(body, media_type=FORMATS[format][0], headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/control/runs/{run_id}/steps", dependencies=[*auth, run_read])
    def get_steps(run_id: str) -> list[dict[str, Any]]:
        return [s.to_dict() for s in run_or_404(run_id).steps]

    def _lifecycle(run_id: str, action: str) -> dict[str, Any]:
        run = run_or_404(run_id)
        try:
            getattr(run, action)()
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        manager.audit.record({"event": f"run_{action}", "run_id": run_id})
        return dict(run.to_dict(include_steps=False))

    @app.post("/control/runs/{run_id}/pause", dependencies=[*auth, run_mutation])
    def pause(run_id: str) -> dict[str, Any]:
        return _lifecycle(run_id, "pause")

    @app.post("/control/runs/{run_id}/resume", dependencies=[*auth, run_mutation])
    def resume(run_id: str) -> dict[str, Any]:
        return _lifecycle(run_id, "resume")

    @app.post("/control/runs/{run_id}/stop", dependencies=[*auth, run_mutation])
    def stop(run_id: str) -> dict[str, Any]:
        return _lifecycle(run_id, "stop")

    @app.post("/control/runs/{run_id}/cancel", dependencies=[*auth, run_mutation])
    def cancel(run_id: str) -> dict[str, Any]:
        """Cooperatively cancel a run via its cancellation token (P8-06)."""
        return _lifecycle(run_id, "cancel")

    def _decide(run_id: str, step_id: str, action: str, body: DecisionBody, who: str) -> dict[str, Any]:
        run = run_or_404(run_id)
        try:
            if action == "approve":
                step = run.approve(step_id, by=who, note=body.note, inputs=body.inputs)
            else:
                step = run.reject(step_id, by=who, note=body.note)
        except KeyError:
            raise HTTPException(status_code=404, detail="step not found") from None
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return dict(step.to_dict())

    @app.post("/control/runs/{run_id}/steps/{step_id}/approve", dependencies=[*auth, run_mutation])
    def approve(run_id: str, step_id: str, body: DecisionBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        return _decide(run_id, step_id, "approve", body, _operator(x_operator))

    @app.post("/control/runs/{run_id}/steps/{step_id}/reject", dependencies=[*auth, run_mutation])
    def reject(run_id: str, step_id: str, body: DecisionBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        return _decide(run_id, step_id, "reject", body, _operator(x_operator))

    @app.post("/control/runs/{run_id}/steps/{step_id}/retry", dependencies=[*auth, run_mutation])
    def retry(run_id: str, step_id: str, body: DecisionBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        run_or_404(run_id)
        try:
            step = manager.retry(run_id, step_id, by=_operator(x_operator), inputs=body.inputs)
        except KeyError:
            raise HTTPException(status_code=404, detail="step not found") from None
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return dict(step.to_dict())

    # D2: audit history, logs, artifacts, shares, settings and keys are ADMIN+
    # for tenant-bound tokens. ``audit.read`` was removed (U-5), so the existing
    # ADMIN-level ``provider.configure`` permission is the gate for these routes.
    admin_guard = require_permission("provider.configure")

    @app.get("/control/runs/{run_id}/logs", dependencies=[*auth, admin_guard])
    def logs(run_id: str, after: int = Query(default=0, ge=0)) -> dict[str, Any]:
        run = run_or_404(run_id)
        items = [x for x in run.logs if x["seq"] >= after]
        return {"run_id": run_id, "status": run.status.value, "logs": items}

    @app.get("/control/runs/{run_id}/logs/stream", dependencies=[*auth, admin_guard])
    def log_stream(run_id: str, after: int = Query(default=0, ge=0), max_seconds: float = Query(default=30, le=300)) -> StreamingResponse:
        run = run_or_404(run_id)

        def events() -> Iterator[str]:
            cursor, deadline = after, time.monotonic() + max_seconds
            while time.monotonic() < deadline:
                items = run.wait_for_logs(cursor, timeout=1.0)
                for item in items:
                    cursor = item["seq"] + 1
                    yield f"data: {json.dumps(item, default=str)}\n\n"
                if run.finished_at and not items:
                    yield "event: end\ndata: {}\n\n"
                    return

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.get("/control/approvals", dependencies=[*auth, admin_guard])
    def approvals(run_id: str | None = None, limit: int = Query(default=100, ge=1, le=1000)) -> list[dict[str, Any]]:
        ctx = get_tenant_context()
        if ctx is None:  # legacy single-operator mode: unchanged
            return [e for e in manager.audit.tail(limit * 3, run_id) if e.get("event") == "step_decision"][:limit]
        if run_id is not None:
            run_or_404(run_id)  # D-2: a foreign run id is not confirmed
        window = limit * 3 * _TENANT_AUDIT_SCAN_FACTOR
        return [
            e for e in manager.audit.tail(window, run_id) if e.get("event") == "step_decision" and _audit_event_visible(manager, e, ctx)
        ][:limit]

    @app.get("/control/audit", dependencies=[*auth, admin_guard])
    def audit(limit: int = Query(default=200, ge=1, le=1000)) -> list[dict[str, Any]]:
        ctx = get_tenant_context()
        if ctx is None:  # legacy single-operator mode: unchanged
            return manager.audit.tail(limit)
        window = limit * _TENANT_AUDIT_SCAN_FACTOR
        return [e for e in manager.audit.tail(window) if _audit_event_visible(manager, e, ctx)][:limit]

    @app.get("/control/keys", dependencies=[*auth, require_permission("provider.configure")])
    def keys() -> dict[str, Any]:
        return {"store": "local-file", "keys": secrets.masked()}

    @app.put("/control/keys/{name}", dependencies=[*auth, require_permission("provider.configure")])
    def put_key(name: str, body: KeyBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        try:
            secrets.set(name, body.value)
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown key name") from None
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid key value") from None
        manager.audit.record({"event": "key_changed", "name": name, "by": _operator(x_operator), "cleared": not body.value.strip()})
        return {"name": name, "configured": bool(body.value.strip()), "masked": mask(body.value.strip())}

    if assistant is not None:
        _share_routes(app, manager, assistant, auth, admin_guard, share_ttl_days)
    _artifact_routes(app, manager, auth, artifacts, admin_guard)
    _schedule_routes(app, manager, auth, schedules, run_read, admin_guard)
    if clips is not None:
        _clip_routes(app, manager, auth, clips, admin_guard)

    return app


def _run_visible(run: Any, ctx: Any) -> bool:
    """Object-level check: a tenant-bound request sees only its own runs.

    Admins/owners may act on any run in their tenant; researchers/viewers
    are limited to runs they created. Legacy unbound callers keep the
    documented single-operator model and are filtered nowhere.
    """
    if getattr(run, "tenant_id", None) != ctx.tenant_id:
        return False
    if ctx.has_role(Role.ADMIN):
        return True
    owner = getattr(run, "owner_user_id", None)
    return owner is None or owner == ctx.user_id


def _resolve_run_or_404(manager: Any, run_id: str) -> Any:
    """Return the run when the caller may see it; otherwise 404 (never 403, never a bypass)."""
    try:
        run = manager.get(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="run not found") from None
    ctx = get_tenant_context()
    if ctx is not None and not _run_visible(run, ctx):
        # 404, not 403: an out-of-scope run id must not be confirmed at all.
        raise HTTPException(status_code=404, detail="run not found")
    return run


def _audit_event_visible(manager: Any, event: dict[str, Any], ctx: Any) -> bool:
    """D-2: a tenant-bound caller sees an audit event only when it belongs to its tenant.

    Run-linked events are filtered through run ownership; events without a live
    run are shown only when stamped with the caller's tenant. Anything else
    (legacy unstamped global events, foreign tenants) fails closed.
    """
    stamped = event.get("tenant_id")
    if stamped is not None and stamped != ctx.tenant_id:
        return False
    run_id = event.get("run_id")
    if run_id:
        try:
            run = manager.get(str(run_id))
        except KeyError:
            return bool(stamped == ctx.tenant_id)
        return _run_visible(run, ctx)
    return bool(stamped == ctx.tenant_id)


#: Tenant-bound audit reads scan a wider window because foreign events are filtered out.
_TENANT_AUDIT_SCAN_FACTOR = 10


def _check_tenant_permission(identity: api_tokens.TenantIdentity, permission: str) -> None:
    """Resolve a tenant-bound control token to its membership role and enforce ``permission``."""
    from deep_research.tenancy.api import build_tenant_context
    from deep_research.tenancy.db import tenancy_engine
    from deep_research.tenancy.rbac import check_permission

    if not identity.user_id:
        raise PermissionError("permission denied")
    engine = tenancy_engine()
    if engine is None:
        raise PermissionError("permission denied")
    try:
        ctx = build_tenant_context(engine, tenant_id=identity.tenant_id, user_id=identity.user_id)
    except PermissionError:
        raise
    except Exception:  # noqa: BLE001 - an unverifiable membership fails closed, never echoes driver text
        raise PermissionError("permission denied") from None
    if not check_permission(ctx.role, permission):
        raise PermissionError("permission denied")


def _clip_routes(app: FastAPI, manager: RunManager, auth: list[Any], clips: Any, admin_guard: Any) -> None:
    """Browser-extension inbox: pages/selections sent "as source". Loopback + ADMIN role only."""

    def loopback_only(request: Request) -> None:
        if (request.client.host if request.client else "") not in LOOPBACK:
            raise HTTPException(status_code=403, detail="clips are accepted from this computer only")

    # Same role check as the sibling artifact/share routes: a tenant-bound token
    # needs provider.configure (ADMIN). Legacy/untenanted tokens keep the bearer path.
    guard = [Depends(loopback_only), *auth, admin_guard]

    @app.post("/control/clips", dependencies=guard, status_code=201)
    def add_clip(body: ClipBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        try:
            item: dict[str, Any] = clips.add(body.url, body.title, body.selection, by=_operator(x_operator))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        manager.audit.record({"event": "source_clipped", "clip": item["id"], "by": item["by"]})
        return item

    @app.get("/control/clips", dependencies=guard)
    def list_clips(limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        return list(clips.list(limit))


def _artifact_routes(  # noqa: C901 - flat route table
    app: FastAPI, manager: RunManager, auth: list[Any], store: Any | None, admin_guard: Any
) -> None:
    """Save exports to the artifact store (local folder by default, S3/MinIO via ADR_S3_*)."""

    def get_store() -> Any:
        if store is not None:
            return store
        from deep_research.scale.storage import build_artifact_store
        from deep_research.tenancy.context import get_tenant_context

        ctx = get_tenant_context()
        return build_artifact_store(tenant_id=ctx.tenant_id if ctx is not None else None)

    @app.post("/control/runs/{run_id}/artifacts", dependencies=[*auth, admin_guard], status_code=201)
    def save_artifact(
        run_id: str,
        body: ArtifactBody,
        format: str = Query(default="md", pattern="^(pdf|docx|pptx|json|md|html)$"),
        x_operator: str | None = Header(default=None),
    ) -> dict[str, Any]:
        from deep_research.export import ExportUnavailable
        from deep_research.scale.storage import save_export

        report = body.report
        if report is None or get_tenant_context() is not None:
            # D-1: ownership is resolved before anything is written, even when the
            # client supplies the report body. Legacy unbound callers may still save
            # a dashboard-only report for a run this process does not hold.
            run = _resolve_run_or_404(manager, run_id)
            if report is None:
                result = run.result
                report = result.get("report") if isinstance(result, dict) else None
        if not isinstance(report, dict):
            raise HTTPException(status_code=409, detail="run has no report yet")
        try:
            info = save_export(get_store(), run_id, report, format)
        except ExportUnavailable as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from None
        except Exception as exc:  # storage unreachable: report the type only (no endpoint or credentials)
            raise HTTPException(status_code=503, detail=f"artifact store unavailable ({type(exc).__name__})") from None
        manager.audit.record(
            {"event": "artifact_saved", "run_id": run_id, "key": info["key"], "store": info["store"], "by": _operator(x_operator)}
        )
        return info

    @app.get("/control/artifacts", dependencies=[*auth, admin_guard])
    def list_artifacts(run_id: str | None = Query(default=None, pattern="^[A-Za-z0-9_-]{1,64}$")) -> list[dict[str, Any]]:
        try:
            return list(get_store().list(f"runs/{run_id}/" if run_id else ""))
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"artifact store unavailable ({type(exc).__name__})") from None

    @app.get("/control/artifacts/{key:path}", dependencies=[*auth, admin_guard])
    def get_artifact(key: str) -> Response:
        try:
            data = get_store().get(key)
        except (KeyError, ValueError):
            raise HTTPException(status_code=404, detail="artifact not found") from None
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"artifact store unavailable ({type(exc).__name__})") from None
        name = key.rsplit("/", 1)[-1]
        return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _share_routes(  # noqa: C901 - flat route table
    app: FastAPI, manager: RunManager, assistant: Any, auth: list[Any], admin_guard: Any, ttl_days: float = 7.0
) -> None:
    """Revocable read-only share links: create/list/revoke need ADMIN, viewing needs the share token."""
    from deep_research.assistant.share import SHARE_HEADERS, ShareService

    shares = ShareService(assistant, ttl_days)

    def report_for(run_id: str) -> dict[str, Any]:
        """Resolve ownership first, then share only the report stored on that run.

        SEC-07: a client-supplied ``report`` is never used; a foreign run is not
        confirmed (404) before any share is created.
        """
        run = _resolve_run_or_404(manager, run_id)
        result = run.result
        report = result.get("report") if isinstance(result, dict) else None
        if not isinstance(report, dict) or not report.get("content"):
            raise HTTPException(status_code=409, detail="run has no report to share")
        return report

    @app.post("/control/runs/{run_id}/shares", dependencies=[*auth, admin_guard], status_code=201)
    def create_share(run_id: str, body: ShareBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
            raise HTTPException(status_code=422, detail="invalid run id")
        info, token = shares.create(run_id, report_for(run_id), expires_in_days=body.expires_in_days)
        manager.audit.record(
            {
                "event": "share_created",
                "share_id": info["id"],
                "run_id": run_id,
                "expires_at": info["expires_at"],
                "by": _operator(x_operator),
            }
        )
        return {
            **info,
            # A-16: the fragment URL is the default `path`. The token lives in
            # the URL fragment only, so it never reaches a server or an access
            # log; the same-origin bootstrap page exchanges it for the report.
            "path": f"/share/{info['id']}?frag=1#token={token}",
            # Alias retained for existing dashboard clients that read the
            # dedicated field directly (same fragment URL as `path`).
            "fragment_path": f"/share/{info['id']}?frag=1#token={token}",
            # Explicit compatibility key for clients that still need the
            # legacy query-string form (token IS sent to the server in it).
            "legacy_path": f"/share/{info['id']}?token={token}",
        }

    @app.get("/control/shares", dependencies=[*auth, admin_guard])
    def list_shares(run_id: str | None = None) -> list[dict[str, Any]]:
        return list(shares.list(run_id))

    @app.post("/control/shares/{share_id}/revoke", dependencies=[*auth, admin_guard])
    def revoke_share(share_id: str, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        try:
            info = shares.revoke(share_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="share not found") from None
        manager.audit.record({"event": "share_revoked", "share_id": share_id, "by": _operator(x_operator)})
        return dict(info)

    @app.get("/share/{share_id}", include_in_schema=False)
    def view_share(
        share_id: str,
        token: str = Query(default="", max_length=128),
        x_share_token: str | None = Header(default=None, max_length=128),
        frag: int = Query(default=0),
        view: int = Query(default=0),
    ) -> Response:
        # Preferred path: token arrives in a header from the fragment bootstrap
        # page, never in a URL. The legacy query parameter still works.
        supplied = x_share_token or token
        if frag and not supplied and not view:
            info = shares.info(share_id)
            if info is None or not info.get("active"):
                return Response("Share link not found or revoked.", status_code=404, media_type="text/plain", headers=SHARE_HEADERS)
            bootstrap_headers = dict(SHARE_HEADERS)
            bootstrap_headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
            return HTMLResponse(_FRAGMENT_BOOTSTRAP, headers=bootstrap_headers)
        if view and not x_share_token:
            return Response("Share link not found or revoked.", status_code=404, media_type="text/plain", headers=SHARE_HEADERS)
        html = shares.open(share_id, supplied)
        if html is None:
            return Response("Share link not found or revoked.", status_code=404, media_type="text/plain", headers=SHARE_HEADERS)
        return HTMLResponse(html, headers=SHARE_HEADERS)


class ScheduleBody(BaseModel):
    """``POST /control/schedules``: wall-clock cadence in ``timezone`` (Mon=0 for ``weekday``)."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    query: str = Field(max_length=8000)
    frequency: str = Field(max_length=16)
    minute: int
    hour: int | None = None
    weekday: int | None = None
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    enabled: bool = True


class SchedulePatchBody(BaseModel):
    """``PATCH /control/schedules/{id}``: only the fields that are sent change."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=200)
    query: str | None = Field(default=None, max_length=8000)
    frequency: str | None = Field(default=None, max_length=16)
    minute: int | None = None
    hour: int | None = None
    weekday: int | None = None
    timezone: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None


def _schedule_tenant() -> tuple[str, Any]:
    """Tenant for schedule rows: the verified context, else the legacy sentinel (never a client field)."""
    from deep_research.persistence.pg_store import LEGACY_TENANT_ID
    from deep_research.tenancy.context import tenant_binding_required

    ctx = get_tenant_context()
    if ctx is not None:
        return ctx.tenant_id, ctx
    if tenant_binding_required():
        raise HTTPException(status_code=403, detail=PERMISSION_DENIED_DETAIL)
    return LEGACY_TENANT_ID, None


class _ScheduleHandlers:
    """Handlers behind ``/control/schedules`` (kept out of the route table for readability)."""

    def __init__(self, manager: RunManager, schedules: Any | None) -> None:
        self.manager = manager
        self._store = schedules

    def store(self) -> Any:
        from deep_research.control.schedules_store import ScheduleStore, ScheduleStoreUnavailable

        if self._store is None:
            try:
                self._store = ScheduleStore.from_env()
            except ScheduleStoreUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)[:200]) from None
        return self._store

    def audit(self, event: str, schedule_id: str, ctx: Any, operator: str, **extra: Any) -> None:
        entry: dict[str, Any] = {"event": event, "schedule_id": schedule_id, "by": operator, **extra}
        if ctx is not None:
            entry["tenant_id"] = ctx.tenant_id
        self.manager.audit.record(entry)

    @staticmethod
    def found(item: Any) -> Any:
        if item is None:
            # 404 for a missing id and for another tenant's id alike: never confirm it exists.
            raise HTTPException(status_code=404, detail="schedule not found")
        return item

    def write(self, action: Any) -> Any:
        """Run a store write; map duplicate names to 409 and validation errors to 422."""
        from deep_research.control.schedules_store import DuplicateScheduleName

        try:
            return action()
        except DuplicateScheduleName as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    def create(self, body: ScheduleBody, operator: str) -> dict[str, Any]:
        from deep_research.control.schedules_store import ScheduleSpec

        tenant, ctx = _schedule_tenant()
        item = self.write(lambda: self.store().create(tenant, ScheduleSpec(**body.model_dump())))
        self.audit("schedule_created", item.id, ctx, operator, frequency=item.frequency, enabled=item.enabled)
        return dict(item.to_dict())

    def update(self, schedule_id: str, body: SchedulePatchBody, operator: str) -> dict[str, Any]:
        tenant, ctx = _schedule_tenant()
        changes = body.model_dump(exclude_unset=True)
        nulls = [k for k in ("name", "query", "frequency", "minute", "timezone", "enabled") if k in changes and changes[k] is None]
        if nulls:
            raise HTTPException(status_code=422, detail=f"{nulls[0]} must not be null")
        item = self.found(self.write(lambda: self.store().update(tenant, schedule_id, **changes)))
        self.audit("schedule_updated", item.id, ctx, operator, fields=sorted(changes))
        return dict(item.to_dict())

    def delete(self, schedule_id: str, operator: str) -> dict[str, Any]:
        tenant, ctx = _schedule_tenant()
        if not self.store().delete(tenant, schedule_id):
            raise HTTPException(status_code=404, detail="schedule not found")
        self.audit("schedule_deleted", schedule_id, ctx, operator)
        return {"schedule_id": schedule_id, "deleted": True}

    def run_now(self, schedule_id: str, operator: str) -> dict[str, Any]:
        from datetime import datetime, timezone

        from deep_research.control.scheduler import run_params

        tenant, ctx = _schedule_tenant()
        item = self.found(self.store().get(tenant, schedule_id))
        tenant_kwargs: dict[str, Any] = {}
        if ctx is not None:
            tenant_kwargs = {"tenant_id": ctx.tenant_id, "owner_user_id": ctx.user_id}
        run = self.manager.create(run_params(item), **tenant_kwargs)
        self.store().record_result(tenant, item.id, run.run_id, "started", datetime.now(timezone.utc))
        self.audit("schedule_run_now", item.id, ctx, operator, run_id=run.run_id)
        return {"schedule_id": item.id, "run_id": run.run_id}


def _schedule_routes(app: FastAPI, manager: RunManager, auth: list[Any], schedules: Any | None, read_guard: Any, write_guard: Any) -> None:
    """Scheduled research (table 0009). Reads: research.read; writes and run-now: ADMIN (provider.configure)."""
    h = _ScheduleHandlers(manager, schedules)

    @app.get("/control/schedules", dependencies=[*auth, read_guard])
    def list_schedules() -> list[dict[str, Any]]:
        tenant, _ctx = _schedule_tenant()
        return [s.to_dict() for s in h.store().list(tenant)]

    @app.post("/control/schedules", dependencies=[*auth, write_guard], status_code=201)
    def create_schedule(body: ScheduleBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        return h.create(body, _operator(x_operator))

    @app.get("/control/schedules/{schedule_id}", dependencies=[*auth, read_guard])
    def get_schedule(schedule_id: str) -> dict[str, Any]:
        tenant, _ctx = _schedule_tenant()
        return dict(h.found(h.store().get(tenant, schedule_id)).to_dict())

    @app.patch("/control/schedules/{schedule_id}", dependencies=[*auth, write_guard])
    def update_schedule(schedule_id: str, body: SchedulePatchBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        return h.update(schedule_id, body, _operator(x_operator))

    @app.delete("/control/schedules/{schedule_id}", dependencies=[*auth, write_guard])
    def delete_schedule(schedule_id: str, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        return h.delete(schedule_id, _operator(x_operator))

    @app.post("/control/schedules/{schedule_id}/run-now", dependencies=[*auth, write_guard], status_code=201)
    def run_schedule_now(schedule_id: str, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        return h.run_now(schedule_id, _operator(x_operator))
