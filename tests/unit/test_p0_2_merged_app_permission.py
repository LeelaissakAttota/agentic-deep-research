"""P0-2.0 / D7 / F-09: merged-app 403 contract (FINAL status + body).

A single shared ``PermissionError`` handler yields one generic body on every
route, whether it lives on the research app or a mounted control app. The exact
exception text (paths, tenant ids, driver text) is never echoed.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deep_research.api.error_handlers import PERMISSION_DENIED_DETAIL, install_error_handlers

_SECRET = "never-echo-this-permission-detail"
_BODY = {"detail": PERMISSION_DENIED_DETAIL}


def _merged_app() -> FastAPI:
    app = FastAPI(title="merged")
    install_error_handlers(app)

    @app.get("/research/{session_id}")
    async def _research(session_id: str) -> None:
        raise PermissionError(13, "Permission denied", f"/srv/{_SECRET}:{session_id}")

    control = FastAPI(title="control")
    install_error_handlers(control)

    @control.get("/control/runs/{run_id}")
    async def _control(run_id: str) -> None:
        raise PermissionError(f"cross-tenant resource access denied {_SECRET} {run_id}")

    app.mount("/control-app", control)
    return app


def test_permission_denied_constant_is_generic() -> None:
    assert PERMISSION_DENIED_DETAIL == "permission denied"


def test_single_permission_error_handler_registered() -> None:
    app = _merged_app()
    assert app.exception_handlers[PermissionError] is not None
    # one handler object shared by name across the app (not per-route duplicates)
    assert app.exception_handlers[PermissionError].__name__ == "_permission_denied"


def test_merged_app_research_route_final_403_body() -> None:
    client = TestClient(_merged_app(), raise_server_exceptions=False)
    resp = client.get(f"/research/{_SECRET}")
    assert resp.status_code == 403
    assert resp.json() == _BODY
    assert _SECRET not in resp.text


def test_merged_app_control_route_final_403_body() -> None:
    client = TestClient(_merged_app(), raise_server_exceptions=False)
    resp = client.get(f"/control-app/control/runs/{_SECRET}")
    assert resp.status_code == 403
    assert resp.json() == _BODY
    assert _SECRET not in resp.text


def test_openapi_documents_403_permission_denied() -> None:
    app = _merged_app()
    schema = app.openapi()
    assert schema["paths"], "expected documented paths"
    for path_item in schema["paths"].values():
        for operation in path_item.values():
            responses = operation.get("responses", {})
            assert "403" in responses, f"missing 403 in {operation}"
            assert responses["403"]["description"] == "permission denied"
