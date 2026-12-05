"""Small, honest smoke test for the local, read-only API surface.

This is a smoke test, not a load test. It sends a bounded number of read-only
GET requests to a loopback endpoint and reports success/error counts plus latency
percentiles. It never writes, never authenticates, and refuses any base URL whose
host is not loopback.

See docs/benchmarks/LOAD_SMOKE.md for safety limits and how to read the output.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Sequence
from urllib.parse import urlsplit, urlunsplit

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_ENDPOINT = "/health"
DEFAULT_REQUESTS = 100
DEFAULT_CONCURRENCY = 10
DEFAULT_TIMEOUT_S = 10.0
MAX_REQUESTS = 1000
MAX_CONCURRENCY = 50
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class UsageError(Exception):
    """Raised when arguments or the target URL are not allowed."""


@dataclass(frozen=True)
class LoadResult:
    """Aggregate outcome of one smoke run."""

    target: str
    total: int
    success: int
    errors: int
    status_counts: dict[str, int]
    exception_counts: dict[str, int]
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_latency_ms: float
    elapsed_s: float
    requests_per_sec: float


def _validate_base_url(base_url: str) -> str:
    """Return a safe target URL, or raise UsageError for a non-loopback host."""
    parts = urlsplit(base_url)
    if parts.scheme not in {"http", "https"}:
        raise UsageError("--base-url must use http:// or https://")
    host = parts.hostname
    if host is None:
        raise UsageError("--base-url must include a host")
    if host not in LOCAL_HOSTS:
        raise UsageError(
            "refusing non-loopback host "
            f"{host!r}: this smoke test is limited to 127.0.0.1, localhost and ::1"
        )
    # Drop any userinfo (credentials) rather than silently forwarding it.
    netloc = parts.netloc.rsplit("@", 1)[-1]
    safe = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    return safe.rstrip("/")


def _validate_endpoint(endpoint: str) -> str:
    if not endpoint.startswith("/") or "://" in endpoint or endpoint.startswith("//"):
        raise UsageError("--endpoint must be a path starting with '/' (e.g. /health)")
    return endpoint


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile of an already sorted, non-empty sequence."""
    if not sorted_values:
        raise ValueError("percentile of an empty sequence")
    if not 0.0 <= q <= 1.0:
        raise ValueError("quantile must be between 0 and 1")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (len(sorted_values) - 1) * q
    lower = int(rank)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = rank - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


def _display_url(url: str) -> str:
    """URL for humans: strip any query string or fragment (never print secrets)."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _bump(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


def run_load(
    base_url: str,
    endpoint: str,
    requests: int,
    concurrency: int,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> LoadResult:
    """Run ``requests`` read-only GETs with at most ``concurrency`` in flight."""
    if requests < 1:
        raise UsageError("--requests must be at least 1")
    if concurrency < 1:
        raise UsageError("--concurrency must be at least 1")

    target = _validate_base_url(base_url)
    endpoint = _validate_endpoint(endpoint)
    request_url = f"{target}/{endpoint.lstrip('/')}"

    latencies_ms: list[float] = []
    status_counts: dict[str, int] = {}
    exception_counts: dict[str, int] = {}

    started = time.perf_counter()
    with httpx.Client(timeout=timeout_s, follow_redirects=False) as client:

        def one(_index: int) -> tuple[int | None, str | None, float]:
            began = time.perf_counter()
            try:
                response = client.get(request_url)
            except Exception as exc:  # noqa: BLE001 - one bad request must not abort the run
                return None, type(exc).__name__, (time.perf_counter() - began) * 1000
            return response.status_code, None, (time.perf_counter() - began) * 1000

        # A per-request failure is recorded, never raised, so the run always reports totals.
        for status, exception_name, latency in ThreadPoolExecutor(
            max_workers=concurrency
        ).map(one, range(requests)):
            latencies_ms.append(latency)
            if status is None:
                _bump(exception_counts, exception_name or "UnknownError")
            else:
                _bump(status_counts, str(status))

    elapsed_s = max(time.perf_counter() - started, 1e-9)
    ordered = sorted(latencies_ms)
    success = sum(count for status, count in status_counts.items() if status.startswith("2"))
    errors = requests - success

    return LoadResult(
        target=_display_url(request_url),
        total=requests,
        success=success,
        errors=errors,
        status_counts=dict(sorted(status_counts.items())),
        exception_counts=dict(sorted(exception_counts.items())),
        p50_ms=_percentile(ordered, 0.50),
        p95_ms=_percentile(ordered, 0.95),
        p99_ms=_percentile(ordered, 0.99),
        max_latency_ms=ordered[-1],
        elapsed_s=elapsed_s,
        requests_per_sec=requests / elapsed_s,
    )


def format_text(result: LoadResult) -> str:
    statuses = ", ".join(f"{status}: {count}" for status, count in result.status_counts.items())
    exceptions = ", ".join(f"{name}: {count}" for name, count in result.exception_counts.items())
    return "\n".join(
        [
            "Load smoke (read-only GET, loopback only)",
            f"Target: {result.target}",
            f"Total: {result.total}  Success: {result.success}  Errors: {result.errors}",
            f"Status counts: {statuses or 'none'}",
            f"Exception counts: {exceptions or 'none'}",
            "Latency ms: "
            f"p50={result.p50_ms:.2f} p95={result.p95_ms:.2f} "
            f"p99={result.p99_ms:.2f} max={result.max_latency_ms:.2f}",
            f"Elapsed: {result.elapsed_s:.3f}s  Throughput: {result.requests_per_sec:.1f} req/s",
        ]
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Smoke-test a loopback API with bounded read-only GET requests. "
            "Not a load test and not capacity planning."
        )
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="loopback API base URL")
    parser.add_argument(
        "--requests", type=int, default=DEFAULT_REQUESTS, help=f"GET requests (1-{MAX_REQUESTS})"
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"max in-flight requests (1-{MAX_CONCURRENCY})",
    )
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="read-only path, e.g. /health")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="per-request timeout, s")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit machine-readable JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not 1 <= args.requests <= MAX_REQUESTS:
            raise UsageError(f"--requests must be between 1 and {MAX_REQUESTS}")
        if not 1 <= args.concurrency <= MAX_CONCURRENCY:
            raise UsageError(f"--concurrency must be between 1 and {MAX_CONCURRENCY}")
        if args.timeout <= 0:
            raise UsageError("--timeout must be greater than 0")
        # Validate before touching the network; run_load re-validates as a backstop.
        _validate_base_url(args.base_url)
        _validate_endpoint(args.endpoint)
        result = run_load(
            args.base_url, args.endpoint, args.requests, args.concurrency, args.timeout
        )
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(asdict(result), indent=2, sort_keys=True))
    else:
        print(format_text(result))
    return 0 if result.errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
