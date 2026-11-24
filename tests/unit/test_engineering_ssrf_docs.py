"""Regression tests for audit findings A-15 (SSRF fail-closed) and A-20/A-21/A-22 (docs).

All HTTP is served by injected ``httpx.MockTransport``; no network or DNS is used.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from deep_research.tools.web_tools import WebFetchTool, peer_is_public

ROOT = Path(__file__).resolve().parents[2]

_NO_KEY = object()


def _response(stream: Any = _NO_KEY) -> httpx.Response:
    extensions = {} if stream is _NO_KEY else {"network_stream": stream}
    return httpx.Response(200, extensions=extensions)


def _stream(addr: Any) -> SimpleNamespace:
    return SimpleNamespace(get_extra_info=lambda _name: addr)


class _BrokenStream:
    def get_extra_info(self, _name: str) -> Any:
        raise RuntimeError("transport lost the connection")


# --------------------------------------------------------------------------- A-15


def test_mock_transport_without_network_stream_extension_is_still_allowed() -> None:
    """Injected mocks have no connection, so the pre-flight URL guard remains authoritative."""
    assert _response().extensions == {}
    assert peer_is_public(_response()) is True


@pytest.mark.parametrize(
    ("addr", "expected"),
    [
        (("8.8.8.8", 443), True),
        ("8.8.8.8", True),
        (("2606:4700:4700::1111", 443), True),
        (("127.0.0.1", 443), False),
        (("10.0.0.5", 443), False),
        (("169.254.169.254", 443), False),
        (("::1", 443), False),
        (("224.0.0.1", 443), False),
    ],
)
def test_peer_is_public_classifies_parseable_peers(addr: Any, expected: bool) -> None:
    assert peer_is_public(_response(_stream(addr))) is expected


@pytest.mark.parametrize(
    "stream",
    [
        None,                                   # extension present, no stream object
        SimpleNamespace(),                      # stream without get_extra_info
        _BrokenStream(),                        # get_extra_info raises
        _stream(None),                          # no server_addr at all
        _stream(""),                            # empty address
        _stream(()),                            # empty tuple
        _stream("not-an-ip"),                   # hostname, not an IP literal
        _stream((None, 443)),                   # unparseable first element
        _stream([{}, 443]),                     # non-string address
        _stream(7),                             # wrong type entirely
    ],
    ids=[
        "stream-none", "no-method", "raises", "addr-none", "addr-empty", "addr-empty-tuple",
        "hostname", "tuple-none", "tuple-dict", "integer",
    ],
)
def test_peer_is_public_fails_closed_on_unparseable_peer(stream: Any) -> None:
    assert peer_is_public(_response(stream)) is False


def test_web_fetch_rejects_a_transport_that_exposes_an_unreadable_peer() -> None:
    response = httpx.Response(200, text="ok", extensions={"network_stream": _stream(None)})
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: response))
    tool = WebFetchTool(http_client=client, url_validator=lambda _url: True)
    result = asyncio.run(tool.execute(_fetch_request()))
    assert result.success is False
    assert result.metadata["failure_kind"] == "blocked_peer"


def test_web_fetch_keeps_injected_mock_transport_working() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda _request: httpx.Response(200, text="hello from a mock")))
    tool = WebFetchTool(http_client=client, url_validator=lambda _url: True)
    result = asyncio.run(tool.execute(_fetch_request()))
    assert result.success is True
    assert result.output.text == "hello from a mock"


def test_sec_connector_uses_the_fail_closed_peer_guard() -> None:
    """A-15 applies through sec_connector's existing peer_is_public call, without editing that call."""
    from deep_research.tools.sec_connector import _FetchFailure, fetch_json

    response = httpx.Response(
        200, json={"ok": True}, extensions={"network_stream": _BrokenStream()},
        headers={"content-type": "application/json"},
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: response))
    with pytest.raises(_FetchFailure) as caught:
        asyncio.run(fetch_json("https://data.sec.gov/submissions/CIK0000320193.json", client))
    assert caught.value.kind == "blocked_peer"


def _fetch_request() -> Any:
    from deep_research.tools.tool import ToolRequest

    return ToolRequest(tool_name="live_web_fetch", parameters={"url": "https://example.invalid/page"})


# ------------------------------------------------------------------------ A-20/21/22


def _config_flags() -> list[str]:
    from deep_research.media.config import MediaSettings
    from deep_research.rag.config import RagSettings

    names: list[str] = []
    for settings_cls in (RagSettings, MediaSettings):
        prefix = str(settings_cls.model_config["env_prefix"]).upper()
        names.extend(f"{prefix}{field.upper()}" for field in settings_cls.model_fields)
    return names


def test_env_example_documents_rag_media_and_rerank_flags() -> None:
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    flags = _config_flags()
    assert len(flags) >= 30
    for flag in flags:
        assert flag in template, flag
    for token in ("ADR_RAG_RERANK=off", "lexical", "cross_encoder", "ADR_RAG_RERANK_MODEL="):
        assert token in template, token


def test_env_example_documents_compose_password_requirement() -> None:
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "Local development defaults ONLY" in template
    assert "NEVER use these values in a deployment" in template
    for name in ("ADR_PG_PASSWORD", "ADR_MINIO_PASSWORD", "ADR_NEO4J_PASSWORD"):
        assert name in template, name
        assert f"{name}=adr-local-dev-only" in template, name


def test_readme_documents_the_same_flags_and_superseded_status_sections() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for flag in _config_flags():
        assert flag in readme, flag
    assert "ADR_RAG_RERANK" in readme and "ADR_RAG_RERANK_MODEL" in readme
    for phrase in ("ADR_PG_PASSWORD", "ADR_MINIO_PASSWORD", "ADR_NEO4J_PASSWORD"):
        assert phrase in readme
    assert "superseded" in readme.lower()
    assert "internal-docs/PROJECT_STATUS.md" in readme
    assert "internal-docs/TASKS.md" in readme


@pytest.mark.parametrize("doc", ["PROJECT_STATUS.md", "TASKS.md"])
def test_internal_docs_have_short_dated_superseded_notes_without_rewriting_history(doc: str) -> None:
    text = (ROOT / "internal-docs" / doc).read_text(encoding="utf-8")
    head, sep, _rest = text.partition("\n## ")
    assert sep
    assert "SUPERSEDED (2026-11-25)" in head
    assert "historical snapshots" in head
    assert head.lstrip().startswith("# ")  # original title preserved
    assert len(head.splitlines()) <= 8     # short note, not a rewrite
    assert "## " in text                  # dated history sections still present below


def test_decisions_python_version_matches_supported_matrix() -> None:
    decisions = (ROOT / "docs/DECISIONS.md").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "Python 3.11-3.13" in decisions
    assert "Python 3.12+" not in decisions
    assert "requires-python = \">=3.11,<3.14\"" in pyproject
