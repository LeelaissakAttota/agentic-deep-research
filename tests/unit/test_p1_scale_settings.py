"""RT-3: ScaleSettings stays a class and reads the environment on each call."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from deep_research.persistence.contracts import PersistenceError
from deep_research.persistence.factory import build_session_repository, open_repository
from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository
from deep_research.scale.config import ScaleSettings, backend_status

_PG_URL = "postgresql://fake-user:fake-not-a-secret@fake.invalid:5432/fakedb"


def _accepts_scale_settings(scale: ScaleSettings) -> ScaleSettings:
    """Runtime stand-in for the annotation mypy already accepts in src."""
    return scale


def test_scale_settings_is_class() -> None:
    import deep_research.scale.config as scale_config

    assert isinstance(ScaleSettings, type)
    assert "_LazySettings" not in vars(scale_config)
    fresh = ScaleSettings()
    assert isinstance(fresh, ScaleSettings)
    assert type(fresh) is ScaleSettings
    assert fresh is not ScaleSettings()
    custom = ScaleSettings(_env_file=None, redis_url="redis://fake.invalid/0")  # type: ignore[call-arg]
    assert custom.secret("redis_url") == "redis://fake.invalid/0"
    assert _accepts_scale_settings(custom) is custom


def test_scale_settings_per_call_env(monkeypatch: pytest.MonkeyPatch) -> None:
    first = ScaleSettings()
    assert first.database_url is None
    monkeypatch.setenv("ADR_DATABASE_URL", _PG_URL)
    second = ScaleSettings()
    assert second is not first
    assert second.secret("database_url") == _PG_URL
    assert first.database_url is None
    monkeypatch.delenv("ADR_DATABASE_URL")
    third = ScaleSettings()
    assert third.database_url is None
    assert second.secret("database_url") == _PG_URL


def test_settings_type_and_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    import deep_research.core.config as config

    # Compare against the class object on the live module. test_config reloads that module,
    # so a Settings name captured at import time can be a different class object.
    assert type(config.settings) is config.Settings
    assert isinstance(config.settings, config.Settings)
    assert "_LazySettings" not in vars(config)
    original_name = config.settings.app_name
    monkeypatch.setenv("DEEP_RESEARCH_APP_NAME", "ReloadedFakeName")
    reloaded = config.Settings()
    assert reloaded.app_name == "ReloadedFakeName"
    assert config.settings is not reloaded
    assert config.settings.app_name == original_name


def _install_sqlalchemy_stub(monkeypatch: pytest.MonkeyPatch, *, driver_error: str | None = None) -> list[str]:
    """Let the real PG adapter construct an engine object without the optional driver or a connection."""
    engines: list[str] = []

    class _SQLAlchemyError(Exception):
        pass

    class _OperationalError(_SQLAlchemyError):
        def __init__(self, statement: object = None, params: object = None, orig: object = None) -> None:
            super().__init__(str(orig))
            self.statement = statement
            self.params = params
            self.orig = orig

    def _create_engine(url: str, **_kwargs: object) -> object:
        engines.append(url)
        return object()

    def _make_url(url: str) -> Any:
        scheme, rest = url.split("://", 1)
        userinfo, separator, hostpart = rest.rpartition("@")
        if not separator:
            hostpart = rest
            password = None
        else:
            password = userinfo.split(":", 1)[1] if ":" in userinfo else None
        host = hostpart.split("/", 1)[0].split(":")[0]
        database = hostpart.split("/", 1)[1] if "/" in hostpart else None
        return types.SimpleNamespace(drivername=scheme, host=host, database=database, password=password)

    class _Meta:
        def create_all(self, _bind: object) -> None:
            if driver_error is not None:
                raise _OperationalError("CONNECT", {}, Exception(driver_error))

    class _Column:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

    class _Table:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

    exc_mod = types.ModuleType("sqlalchemy.exc")
    exc_mod.SQLAlchemyError = _SQLAlchemyError  # type: ignore[attr-defined]
    exc_mod.OperationalError = _OperationalError  # type: ignore[attr-defined]
    engine_mod = types.ModuleType("sqlalchemy.engine")
    engine_mod.make_url = _make_url  # type: ignore[attr-defined]
    fake = types.ModuleType("sqlalchemy")
    fake.__path__ = []  # type: ignore[attr-defined]
    fake.__package__ = "sqlalchemy"
    fake.create_engine = _create_engine  # type: ignore[attr-defined]
    fake.MetaData = _Meta  # type: ignore[attr-defined]
    fake.Table = _Table  # type: ignore[attr-defined]
    fake.Column = _Column  # type: ignore[attr-defined]
    fake.String = lambda *_args, **_kwargs: object()  # type: ignore[attr-defined]
    fake.Integer = object()  # type: ignore[attr-defined]
    fake.Text = object()  # type: ignore[attr-defined]
    fake.exc = exc_mod  # type: ignore[attr-defined]
    fake.engine = engine_mod  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sqlalchemy", fake)
    monkeypatch.setitem(sys.modules, "sqlalchemy.exc", exc_mod)
    monkeypatch.setitem(sys.modules, "sqlalchemy.engine", engine_mod)
    return engines


def test_factory_follows_env_to_sqlalchemy(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    engines = _install_sqlalchemy_stub(monkeypatch)
    monkeypatch.setenv("ADR_DATABASE_URL", _PG_URL)
    unused = tmp_path / "not-created"
    built = build_session_repository(unused)
    opened = open_repository(ScaleSettings().secret("database_url"))
    assert isinstance(built, SQLAlchemyResearchRepository)
    assert isinstance(opened, SQLAlchemyResearchRepository)
    assert type(built) is SQLAlchemyResearchRepository
    assert type(opened) is SQLAlchemyResearchRepository
    for repo in (built, opened):
        assert repo.url.startswith("postgresql+psycopg://")
        assert "fake.invalid" in repo.url
    assert len(engines) == 2
    assert all(url.startswith("postgresql+psycopg://") and "fake.invalid" in url for url in engines)
    assert not unused.exists()


_SECRET_CASES = [
    pytest.param(
        "fake-not-a-secret",
        "postgresql://fake-user:fake-not-a-secret@fake.invalid/fakedb",
        "redis://fake-user:fake-not-a-secret@fake.invalid/0",
        "bolt://fake-user:fake-not-a-secret@fake.invalid:7687",
        "https://fake-user:fake-not-a-secret@fake.invalid:4318/v1/traces",
        id="user-pw",
    ),
    pytest.param(
        "fake-not-a-secret",
        "postgresql://:fake-not-a-secret@fake.invalid/fakedb",
        "redis://:fake-not-a-secret@fake.invalid/0",
        "bolt://:fake-not-a-secret@fake.invalid:7687",
        "https://:fake-not-a-secret@fake.invalid:4318/v1/traces",
        id="colon-pw",
    ),
    pytest.param(
        "p@ss:not-real",
        "postgresql://fake-user:p@ss:not-real@fake.invalid/fakedb",
        "redis://fake-user:p@ss:not-real@fake.invalid/0",
        "bolt://fake-user:p@ss:not-real@fake.invalid:7687",
        "https://fake-user:p@ss:not-real@fake.invalid:4318/v1/traces",
        id="pw-at-colon",
    ),
]


def _persistence_error(monkeypatch: pytest.MonkeyPatch, database_url: str, password: str) -> PersistenceError:
    _install_sqlalchemy_stub(monkeypatch, driver_error=f"driver reported {password} for {database_url}")
    repo = SQLAlchemyResearchRepository(database_url)
    with pytest.raises(PersistenceError) as caught:
        repo.initialize()
    return caught.value


def _text_without_password(password: str, *blobs: str) -> None:
    for blob in blobs:
        assert password not in blob


@pytest.mark.parametrize(("password", "database_url", "redis_url", "neo4j_uri", "otel_endpoint"), _SECRET_CASES)
def test_no_credential_leaks(
    monkeypatch: pytest.MonkeyPatch,
    password: str,
    database_url: str,
    redis_url: str,
    neo4j_uri: str,
    otel_endpoint: str,
) -> None:
    scale = ScaleSettings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=database_url,
        redis_url=redis_url,
        neo4j_uri=neo4j_uri,
        neo4j_password=password,
        s3_secret_key=password,
        otel_endpoint=otel_endpoint,
    )
    rendered = repr(scale)
    status = json.dumps(backend_status(scale, probe=False))
    _text_without_password(password, rendered, str(scale), status)
    assert "bolt://[REDACTED]@" in rendered
    assert "https://[REDACTED]@" in rendered
    error = _persistence_error(monkeypatch, database_url, password)
    _text_without_password(password, str(error), repr(error), error.message, json.dumps(error.details))
    assert error.error_code == "persistence_initialization_failed"
    assert "fake.invalid" in error.message
