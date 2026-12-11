"""Regression: clicking an Example Research Idea fills the question box without
StreamlitAPIException (session_state['q'] modified after widget instantiated)."""

from __future__ import annotations

from pathlib import Path

import pytest

import deep_research

APP = str(Path(deep_research.__file__).resolve().parent / "dashboard" / "app.py")


def test_example_click_fills_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("DEEP_RESEARCH_DASHBOARD_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("DEEP_RESEARCH_ASSISTANT_DB", str(tmp_path / "data" / "assistant.db"))
    monkeypatch.setenv("DEEP_RESEARCH_MEMORY_DIR", str(tmp_path / "mem"))
    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = "new"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    at.text_area(key="q").input("my own question").run()
    at.button(key="ex0").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.text_area(key="q").value.startswith("What are the main benefits and risks of small modular")
    # Typing after choosing an example still works.
    at.text_area(key="q").input("edited question").run()
    assert not at.exception
    assert at.text_area(key="q").value == "edited question"


def _examples() -> list:
    import ast

    tree = ast.parse(Path(APP).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "EXAMPLES" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("EXAMPLES not found")


def test_every_example_click_fills_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    testing = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setenv("DEEP_RESEARCH_DASHBOARD_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("DEEP_RESEARCH_CONTROL_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("DEEP_RESEARCH_ASSISTANT_DB", str(tmp_path / "data" / "assistant.db"))
    monkeypatch.setenv("DEEP_RESEARCH_MEMORY_DIR", str(tmp_path / "mem"))
    at = testing.AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = "new"
    at.run()
    examples = _examples()
    assert examples
    for i, ex in enumerate(examples):
        at.button(key=f"ex{i}").click().run()
        assert not at.exception, (i, [e.value for e in at.exception])
        assert at.text_area(key="q").value == ex[3]
