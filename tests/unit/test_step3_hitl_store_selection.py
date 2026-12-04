"""Step 3: HITL store selection. File by default; postgres fails closed without its tables."""

from __future__ import annotations

from pathlib import Path

import pytest

from deep_research.control.pg_state import HitlStoreUnavailable, build_hitl_engine
from deep_research.control.runtime import AuditLog, ControlSettings
from deep_research.control.service import DeepResearchControl
from deep_research.core.config import Settings


def test_default_store_is_file(tmp_path: Path) -> None:
    ctl = DeepResearchControl(Settings(_env_file=None), config_dir=tmp_path, with_queue=False)
    assert isinstance(ctl.manager.settings, ControlSettings)
    assert isinstance(ctl.manager.audit, AuditLog)


def test_postgres_store_without_url_fails_closed() -> None:
    with pytest.raises(HitlStoreUnavailable, match="requires ADR_DATABASE_URL"):
        build_hitl_engine(None)


def test_postgres_store_unreachable_never_leaks_the_url() -> None:
    with pytest.raises(HitlStoreUnavailable) as info:
        build_hitl_engine("postgresql://user:s3cret@127.0.0.1:1/x?connect_timeout=1")
    assert "s3cret" not in str(info.value)
    assert info.value.__cause__ is None


def test_postgres_store_without_migration_fails_closed(pg_schema, pg_test_url: str) -> None:
    _engine, schema = pg_schema
    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"  # empty schema: no 0006b tables
    with pytest.raises(HitlStoreUnavailable, match="0006b_hitl_state"):
        build_hitl_engine(url)


def test_control_service_selects_postgres_and_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("deep_research.scale.config.ScaleSettings.secret", lambda self, name: "")
    with pytest.raises(HitlStoreUnavailable):
        DeepResearchControl(Settings(_env_file=None, hitl_store="postgres"), config_dir=tmp_path, with_queue=False)
