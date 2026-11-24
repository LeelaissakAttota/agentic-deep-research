"""Offline, fakes-only tests for the P6-01 live-search reliability layer."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from deep_research.tools.reliability import (
    InvalidSearchResponse,
    SearchFailureKind,
    SearchReliability,
    SearchReliabilityConfig,
    classify_search_error,
    search_with_reliability,
    validate_search_response,
)


def status_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://provider.test/search?q=x")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError(f"HTTP {status}", request=request, response=response)


class RecordingSleeper:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


@pytest.mark.parametrize(
    ("error", "status", "expected"),
    [
        (httpx.ConnectTimeout("slow"), None, SearchFailureKind.TIMEOUT),
        (TimeoutError("slow"), None, SearchFailureKind.TIMEOUT),
        (status_error(429), None, SearchFailureKind.RATE_LIMITED),
        (status_error(403), None, SearchFailureKind.BLOCKED),
        (None, 202, SearchFailureKind.BLOCKED),
        (None, 400, SearchFailureKind.INVALID_RESPONSE),
        (status_error(503), None, SearchFailureKind.NETWORK),
        (ValueError("bad json"), None, SearchFailureKind.INVALID_RESPONSE),
        (RuntimeError("other"), None, SearchFailureKind.UNKNOWN),
    ],
)
def test_error_taxonomy_normalizes_provider_failures(
    error: BaseException | None, status: int | None, expected: SearchFailureKind
) -> None:
    assert classify_search_error(error, status_code=status) is expected


def test_challenge_page_body_is_classified_as_blocked() -> None:
    assert classify_search_error(status_code=200, body="<div class='anomaly-modal'>bot</div>") is SearchFailureKind.BLOCKED


@pytest.mark.asyncio
async def test_timeout_retries_with_bounded_deterministic_backoff() -> None:
    sleeper = RecordingSleeper()
    config = SearchReliabilityConfig(max_retries=2, backoff_seconds=0.05, max_backoff_seconds=0.2)
    reliability = SearchReliability(config, sleeper=sleeper)
    calls = 0

    async def flaky_provider() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise httpx.ReadTimeout("temporary")
        return {"results": [{"url": "https://example.org/a", "title": " A ", "snippet": "fact"}]}

    outcome = await reliability.run("fake_provider", flaky_provider, limit=5)

    assert outcome.success is True
    assert [hit.url for hit in outcome.hits] == ["https://example.org/a"]
    assert outcome.attempts == 3 and calls == 3
    assert sleeper.delays == [0.05, 0.1]
    assert len(outcome.failures) == 2
    assert all(f.kind is SearchFailureKind.TIMEOUT and f.retryable for f in outcome.failures)


@pytest.mark.asyncio
async def test_blocked_provider_is_terminal_and_not_retried() -> None:
    sleeper = RecordingSleeper()
    calls = 0

    async def blocked_provider() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise status_error(403)

    outcome = await SearchReliability(sleeper=sleeper).run("blocked", blocked_provider, limit=5)

    assert outcome.success is False
    assert outcome.hits == []
    assert calls == 1 and sleeper.delays == []
    assert outcome.failures[0].kind is SearchFailureKind.BLOCKED
    assert outcome.failures[0].retryable is False


@pytest.mark.asyncio
async def test_rate_limited_retry_is_bounded() -> None:
    sleeper = RecordingSleeper()
    calls = 0

    async def limited_provider() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise status_error(429)

    outcome = await SearchReliability(
        SearchReliabilityConfig(max_retries=2, backoff_seconds=0.01, max_backoff_seconds=0.02),
        sleeper=sleeper,
    ).run("limited", limited_provider, limit=5)

    assert outcome.success is False and outcome.hits == []
    assert outcome.attempts == 3 and calls == 3
    assert sleeper.delays == [0.01, 0.02]
    assert {f.kind for f in outcome.failures} == {SearchFailureKind.RATE_LIMITED}


@pytest.mark.parametrize(
    "payload",
    [
        {"results": [{"title": "No URL"}]},
        {"results": [{"url": "javascript:alert(1)"}]},
        {"results": [{"url": "https://ok.test", "title": 7}]},
        {"query": {"search": []}},
        {"results": "not-a-list"},
        "unexpected-string",
        None,
    ],
)
def test_malformed_payloads_are_rejected(payload: Any) -> None:
    with pytest.raises(InvalidSearchResponse):
        validate_search_response(payload, limit=5, provider="fake")


def test_validation_normalizes_dedupes_and_caps_results() -> None:
    payload = {
        "results": [
            {"url": " https://a.test/x ", "title": "  Alpha   title ", "snippet": "  one line  ", "extra": 1},
            {"url": "https://a.test/x", "title": "duplicate", "snippet": "ignored"},
            {"url": "https://b.test/y", "title": "Beta", "snippet": "two"},
            {"url": "https://c.test/z", "title": "Gamma", "snippet": "three"},
        ]
    }

    hits = validate_search_response(payload, limit=2, provider="fake")

    assert [(h.url, h.title, h.snippet) for h in hits] == [
        ("https://a.test/x", "Alpha title", "one line"),
        ("https://b.test/y", "Beta", "two"),
    ]


@pytest.mark.asyncio
async def test_failed_provider_never_produces_fabricated_evidence() -> None:
    async def failing_provider() -> dict[str, Any]:
        secret = "supersecret12345"
        raise RuntimeError(f"request failed with api_key={secret}")

    outcome = await search_with_reliability(
        failing_provider,
        provider="fake",
        limit=5,
        config=SearchReliabilityConfig(max_retries=0),
    )

    assert outcome.success is False
    assert outcome.hits == []
    assert outcome.failures[0].kind is SearchFailureKind.UNKNOWN
    assert "supersecret12345" not in outcome.failures[0].message
    assert "[REDACTED]" in outcome.failures[0].message


@pytest.mark.asyncio
async def test_invalid_response_does_not_consume_remaining_retries() -> None:
    calls = 0

    async def malformed_provider() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"results": [{"title": "missing url"}]}

    outcome = await search_with_reliability(
        malformed_provider,
        provider="fake",
        limit=5,
        config=SearchReliabilityConfig(max_retries=2),
    )

    assert outcome.success is False and outcome.hits == []
    assert outcome.attempts == 1 and calls == 1
    assert outcome.failures[0].kind is SearchFailureKind.INVALID_RESPONSE
