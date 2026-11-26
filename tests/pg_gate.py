"""PG test gates: ADR_REQUIRE_PG=1 turns skips into failures."""

from __future__ import annotations

import importlib
import os
from typing import Any

import pytest


def _required() -> bool:
    return os.environ.get("ADR_REQUIRE_PG") == "1"


def pg_importorskip(name: str) -> Any:
    """Import a PG dependency, or skip/fail according to ADR_REQUIRE_PG."""
    try:
        return importlib.import_module(name)
    except ImportError:
        if _required():
            pytest.fail(f"{name} is required when ADR_REQUIRE_PG=1")
        pytest.skip(f"{name} is not installed")


def pg_skip(reason: str) -> None:
    """Skip a PG-dependent test, or fail it when ADR_REQUIRE_PG=1."""
    if _required():
        pytest.fail(f"{reason} (ADR_REQUIRE_PG=1)")
    pytest.skip(reason)
