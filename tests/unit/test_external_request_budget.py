"""Regression tests for A-05: every actual external provider request must be charged.

The harness charges one unit per external tool attempt. Internal retries and
fallback providers inside that attempt make additional HTTP requests; those
must consume the same ``max_external_api_calls`` budget and must be blocked
once it is exhausted.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from deep_research.runtime import (
    ExecutionHarness,
    FailureKind,
    RuntimeControlError,
    RuntimeLimits,
)
from deep_research.tools.reliability import (
    SearchReliability,
    SearchReliabilityConfig,
)


async def _no_sleep(_seconds: float) -> None:
    return None


def _reliability(max_retries: int = 2) -> SearchReliability:
    return SearchReliability(
        SearchReliabilityConfig(
            max_retries=max_retries,
            backoff_seconds=0.0,
            max_backoff_seconds=0.0,
            timeout_seconds=1.0,
            total_budget_seconds=0.0,
        ),
        sleeper=_no_sleep,
    )


def _harness(max_calls: int, *, max_tool_calls: int = 30) -> ExecutionHarness:
    harness = ExecutionHarness(
        RuntimeLimits(
            max_external_api_calls=max_calls,
            max_tool_calls_per_iteration=max_tool_calls,
            max_tool_calls_total=max_tool_calls,
            max_tool_retry_attempts=0,
            max_research_time_seconds=60.0,
        ),
        sleeper=_no_sleep,
    )
    harness.start_session()
    harness.begin_iteration()
    return harness


def _cause_kind(exc: BaseException) -> FailureKind | None:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        kind = getattr(current, "failure_kind", None)
        if isinstance(kind, FailureKind):
            return kind
        current = current.__cause__
    return None


@pytest.mark.asyncio
async def test_successful_provider_request_consumes_one_unit() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        return {"results": [{"url": "https://example.com/a", "title": "A"}]}

    harness = _harness(1)
    outcome = await harness.execute_tool(
        "live_web_search",
        lambda: _reliability().run("fake", provider, limit=5),
        external_api=True,
    )

    assert outcome.success is True
    assert calls == 1
    assert harness.budget.snapshot().external_api_calls == 1


@pytest.mark.asyncio
async def test_each_retry_consumes_another_unit() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise TimeoutError("transient")
        return {"results": [{"url": "https://example.com/a", "title": "A"}]}

    harness = _harness(3)
    outcome = await harness.execute_tool(
        "live_web_search",
        lambda: _reliability(2).run("fake", provider, limit=5),
        external_api=True,
    )

    assert outcome.success is True
    assert outcome.attempts == 3
    assert calls == 3
    assert harness.budget.snapshot().external_api_calls == 3


@pytest.mark.asyncio
async def test_budget_exhaustion_prevents_the_next_request() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        raise TimeoutError("transient")

    harness = _harness(2)
    with pytest.raises(RuntimeControlError) as caught:
        await harness.execute_tool(
            "live_web_search",
            lambda: _reliability(5).run("fake", provider, limit=5),
            external_api=True,
        )

    assert calls == 2
    assert harness.budget.snapshot().external_api_calls == 2
    assert _cause_kind(caught.value) is FailureKind.BUDGET


@pytest.mark.asyncio
async def test_maximum_retries_cannot_bypass_budget() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        raise TimeoutError("transient")

    harness = _harness(1)
    with pytest.raises(RuntimeControlError):
        await harness.execute_tool(
            "live_web_search",
            lambda: _reliability(10).run("fake", provider, limit=5),
            external_api=True,
        )

    assert calls == 1


@pytest.mark.asyncio
async def test_failed_attempts_are_accounted() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        raise ValueError("bad json")

    harness = _harness(2)
    outcome = await harness.execute_tool(
        "live_web_search",
        lambda: _reliability(3).run("fake", provider, limit=5),
        external_api=True,
    )

    # INVALID_RESPONSE is not retryable: one attempt, one unit charged.
    assert outcome.success is False
    assert outcome.attempts == 1
    assert calls == 1
    assert harness.budget.snapshot().external_api_calls == 1


@pytest.mark.asyncio
async def test_concurrent_attempts_cannot_overspend_budget() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return {"results": [{"url": "https://example.com/a", "title": "A"}]}

    harness = _harness(3, max_tool_calls=30)

    async def one_operation() -> None:
        try:
            await harness.execute_tool(
                "live_web_search",
                lambda: _reliability(0).run("fake", provider, limit=5),
                external_api=True,
            )
        except RuntimeControlError as exc:
            assert _cause_kind(exc) is FailureKind.BUDGET

    await asyncio.gather(*(one_operation() for _ in range(12)))

    assert calls == 3
    assert harness.budget.snapshot().external_api_calls == 3


@pytest.mark.asyncio
async def test_reliability_without_harness_stays_unchanged() -> None:
    calls = 0

    async def provider() -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("transient")
        return {"results": [{"url": "https://example.com/a", "title": "A"}]}

    outcome = await _reliability(2).run("fake", provider, limit=5)
    assert outcome.success is True
    assert outcome.attempts == 2
    assert calls == 2
