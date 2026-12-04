"""Opt-in reliability layer for live web-search providers (P6-01).

This module is additive and deliberately independent of the live search tool:

* it does not import or modify ``web_tools.py``, so the offline/deterministic
  path stays byte-identical;
* it performs no network I/O itself -- callers inject an async provider call;
* it never substitutes placeholder or synthesized hits when a provider fails.

Typical use::

    reliability = SearchReliability()  # or inject a config/sleeper in tests
    outcome = await reliability.run(
        "tavily", lambda: provider.search(query), limit=5
    )
    if outcome.success:
        evidence = [hit.model_dump() for hit in outcome.hits]
    else:
        surface(outcome.failures)  # no hits are produced on failure
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from enum import Enum
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from deep_research.observability.redaction import redact_search_query, redact_text
from deep_research.runtime.budget import charge_active_external_request
from deep_research.runtime.contracts import RetryPolicy

# Mirrors the challenge markers already used by the live search tool; kept local
# so this module stays importable without loading the tool stack.
_BLOCKED_MARKERS = (
    "anomaly-modal",
    "challenge-form",
    "bot challenge",
    "unusual traffic",
    "captcha",
    "please enable javascript and cookies",
    "duckduckgo.com/anomaly",
)
_MAX_MESSAGE_CHARS = 300


class SearchFailureKind(str, Enum):
    """Normalized terminal categories for live-search provider failures."""

    TIMEOUT = "timeout"
    BLOCKED = "blocked"
    INVALID_RESPONSE = "invalid_response"
    RATE_LIMITED = "rate_limited"
    NETWORK = "network"
    UNKNOWN = "unknown"


class InvalidSearchResponse(ValueError):
    """Raised when a provider payload fails structural validation."""


class SearchHit(BaseModel):
    """A validated search result; only these objects may become evidence."""

    model_config = ConfigDict(frozen=True)

    url: str
    title: str = ""
    snippet: str = ""


class SearchFailure(BaseModel):
    """Sanitized, structured record of one failed provider attempt."""

    model_config = ConfigDict(frozen=True)

    provider: str
    kind: SearchFailureKind
    message: str
    attempt: int = Field(ge=1)
    retryable: bool = False


class SearchReliabilityConfig(BaseModel):
    """Bounded retry policy for a single live-search provider call."""

    model_config = ConfigDict(frozen=True)

    max_retries: int = Field(default=2, ge=0)
    backoff_seconds: float = Field(default=0.05, ge=0)
    max_backoff_seconds: float = Field(default=0.2, ge=0)
    # Hard deadline per provider attempt. Without it a hanging provider can
    # outlive the caller's budget even though TIMEOUT is a retryable category.
    timeout_seconds: float = Field(default=10.0, gt=0, le=300)
    # Total wall-clock budget across ALL attempts of one provider (0 = legacy
    # unlimited behaviour). This keeps retries from consuming the caller's
    # tool-call budget before the search chain can reach the next provider.
    total_budget_seconds: float = Field(default=0.0, ge=0)
    retryable_kinds: frozenset[SearchFailureKind] = Field(
        default_factory=lambda: frozenset(
            {SearchFailureKind.TIMEOUT, SearchFailureKind.RATE_LIMITED, SearchFailureKind.NETWORK}
        )
    )

    @model_validator(mode="after")
    def validate_backoff(self) -> SearchReliabilityConfig:
        if self.max_backoff_seconds < self.backoff_seconds:
            raise ValueError("max_backoff_seconds must be at least backoff_seconds")
        return self

    def delay_before_attempt(self, attempt: int) -> float:
        """Deterministic capped exponential delay (shared with the runtime harness)."""
        policy = RetryPolicy(
            max_retries=self.max_retries,
            timeout_seconds=self.timeout_seconds,
            backoff_seconds=self.backoff_seconds,
            max_backoff_seconds=self.max_backoff_seconds,
        )
        return policy.delay_before_attempt(attempt)


class SearchOutcome(BaseModel):
    """Terminal outcome of one reliability-controlled provider call."""

    model_config = ConfigDict(frozen=True)

    success: bool
    provider: str
    hits: list[SearchHit] = Field(default_factory=list)
    attempts: int = Field(default=1, ge=1)
    failures: list[SearchFailure] = Field(default_factory=list)


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _looks_blocked(body: str) -> bool:
    lowered = body[:8000].casefold()
    return any(marker in lowered for marker in _BLOCKED_MARKERS)


def classify_search_error(
    error: BaseException | None = None,
    *,
    status_code: int | None = None,
    body: str = "",
) -> SearchFailureKind:
    """Map an exception or HTTP status to the normalized failure taxonomy."""
    status = status_code
    if status is None and isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code

    if status is not None:
        if status == 429:
            return SearchFailureKind.RATE_LIMITED
        if status in (202, 401, 403) or _looks_blocked(body):
            return SearchFailureKind.BLOCKED
        if status in (400, 404, 405, 410, 422):
            return SearchFailureKind.INVALID_RESPONSE
        if status >= 500:
            return SearchFailureKind.NETWORK

    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return SearchFailureKind.TIMEOUT
    if isinstance(error, (ValueError, KeyError, TypeError)):
        return SearchFailureKind.INVALID_RESPONSE
    if isinstance(error, httpx.RequestError):
        return SearchFailureKind.NETWORK
    return SearchFailureKind.UNKNOWN


def _extract_rows(payload: Any, label: str) -> Sequence[Any]:
    if isinstance(payload, Mapping):
        if "results" not in payload:
            raise InvalidSearchResponse(f"{label}: response is missing 'results'")
        rows = payload["results"]
    elif isinstance(payload, (list, tuple)):
        rows = payload
    else:
        raise InvalidSearchResponse(f"{label}: response must be an object with 'results' or a list")
    if not isinstance(rows, (list, tuple)):
        raise InvalidSearchResponse(f"{label}: 'results' must be a list")
    return rows


def _validate_row(row: Any, label: str) -> SearchHit:
    if not isinstance(row, Mapping):
        raise InvalidSearchResponse(f"{label}: result item is not an object")
    url = row.get("url")
    if not isinstance(url, str) or not _is_http_url(url.strip()):
        raise InvalidSearchResponse(f"{label}: result item has no valid http(s) url")
    title = row.get("title", "")
    snippet = row.get("snippet", "")
    if not isinstance(title, str) or not isinstance(snippet, str):
        raise InvalidSearchResponse(f"{label}: result title/snippet must be strings")
    return SearchHit(
        url=url.strip(),
        title=" ".join(title.split()),
        snippet=" ".join(snippet.split()),
    )


def validate_search_response(payload: Any, *, limit: int, provider: str = "") -> list[SearchHit]:
    """Validate a provider payload before any of its rows can become evidence.

    Accepts either a mapping with a ``results`` list or a bare list of result
    mappings. Malformed rows are rejected outright (no silent row repair), so
    a broken provider cannot inject invented titles, URLs or snippets.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")
    label = provider or "provider"
    rows = _extract_rows(payload, label)

    hits: list[SearchHit] = []
    seen: set[str] = set()
    for row in rows:
        hit = _validate_row(row, label)
        if hit.url in seen:
            continue
        seen.add(hit.url)
        hits.append(hit)
        if len(hits) >= limit:
            break
    return hits


