"""ADR_REQUIRE_PG=1 converts PG test skips into failures."""

from __future__ import annotations

import pytest

from pg_gate import pg_importorskip, pg_skip

Failed = pytest.fail.Exception


def test_pg_skip_fails_when_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_REQUIRE_PG", "1")
    with pytest.raises(Failed):
        pg_skip("no database")


def test_pg_skip_skips_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_REQUIRE_PG", raising=False)
    with pytest.raises(pytest.skip.Exception):
        pg_skip("no database")


def test_pg_importorskip_fails_on_missing_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADR_REQUIRE_PG", "1")
    with pytest.raises(Failed):
        pg_importorskip("__definitely_missing_module__")
