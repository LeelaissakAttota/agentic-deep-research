"""RT-4: conftest keeps every settings class off the developer's .env."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from deep_research.control.runtime import env_approval_default
from deep_research.core.config import Settings
from deep_research.media.config import MediaSettings
from deep_research.rag.config import RagSettings
from deep_research.scale.config import ScaleSettings
from deep_research.scale.graphrag import GraphSettings
from tests.subprocess_env import minimal_env

ROOT = Path(__file__).resolve().parents[2]
CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"
PIN = os.environ["DEEP_RESEARCH_ENV_FILE"]
_FAKE_REDIS = "redis://fake-user:fake-not-a-secret@fake.invalid/0"
_FAKE_APP = "LeakedFakeAppName"
_FAKE_ENV = "\n".join([
    "ADR_MEDIA_ENABLED=true",
    "ADR_RAG_ENABLED=true",
    "ADR_GRAPH_RAG=true",
    f"ADR_REDIS_URL={_FAKE_REDIS}",
    f"DEEP_RESEARCH_APP_NAME={_FAKE_APP}",
    "DEEP_RESEARCH_APPROVAL_MODE=true",
    "",
])


@dataclass(frozen=True)
class _Probe:
    name: str
    read: Callable[[], object]
    default: object
    leaked: object
    import_line: str
    value_line: str


_PROBES = [
    _Probe("Settings", lambda: Settings().app_name, "Agentic Deep Research", _FAKE_APP,
           "from deep_research.core.config import Settings", "value = Settings().app_name"),
    _Probe("ScaleSettings", lambda: ScaleSettings().secret("redis_url"), "", _FAKE_REDIS,
           "from deep_research.scale.config import ScaleSettings", "value = ScaleSettings().secret('redis_url')"),
    _Probe("MediaSettings", lambda: MediaSettings().enabled, False, True,
           "from deep_research.media.config import MediaSettings", "value = MediaSettings().enabled"),
    _Probe("RagSettings", lambda: RagSettings().enabled, False, True,
           "from deep_research.rag.config import RagSettings", "value = RagSettings().enabled"),
    _Probe("GraphSettings", lambda: GraphSettings().rag, False, True,
           "from deep_research.scale.graphrag import GraphSettings", "value = GraphSettings().rag"),
]


def _write_fake_env(directory: Path) -> None:
    (directory / ".env").write_text(_FAKE_ENV, encoding="utf-8")


def _script(probe: _Probe) -> str:
    return "\n".join([
        probe.import_line,
        probe.value_line,
        f"leaked = {probe.leaked!r}",
        f"default = {probe.default!r}",
        "print('LOADED' if value == leaked else 'DEFAULT' if value == default else 'OTHER')",
    ])


def _approval_from_dotenv(directory: Path, *, pin: bool) -> str:
    script = "\n".join([
        "from deep_research.control.runtime import env_approval_default",
        "print('ON' if env_approval_default() else 'OFF')",
    ])
    extra = {"PYTHONPATH": str(ROOT / "src")}
    if pin:
        extra["DEEP_RESEARCH_ENV_FILE"] = PIN
    proc = subprocess.run(
        [sys.executable, "-P", "-c", script],
        cwd=directory,
        env=minimal_env(extra),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert lines, proc.stderr[-1500:]
    return lines[-1]


def _run_probe(directory: Path, probe: _Probe, *, pin: bool) -> str:
    extra = {"PYTHONPATH": str(ROOT / "src")}
    if pin:
        extra["DEEP_RESEARCH_ENV_FILE"] = PIN
    proc = subprocess.run(
        [sys.executable, "-P", "-c", _script(probe)],
        cwd=directory,
        env=minimal_env(extra),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert lines, proc.stderr[-1500:]
    return lines[-1]


def _imports_deep_research(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(alias.name == "deep_research" or alias.name.startswith("deep_research.") for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        return module == "deep_research" or module.startswith("deep_research.")
    return False


def _pin_assignment(tree: ast.AST) -> ast.Assign | None:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Subscript):
            continue
        index = target.slice
        if isinstance(index, ast.Constant) and index.value == "DEEP_RESEARCH_ENV_FILE":
            return node
    return None


@pytest.mark.parametrize("probe", _PROBES, ids=[probe.name for probe in _PROBES])
def test_in_suite_env_defaults(probe: _Probe, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_fake_env(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert probe.read() == probe.default
    assert probe.read() != probe.leaked
    # Negative control: the fake .env would turn approval on. The pin must keep it off.
    assert env_approval_default() is False
    if probe.name == "Settings":
        assert _approval_from_dotenv(tmp_path, pin=True) == "OFF"
        assert _approval_from_dotenv(tmp_path, pin=False) == "ON"


@pytest.mark.parametrize("probe", _PROBES, ids=[probe.name for probe in _PROBES])
def test_subprocess_env_pin(probe: _Probe, tmp_path: Path) -> None:
    _write_fake_env(tmp_path)
    assert _run_probe(tmp_path, probe, pin=True) == "DEFAULT"
    assert _run_probe(tmp_path, probe, pin=False) == "LOADED"


def test_conftest_pin_before_import() -> None:
    assert os.environ["DEEP_RESEARCH_ENV_FILE"] == PIN
    assert PIN.endswith("__no_env_file__")
    assert not os.path.exists(PIN)
    tree = ast.parse(CONFTEST.read_text(encoding="utf-8"), filename=str(CONFTEST))
    assignment = _pin_assignment(tree)
    assert assignment is not None
    constants = [node.value for node in ast.walk(assignment.value) if isinstance(node, ast.Constant)]
    assert "__no_env_file__" in constants
    early = [node for node in ast.walk(tree) if _imports_deep_research(node) and getattr(node, "lineno", 0) <= assignment.lineno]
    assert early == []
    for cls in (Settings, ScaleSettings, MediaSettings, RagSettings, GraphSettings):
        assert cls.model_config["env_file"] == PIN

    script = """
import os, shutil, sys
from pathlib import Path
conftest = Path(sys.argv[1])
assert "deep_research" not in sys.modules
namespace = {"__file__": str(conftest), "__name__": "conftest_pin_probe"}
exec(compile(conftest.read_text(encoding="utf-8"), str(conftest), "exec"), namespace)
assert "deep_research" not in sys.modules
pin = os.environ["DEEP_RESEARCH_ENV_FILE"]
if os.path.exists(pin):
    raise SystemExit("pin file exists")
assistant = os.environ.get("DEEP_RESEARCH_ASSISTANT_DB", "")
created = str(Path(assistant).parent) if assistant else ""
if created:
    shutil.rmtree(created, ignore_errors=True)
print("PIN_OK")
print(created)
"""
    proc = subprocess.run(
        [sys.executable, "-P", "-c", script, str(CONFTEST)],
        cwd=ROOT,
        env=minimal_env({"PYTHONPATH": str(ROOT / "src")}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    assert "PIN_OK" in lines
    created = lines[-1]
    assert created != "PIN_OK"
    assert not os.path.exists(created)
