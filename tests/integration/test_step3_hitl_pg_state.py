"""Step 3 (0006b, NEEDS APPROVAL): HITL approval state survives a restart in PostgreSQL."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

sa = pytest.importorskip("sqlalchemy")

from deep_research.control.pg_state import PgAuditLog, PgControlSettings, build_hitl_engine  # noqa: E402
from deep_research.control.runtime import ControlRun, DecisionKind  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _migrated_url(pg_test_url: str, schema: str) -> str:
    from alembic import command
    from alembic.config import Config

    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    prev = os.environ.get("ADR_DATABASE_URL")
    os.environ["ADR_DATABASE_URL"] = url
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ADR_DATABASE_URL", None)
        else:
            os.environ["ADR_DATABASE_URL"] = prev
    return url


def test_settings_and_decisions_survive_restart(pg_schema, pg_test_url: str) -> None:
    _engine, schema = pg_schema
    url = _migrated_url(pg_test_url, schema)

    engine = build_hitl_engine(url)
    settings, audit = PgControlSettings(engine), PgAuditLog(engine)
    assert settings.load()["auto_approve_low_risk"] is False
    assert settings.update(approval_mode=True, auto_approve_low_risk=True, bogus=True) == {
        "approval_mode": True, "auto_approve_low_risk": True}
    # A real human approval through ControlRun writes its decision to PostgreSQL.
    run = ControlRun("run-abc", {"objective": "x"}, settings={"approval_mode": True, "auto_approve_low_risk": False},
                     audit=audit, approval_mode=True)
    result: list[object] = []
    worker = threading.Thread(target=lambda: result.append(run.gate("fetch", "Fetch page", {"url": "u"})))
    worker.start()
    deadline = time.monotonic() + 10
    while not run.steps and time.monotonic() < deadline:
        time.sleep(0.02)
    run.approve(run.steps[0].step_id, by="op", note="ok")
    worker.join(timeout=10)
    assert result and result[0][1].approved  # type: ignore[index]
    audit.record({"event": "key_changed", "name": "openrouter_api_key", "by": "op", "cleared": False})
    engine.dispose()

    # "Restart": a brand-new engine/store sees the same state.
    engine2 = build_hitl_engine(url)
    try:
        assert PgControlSettings(engine2).load() == {"approval_mode": True, "auto_approve_low_risk": True}
        tail = PgAuditLog(engine2).tail(10)
        assert [e["event"] for e in tail][:2] == ["key_changed", "step_decision"]
        decision = PgAuditLog(engine2).tail(10, run_id="run-abc")[0]
        assert decision["decision"] == DecisionKind.MANUAL.value and decision["by"] == "op"
        assert all("value" not in e for e in tail)
    finally:
        engine2.dispose()


def test_audit_is_append_only_for_the_app_role(pg_schema, pg_test_url: str) -> None:
    engine, schema = pg_schema
    _migrated_url(pg_test_url, schema)
    with engine.connect() as conn:
        def priv(table: str, p: str) -> bool:
            return bool(conn.execute(sa.text("SELECT has_table_privilege('adr_app', :t, :p)"),
                                     {"t": table, "p": p}).scalar())

        assert priv("adr_hitl_audit", "INSERT") and priv("adr_hitl_audit", "SELECT")
        assert not priv("adr_hitl_audit", "UPDATE") and not priv("adr_hitl_audit", "DELETE")
        assert priv("adr_control_settings", "UPDATE") and not priv("adr_control_settings", "DELETE")
