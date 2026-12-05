"""OpenAPI contract: snapshots match the live apps, paths stay in sync, no secret defaults."""

from __future__ import annotations

import json
import re
import runpy
from pathlib import Path
from typing import Any, Iterator

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "api"
NAMES = ("openapi.json", "control_openapi.json")
FIX_COMMAND = "uv run python scripts/export_openapi.py"
EV: dict[str, Any] = runpy.run_path(str(ROOT / "scripts" / "export_openapi.py"), run_name="openapi_contract_test")

_PLACEHOLDERS = frozenset({"", "placeholder", "example", "changeme", "redacted", "none", "null", "<token>", "<key>", "<secret>", "xxx"})
_SECRET_WORD = re.compile(r"token|password|secret|api[_-]?key|credential", re.IGNORECASE)
_TOKENISH = re.compile(r"(?:sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{10,}|Bearer\s+\S+|[A-Za-z0-9_-]{24,})")


def _committed(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def _secret_offenders(node: Any, path: str = "") -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}/{key}"
            if key in {"default", "example", "examples", "value"} and isinstance(value, str):
                text = value.strip()
                if text.lower() not in _PLACEHOLDERS and (_SECRET_WORD.search(text) or _TOKENISH.fullmatch(text)):
                    yield f"{here}={value!r}"
            yield from _secret_offenders(value, here)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _secret_offenders(value, f"{path}/{index}")


@pytest.mark.parametrize("name", NAMES)
def test_snapshot_matches_freshly_generated_schema(name: str) -> None:
    generated = EV["render"](EV["build_schemas"]()[name])
    committed = _committed(name)
    assert committed == generated, f"{name} is stale; run: {FIX_COMMAND}\n" + EV["diff_summary"](committed, generated, name)


@pytest.mark.parametrize("name", NAMES)
def test_snapshot_paths_match_live_app_both_directions(name: str) -> None:
    live = EV["build_schemas"]()[name]
    snapshot = json.loads(_committed(name))
    assert set(snapshot["paths"]) == set(live["paths"])
    for path in snapshot["paths"]:
        assert set(snapshot["paths"][path]) == set(live["paths"][path]), path
    if name == "openapi.json":
        from deep_research.api import main as api_main

        assert set(snapshot["paths"]) == set(api_main.app.openapi()["paths"])


@pytest.mark.parametrize("name", NAMES)
def test_schema_has_no_secret_looking_defaults(name: str) -> None:
    offenders = list(_secret_offenders(json.loads(_committed(name))))
    assert not offenders, f"secret-looking defaults in {name}: {offenders}"
