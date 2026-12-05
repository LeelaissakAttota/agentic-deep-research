"""Export normalized OpenAPI snapshots for both FastAPI apps (offline, no DB or secrets).

Usage:
    uv run python scripts/export_openapi.py            # write docs/api/*.json
    uv run python scripts/export_openapi.py --check    # verify committed snapshots

The research app is the module-level app in ``deep_research.api.main``. The control API is a
separate app built by ``deep_research.control.api.build_control_app`` with file-backed stores
and placeholder assistant/clip services: schema generation never touches a database, a network
socket or an environment secret.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

# Pin config before importing any deep_research module: no developer .env, stable info block.
os.environ["DEEP_RESEARCH_DISABLE_DOTENV"] = "1"
os.environ["DEEP_RESEARCH_APP_NAME"] = "Agentic Deep Research"
os.environ["DEEP_RESEARCH_VERSION"] = "1.2.0"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DOCS = ROOT / "docs" / "api"
FIX_COMMAND = "uv run python scripts/export_openapi.py"
SNAPSHOTS = ("openapi.json", "control_openapi.json")


def build_schemas() -> dict[str, dict[str, Any]]:
    """Return a fresh OpenAPI dict for each app, built without a real DB or env secrets."""
    from deep_research.api.main import app as research_app
    from deep_research.control.api import build_control_app
    from deep_research.control.service import DeepResearchControl
    from deep_research.core.config import Settings

    with tempfile.TemporaryDirectory(prefix="adr-openapi-") as tmp:
        control = DeepResearchControl(
            Settings(_env_file=None, research_mode="offline", hitl_store="file"),
            config_dir=Path(tmp),
            with_queue=False,
        )
        control_app = build_control_app(
            control.manager,
            control.secrets,
            admin_token="t" * 32,  # throwaway value, never present in the schema
            title="deep-research",
            assistant=object(),  # routes only close over it; no store is opened for schema export
            clips=object(),
        )
        return {"openapi.json": research_app.openapi(), "control_openapi.json": control_app.openapi()}


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, sort_keys=True, indent=2) + "\n"


def diff_summary(committed: str, generated: str, name: str) -> str:
    lines = list(
        difflib.unified_diff(
            committed.splitlines(),
            generated.splitlines(),
            fromfile=f"committed/{name}",
            tofile=f"generated/{name}",
            lineterm="",
        )
    )
    shown = "\n".join(lines[:60])
    return shown + (f"\n... ({len(lines) - 60} more diff lines)" if len(lines) > 60 else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if committed snapshots differ")
    parser.add_argument("--out-dir", type=Path, default=DOCS)
    args = parser.parse_args(argv)

    schemas = build_schemas()
    if args.check:
        problems: list[str] = []
        for name, schema in schemas.items():
            path = args.out_dir / name
            if not path.is_file():
                problems.append(f"missing snapshot: {path}")
                continue
            committed = path.read_text(encoding="utf-8")
            generated = render(schema)
            if committed != generated:
                problems.append(f"snapshot differs: {name}\n{diff_summary(committed, generated, name)}")
        if problems:
            print(f"OpenAPI contract check FAILED. Run: {FIX_COMMAND}", file=sys.stderr)
            print("\n".join(problems), file=sys.stderr)
            return 1
        print(f"OpenAPI contract OK: {len(schemas)} snapshots")
        return 0

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, schema in schemas.items():
        (args.out_dir / name).write_text(render(schema), encoding="utf-8")
        print(f"wrote {name}: {len(schema['paths'])} paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
