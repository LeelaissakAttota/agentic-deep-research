"""Bearer-protected FastAPI control API (bind to 127.0.0.1 only)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from deep_research.api.error_handlers import install_error_handlers
from deep_research.security import api_tokens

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
    report: dict[str, Any] | None = None  # for runs only kept by the dashboard (not in this API's memory)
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
    auth = [Depends(require_token)]

    def run_or_404(run_id: str) -> Any:
        try:
            return manager.get(run_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="run not found") from None

    @app.get("/control/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": title}

    @app.get("/control/settings", dependencies=[*auth, require_permission("provider.configure")])
    def get_settings() -> dict[str, bool]:
        return manager.settings.load()

    @app.put("/control/settings", dependencies=[*auth, require_permission("provider.configure")])
    def put_settings(body: SettingsBody, x_operator: str | None = Header(default=None)) -> dict[str, bool]:
        updated = manager.settings.update(
            approval_mode=body.approval_mode, auto_approve_low_risk=body.auto_approve_low_risk
        )
        manager.audit.record({"event": "settings_changed", "by": _operator(x_operator), **updated})
        return updated

    # D2: every tenant-bound run mutation needs RESEARCHER+. The legacy admin
    # token and untenanted scoped tokens keep the bearer-scope path unchanged.
    run_mutation = require_permission("research.create")

    @app.post("/control/runs", dependencies=[*auth, run_mutation], status_code=201)
    def create_run(body: RunBody) -> dict[str, Any]:
        return manager.create(body.params, approval_mode=body.approval_mode).to_dict()

    @app.get("/control/runs", dependencies=auth)
    def list_runs() -> list[dict[str, Any]]:
        return [r.to_dict(include_steps=False) for r in manager.list()]

    @app.get("/control/runs/{run_id}", dependencies=auth)
    def get_run(run_id: str) -> dict[str, Any]:
        return dict(run_or_404(run_id).to_dict())

    @app.get("/control/runs/{run_id}/export", dependencies=auth)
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

    @app.get("/control/runs/{run_id}/steps", dependencies=auth)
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
        return [e for e in manager.audit.tail(limit * 3, run_id) if e.get("event") == "step_decision"][:limit]

    @app.get("/control/audit", dependencies=[*auth, admin_guard])
    def audit(limit: int = Query(default=200, ge=1, le=1000)) -> list[dict[str, Any]]:
        return manager.audit.tail(limit)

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
        manager.audit.record({"event": "key_changed", "name": name, "by": _operator(x_operator),
                              "cleared": not body.value.strip()})
        return {"name": name, "configured": bool(body.value.strip()), "masked": mask(body.value.strip())}

    if assistant is not None:
        _share_routes(app, manager, assistant, auth, admin_guard, share_ttl_days)
    _artifact_routes(app, manager, auth, artifacts, admin_guard)
    if clips is not None:
        _clip_routes(app, manager, auth, clips)

    return app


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


def _clip_routes(app: FastAPI, manager: RunManager, auth: list[Any], clips: Any) -> None:
    """Browser-extension inbox: pages/selections sent "as source". Loopback clients only."""

    def loopback_only(request: Request) -> None:
        if (request.client.host if request.client else "") not in LOOPBACK:
            raise HTTPException(status_code=403, detail="clips are accepted from this computer only")

    guard = [Depends(loopback_only), *auth]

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
    def save_artifact(run_id: str, body: ArtifactBody, format: str = Query(default="md", pattern="^(pdf|docx|pptx|json|md|html)$"),
                      x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        from deep_research.export import ExportUnavailable
        from deep_research.scale.storage import save_export

        report = body.report
        if report is None:
            try:
                result = manager.get(run_id).result
            except KeyError:
                raise HTTPException(status_code=404, detail="run not found") from None
            report = result.get("report") if isinstance(result, dict) else None
        if not isinstance(report, dict):
            raise HTTPException(status_code=409, detail="run has no report yet")
        try:
            info = save_export(get_store(), run_id, report, format)
        except ExportUnavailable as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from None
        except Exception as exc:  # storage unreachable: report the type only (no endpoint or credentials)
            raise HTTPException(status_code=503, detail=f"artifact store unavailable ({type(exc).__name__})") from None
        manager.audit.record({"event": "artifact_saved", "run_id": run_id, "key": info["key"], "store": info["store"],
                              "by": _operator(x_operator)})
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

    def report_for(run_id: str, body: ShareBody) -> dict[str, Any]:
        try:
            result = manager.get(run_id).result
        except KeyError:
            result = None
        report = result.get("report") if isinstance(result, dict) else None
        if not isinstance(report, dict):
            report = body.report
        if not isinstance(report, dict) or not report.get("content"):
            raise HTTPException(status_code=409, detail="run has no report to share")
        return report

    @app.post("/control/runs/{run_id}/shares", dependencies=[*auth, admin_guard], status_code=201)
    def create_share(run_id: str, body: ShareBody, x_operator: str | None = Header(default=None)) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
            raise HTTPException(status_code=422, detail="invalid run id")
        info, token = shares.create(run_id, report_for(run_id, body), expires_in_days=body.expires_in_days)
        manager.audit.record({"event": "share_created", "share_id": info["id"], "run_id": run_id, "expires_at": info["expires_at"],
                              "by": _operator(x_operator)})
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
                return Response("Share link not found or revoked.", status_code=404,
                                media_type="text/plain", headers=SHARE_HEADERS)
            bootstrap_headers = dict(SHARE_HEADERS)
            bootstrap_headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
            return HTMLResponse(_FRAGMENT_BOOTSTRAP, headers=bootstrap_headers)
        if view and not x_share_token:
            return Response("Share link not found or revoked.", status_code=404, media_type="text/plain",
                            headers=SHARE_HEADERS)
        html = shares.open(share_id, supplied)
        if html is None:
            return Response("Share link not found or revoked.", status_code=404, media_type="text/plain",
                            headers=SHARE_HEADERS)
        return HTMLResponse(html, headers=SHARE_HEADERS)
