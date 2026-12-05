"""Unit tests for scripts/load_smoke.py using an in-process loopback server.

No real network access and no API keys: the test server binds 127.0.0.1 on a
random port inside this process.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "load_smoke.py"


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("load_smoke_under_test", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


load_smoke = _load_module()


class _Handler(BaseHTTPRequestHandler):
    status_code = 200
    paths_seen: list[str] = []

    def do_GET(self) -> None:
        _Handler.paths_seen.append(self.path)
        if self.path != "/health":
            self.send_error(404)
            return
        body = b'{"status": "ok"}'
        self.send_response(self.status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@contextlib.contextmanager
def _running_server(status_code: int = 200) -> Iterator[str]:
    handler = type("_TestHandler", (_Handler,), {"status_code": status_code})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _result(
    base_url: str, requests: int = 10, concurrency: int = 4, endpoint: str = "/health"
) -> Any:
    return load_smoke.run_load(base_url, endpoint, requests, concurrency)


def test_percentile_interpolates_and_guards_input() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert load_smoke._percentile(values, 0.0) == 1.0
    assert load_smoke._percentile(values, 0.5) == 2.5
    assert load_smoke._percentile(values, 1.0) == 4.0
    assert load_smoke._percentile([7.0], 0.95) == 7.0
    with pytest.raises(ValueError):
        load_smoke._percentile([], 0.5)
    with pytest.raises(ValueError):
        load_smoke._percentile(values, 1.5)


def test_healthy_server_counts_and_percentiles() -> None:
    _Handler.paths_seen.clear()
    with _running_server(200) as base_url:
        result = _result(base_url, requests=25, concurrency=5)

    assert result.total == 25
    assert result.success == 25
    assert result.errors == 0
    assert result.status_counts == {"200": 25}
    assert result.exception_counts == {}
    assert result.p50_ms <= result.p95_ms <= result.p99_ms <= result.max_latency_ms
    assert result.p50_ms > 0
    assert result.elapsed_s > 0
    assert result.requests_per_sec == pytest.approx(25 / result.elapsed_s)
    assert len(_Handler.paths_seen) == 25
    assert all(path == "/health" for path in _Handler.paths_seen)


def test_json_output_and_zero_exit_code() -> None:
    with _running_server(200) as base_url:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = load_smoke.main(
                [
                    "--base-url",
                    base_url,
                    "--endpoint",
                    "/health",
                    "--requests",
                    "12",
                    "--concurrency",
                    "3",
                    "--json",
                ]
            )

    payload = json.loads(stdout.getvalue())
    assert exit_code == 0
    assert payload["total"] == 12
    assert payload["success"] == 12
    assert payload["errors"] == 0
    assert payload["status_counts"] == {"200": 12}
    assert {"p50_ms", "p95_ms", "p99_ms", "max_latency_ms", "requests_per_sec"} <= payload.keys()


@pytest.mark.parametrize(
    "base_url",
    [
        "http://example.com/health",
        "https://api.example.org/health",
        "http://10.0.0.5:8000/health",
        "http://127.0.0.1.evil.test/health",
    ],
)
def test_non_loopback_host_exits_2_without_requesting(
    monkeypatch: pytest.MonkeyPatch, base_url: str
) -> None:
    def _must_not_run(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("run_load must not be called for a non-loopback target")

    monkeypatch.setattr(load_smoke, "run_load", _must_not_run)
    exit_code = load_smoke.main(
        ["--base-url", base_url, "--requests", "5", "--concurrency", "2"]
    )
    assert exit_code == 2


@pytest.mark.parametrize(
    "argv",
    [
        ["--requests", "0"],
        ["--requests", "1001"],
        ["--concurrency", "0"],
        ["--concurrency", "51"],
        ["--timeout", "0"],
    ],
)
def test_caps_and_bounds_exit_2_without_requesting(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    def _must_not_run(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("run_load must not be called for invalid arguments")

    monkeypatch.setattr(load_smoke, "run_load", _must_not_run)
    assert load_smoke.main(["--base-url", "http://127.0.0.1:8000", *argv]) == 2


def test_server_500_is_counted_as_error_and_exits_1() -> None:
    with _running_server(500) as base_url:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = load_smoke.main(
                ["--base-url", base_url, "--requests", "10", "--concurrency", "4"]
            )

    output = stdout.getvalue()
    assert exit_code == 1
    assert "Total: 10  Success: 0  Errors: 10" in output
    assert "500: 10" in output


def test_connection_error_is_counted_as_exception() -> None:
    # This host blackholes connects to closed loopback ports (ConnectTimeout rather
    # than RST), so the short timeout keeps the test fast while still exercising the
    # transport-exception path. The server has no thread; it is closed immediately.
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    try:
        port = server.server_address[1]
    finally:
        server.server_close()

    result = load_smoke.run_load(
        f"http://127.0.0.1:{port}", "/health", 2, 2, timeout_s=0.5
    )

    assert result.total == 2
    assert result.success == 0
    assert result.errors == 2
    assert result.status_counts == {}
    assert sum(result.exception_counts.values()) == 2
    assert result.p50_ms > 0
