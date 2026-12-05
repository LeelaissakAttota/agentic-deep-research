"""Unit tests for scripts/monitor_health.py: httpx.MockTransport only, no real server or token CLI."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "monitor_health.py"


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("monitor_health_under_test", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


monitor = _load_module()
REAL_CLIENT = httpx.Client


def _client(handler: Any) -> httpx.Client:
    return REAL_CLIENT(transport=httpx.MockTransport(handler))


def _config(**kwargs: Any) -> Any:
    values: dict[str, Any] = {
        "base_url": "http://127.0.0.1:8000",
        "once": True,
        "interval": None,
        "max_consecutive_failures": 3,
        "timeout": 5.0,
        "out": None,
        "include_metrics": False,
    }
    values.update(kwargs)
    return monitor.Config(**values)


def _records(lines: list[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in lines]


def test_healthy_once_emits_one_json_line_per_endpoint_and_exits_zero() -> None:
    lines: list[str] = []
    with _client(lambda _request: httpx.Response(200)) as client:
        code = monitor.run(_config(), client=client, emit=lines.append)

    records = _records(lines)
    assert code == 0
    assert [r["endpoint"] for r in records] == ["/health", "/ready"]
    assert all(r["status"] == 200 and r["ok"] and r["error"] is None for r in records)
    assert all(r["cycle"] == 1 and r["cycle_ok"] and r["consecutive_failures"] == 0 for r in records)
    assert all(r["latency_ms"] >= 0 and r["ts"].endswith("Z") for r in records)


def test_ready_503_is_a_failed_cycle() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.url.path == "/health" else 503)

    lines: list[str] = []
    with _client(handler) as client:
        code = monitor.run(_config(), client=client, emit=lines.append)

    records = _records(lines)
    assert code == 1
    assert records[0]["ok"] and records[1]["status"] == 503 and not records[1]["ok"]
    assert all(not r["cycle_ok"] and r["consecutive_failures"] == 1 for r in records)


def test_timeout_is_recorded_as_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ready":
            raise httpx.TimeoutException("timed out")
        return httpx.Response(200)

    lines: list[str] = []
    with _client(handler) as client:
        code = monitor.run(_config(), client=client, emit=lines.append)

    ready = _records(lines)[1]
    assert code == 1
    assert ready["error"] == "timeout" and ready["status"] is None and not ready["ok"]


def test_n_consecutive_failures_exit_one_and_recovery_resets_counter() -> None:
    def always_down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.url.path == "/health" else 503)

    failed: list[str] = []
    with _client(always_down) as client:
        code = monitor.run(_config(once=False, interval=0.01), client=client, sleep=lambda _seconds: None, emit=failed.append)
    assert code == 1
    assert [r["consecutive_failures"] for r in _records(failed) if r["endpoint"] == "/ready"] == [1, 2, 3]

    statuses = iter([503, 503, 200, 200, 503, 503, 200, 200])

    def recovering(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200)
        return httpx.Response(next(statuses))

    recovered: list[str] = []
    with _client(recovering) as client:
        code = monitor.run(
            _config(once=False, interval=0.01), client=client, sleep=lambda _seconds: None, max_cycles=8, emit=recovered.append
        )
    assert code == 0
    assert [r["consecutive_failures"] for r in _records(recovered) if r["endpoint"] == "/ready"] == [
        1,
        2,
        0,
        0,
        1,
        2,
        0,
        0,
    ]


def test_include_metrics_adds_third_check() -> None:
    lines: list[str] = []
    with _client(lambda _request: httpx.Response(200)) as client:
        code = monitor.run(_config(include_metrics=True), client=client, emit=lines.append)
    assert code == 0
    assert [r["endpoint"] for r in _records(lines)] == ["/health", "/ready", "/metrics"]


@pytest.mark.parametrize(
    "base_url", ["http://example.com", "https://api.example.org", "http://10.0.0.5:8000", "http://127.0.0.1.evil.test"]
)
def test_non_loopback_url_exits_two_without_requesting(base_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def must_not_run(*_args: Any, **_kwargs: Any) -> int:
        raise AssertionError("run must not be called for a non-loopback target")

    monkeypatch.setattr(monitor, "run", must_not_run)
    assert monitor.main(["--base-url", base_url, "--once"]) == 2


def test_token_comes_only_from_env_and_jsonl_has_no_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token = "s3cr3t-monitor-token"
    monkeypatch.setenv("ADR_MONITOR_TEST_TOKEN", token)
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200)

    def factory(**kwargs: Any) -> httpx.Client:
        return REAL_CLIENT(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(monitor.httpx, "Client", factory)
    out = tmp_path / "health.jsonl"
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = monitor.main(["--once", "--out", str(out), "--token-env", "ADR_MONITOR_TEST_TOKEN"])

    assert code == 0
    assert seen == [f"Bearer {token}"] * 2
    content = out.read_text(encoding="utf-8") + stdout.getvalue()
    assert token not in content
    assert "Authorization" not in content and "Bearer" not in content
    assert len([line for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]) == 2

    monkeypatch.delenv("ADR_MONITOR_TEST_TOKEN")
    assert monitor.main(["--once", "--token-env", "ADR_MONITOR_TEST_TOKEN"]) == 2
