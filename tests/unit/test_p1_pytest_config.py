"""RT-7: strict pytest-asyncio, and an explicit mark on every async test."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
PYTEST_OPTIONS = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"]


def _is_pytest_asyncio_mark(node: ast.expr) -> bool:
    target = node.func if isinstance(node, ast.Call) else node
    if not isinstance(target, ast.Attribute) or target.attr != "asyncio":
        return False
    mark = target.value
    if not isinstance(mark, ast.Attribute) or mark.attr != "mark":
        return False
    base = mark.value
    return isinstance(base, ast.Name) and base.id == "pytest"


def _collected_async_tests(tree: ast.AST) -> list[ast.AsyncFunctionDef]:
    """Async tests pytest collects: module level, and methods on module-level classes."""
    found: list[ast.AsyncFunctionDef] = []

    def walk(statements: list[ast.stmt]) -> None:
        for statement in statements:
            if isinstance(statement, ast.AsyncFunctionDef) and statement.name.startswith("test_"):
                found.append(statement)
            elif isinstance(statement, ast.ClassDef):
                walk(statement.body)

    if isinstance(tree, ast.Module):
        walk(tree.body)
    return found


def test_all_async_tests_marked() -> None:
    unmarked: list[str] = []
    marked = 0
    for path in sorted(TESTS.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for function in _collected_async_tests(tree):
            location = f"{path.relative_to(ROOT).as_posix()}:{function.lineno}:{function.name}"
            if any(_is_pytest_asyncio_mark(decorator) for decorator in function.decorator_list):
                marked += 1
            else:
                unmarked.append(location)
    assert unmarked == [], unmarked
    assert marked > 0


def test_pytest_asyncio_settings_stay_strict() -> None:
    assert PYTEST_OPTIONS.get("asyncio_default_fixture_loop_scope") == "function"
    assert "asyncio_mode" not in PYTEST_OPTIONS
    addopts = PYTEST_OPTIONS.get("addopts", "")
    rendered = " ".join(str(item) for item in addopts) if isinstance(addopts, list) else str(addopts)
    assert "error::pytest.PytestDeprecationWarning" in rendered