class SearchReliability:
    """Run one provider call with bounded retries and validated output."""

    def __init__(
        self,
        config: SearchReliabilityConfig | None = None,
        *,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.config = config or SearchReliabilityConfig()
        self._sleeper = sleeper

    async def _prepare_attempt(
        self,
        cfg: SearchReliabilityConfig,
        deadline: float | None,
        attempt: int,
    ) -> float | None:
        """Wait for backoff and return this attempt's timeout, or None if out of budget."""
        if deadline is not None and time.monotonic() >= deadline:
            return None
        if attempt > 1:
            delay = cfg.delay_before_attempt(attempt)
            if delay:
                if deadline is not None and time.monotonic() + delay >= deadline:
                    return None
                await self._sleeper(delay)
        timeout = cfg.timeout_seconds
        if deadline is not None:
            timeout = min(timeout, max(0.001, deadline - time.monotonic()))
        return timeout

    async def run(
        self,
        provider: str,
        call: Callable[[], Awaitable[Any]],
        *,
        limit: int,
        config: SearchReliabilityConfig | None = None,
    ) -> SearchOutcome:
        """Return validated hits or a failure record; never invent hits.

        ``config`` lets a caller shorten the deadline per provider (e.g. to
        preserve an overall search deadline) without replacing the injected
        sleeper used by tests.
        """
        if limit < 1:
            raise ValueError("limit must be at least 1")
        cfg = config or self.config
        deadline = time.monotonic() + cfg.total_budget_seconds if cfg.total_budget_seconds > 0 else None
        failures: list[SearchFailure] = []
        max_attempts = cfg.max_retries + 1

        for attempt in range(1, max_attempts + 1):
            attempt_timeout = await self._prepare_attempt(cfg, deadline, attempt)
            if attempt_timeout is None:
                failures.append(_budget_exhausted(provider, attempt))
                return SearchOutcome(success=False, provider=provider, attempts=attempt, failures=failures)
            # A-05: charge BEFORE the HTTP call and outside the provider-error
            # handler, so a budget failure is never retried or hidden as a
            # provider failure. No request is sent once the budget is spent.
            charge_active_external_request(f"search:{provider}")
            try:
                payload = await asyncio.wait_for(call(), timeout=attempt_timeout)
            except Exception as exc:  # provider failures are data, never evidence
                kind = (
                    SearchFailureKind.TIMEOUT
                    if isinstance(exc, (asyncio.TimeoutError, TimeoutError))
                    else classify_search_error(exc)
                )
                failures.append(
                    SearchFailure(
                        provider=provider,
                        kind=kind,
                        message=_safe_message(exc),
                        attempt=attempt,
                        retryable=kind in cfg.retryable_kinds,
                    )
                )
                if kind in cfg.retryable_kinds and attempt < max_attempts:
                    continue
                return SearchOutcome(
                    success=False,
                    provider=provider,
                    attempts=attempt,
                    failures=failures,
                )

            try:
                hits = validate_search_response(payload, limit=limit, provider=provider)
            except InvalidSearchResponse as exc:
                failures.append(
                    SearchFailure(
                        provider=provider,
                        kind=SearchFailureKind.INVALID_RESPONSE,
                        message=_safe_message(exc),
                        attempt=attempt,
                        retryable=False,
                    )
                )
                return SearchOutcome(
                    success=False,
                    provider=provider,
                    attempts=attempt,
                    failures=failures,
                )
            return SearchOutcome(
                success=True,
                provider=provider,
                hits=hits,
                attempts=attempt,
                failures=failures,
            )

        raise AssertionError("Bounded search retry loop exited without an outcome")


def _budget_exhausted(provider: str, attempt: int) -> SearchFailure:
    """Sanitized timeout record for a provider that used its total time budget."""
    return SearchFailure(
        provider=provider,
        kind=SearchFailureKind.TIMEOUT,
        message="provider total time budget exhausted",
        attempt=attempt,
        retryable=True,
    )


def _safe_message(error: BaseException) -> str:
    # Key/token redaction is global; query-string stripping is intentionally
    # narrowed to search-provider exception text (GET backends put the research
    # topic in the URL) so citation URLs elsewhere keep their parameters.
    text = redact_search_query(redact_text(str(error).strip())) or type(error).__name__
    return text[:_MAX_MESSAGE_CHARS]


async def search_with_reliability(
    call: Callable[[], Awaitable[Any]],
    *,
    provider: str,
    limit: int,
    config: SearchReliabilityConfig | None = None,
    sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> SearchOutcome:
    """Convenience wrapper around :class:`SearchReliability`."""
    return await SearchReliability(config, sleeper=sleeper).run(provider, call, limit=limit)
