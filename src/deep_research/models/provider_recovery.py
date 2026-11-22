"""Additive provider fallback and failure-isolation helpers (P6-04, P6-06).

These helpers are opt-in and contain no network calls. They provide:

* an explicit, deterministic fallback policy (ordered chain + eligible failure
  kinds + a fallback cap);
* structured, bounded records of *why* a provider failed (redacted, never
  replaced by invented evidence);
* a per-provider try/except boundary (``run_isolated``) so one broken provider
  cannot abort work on the remaining providers;
* explicit ``partial`` metadata for degraded results.

The defaults preserve the existing routed-gateway semantics exactly.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Generic, TypeVar

from deep_research.observability.redaction import redact_text
from deep_research.runtime.contracts import FailureKind, RuntimeControlError

T = TypeVar("T")

_MAX_RECORDS = 100
_MAX_REASON_CHARS = 300


@dataclass(frozen=True)
class FallbackPolicy:
    """Deterministic fallback configuration for a routed model gateway."""

    chain: tuple[str, ...] = ()
    fallback_on: frozenset[FailureKind] = frozenset({FailureKind.TRANSIENT, FailureKind.TIMEOUT})
    max_fallbacks: int | None = None

    def __post_init__(self) -> None:
        if any(not isinstance(name, str) or not name.strip() for name in self.chain):
            raise ValueError("Fallback chain names must be non-blank strings")
        if len(set(self.chain)) != len(self.chain):
            raise ValueError("Fallback chain names must be unique")
        if self.max_fallbacks is not None and self.max_fallbacks < 0:
            raise ValueError("max_fallbacks must be non-negative")

    def allows(self, kind: FailureKind) -> bool:
        return kind in self.fallback_on


@dataclass(frozen=True)
class FallbackRecord:
    """One recorded decision to move from a failed provider to the next."""

    failed_provider: str
    next_provider: str
    failure_kind: str
    reason: str
    attempts: int


@dataclass(frozen=True)
class ProviderFailure:
    """A bounded, structured record of a single provider/tool failure."""

    provider: str
    failure_kind: str
    reason: str
    attempts: int = 0
    tool: str | None = None


@dataclass(frozen=True)
class RequestRecoveryOutcome:
    """Honest per-request view of degradation, independent of prior requests."""

    partial: bool
    successful_provider: str | None
    failures: tuple[ProviderFailure, ...] = ()
    fallbacks: tuple[FallbackRecord, ...] = ()

    def metadata(self) -> dict[str, Any]:
        return {
            "partial": self.partial,
            "successful_provider": self.successful_provider,
            "failed_providers": list(dict.fromkeys(f.provider for f in self.failures)),
            "failure_count": len(self.failures),
            "fallback_count": len(self.fallbacks),
            "failures": [asdict(failure) for failure in self.failures],
            "fallbacks": [asdict(fallback) for fallback in self.fallbacks],
        }


@dataclass(frozen=True)
class IsolationResult(Generic[T]):
    """Results from isolated provider calls, explicitly marked when partial."""

    results: dict[str, T]
    failures: tuple[ProviderFailure, ...] = ()

    @property
    def partial(self) -> bool:
        return bool(self.failures)

    @property
    def failed_providers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(f.provider for f in self.failures))

    def metadata(self) -> dict[str, Any]:
        return {
            "partial": self.partial,
            "successful_providers": list(self.results),
            "failed_providers": list(self.failed_providers),
            "failure_count": len(self.failures),
            "failures": [asdict(failure) for failure in self.failures],
        }


class FailureLedger:
    """Bounded recorder of failed providers/tools for diagnostics and events."""

    def __init__(self, max_records: int = _MAX_RECORDS) -> None:
        if max_records < 1:
            raise ValueError("max_records must be at least 1")
        self.max_records = max_records
        self._records: list[ProviderFailure] = []

    @property
    def failures(self) -> tuple[ProviderFailure, ...]:
        return tuple(self._records)

    def failed_providers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(record.provider for record in self._records))

    def record(
        self,
        provider: str,
        *,
        failure_kind: str,
        reason: str,
        attempts: int = 0,
        tool: str | None = None,
    ) -> ProviderFailure:
        failure = ProviderFailure(
            provider=provider,
            failure_kind=failure_kind,
            reason=_safe_reason(reason),
            attempts=attempts,
            tool=tool,
        )
        if len(self._records) >= self.max_records:
            self._records.pop(0)
        self._records.append(failure)
        return failure

    def record_error(
        self,
        provider: str,
        error: BaseException,
        *,
        tool: str | None = None,
    ) -> ProviderFailure:
        kind, reason, attempts = failure_reason(error)
        return self.record(
            provider,
            failure_kind=kind,
            reason=reason,
            attempts=attempts,
            tool=tool,
        )

    def metadata(self, successful_providers: Sequence[str] = ()) -> dict[str, Any]:
        return {
            "partial": bool(self._records),
            "successful_providers": list(successful_providers),
            "failed_providers": list(self.failed_providers()),
            "failure_count": len(self._records),
            "failures": [asdict(failure) for failure in self._records],
        }

    def clear(self) -> None:
        self._records.clear()


def _safe_reason(reason: str) -> str:
    return redact_text(reason.strip())[:_MAX_REASON_CHARS]


def failure_reason(error: BaseException) -> tuple[str, str, int]:
    """Normalize an exception to ``(failure_kind, reason, attempts)``."""
    if isinstance(error, RuntimeControlError):
        kind = error.failure_kind.value
        details = error.details or {}
        raw = details.get("exception_message") or error.message
        attempts = error.attempts if isinstance(error.attempts, int) else 0
        return kind, _safe_reason(f"{kind}: {raw}"), attempts

    if isinstance(error, TimeoutError):
        kind = FailureKind.TIMEOUT.value
    elif isinstance(error, (ConnectionError, OSError)):
        kind = FailureKind.TRANSIENT.value
    else:
        kind = FailureKind.PERMANENT.value
    message = redact_text(str(error).strip()) or type(error).__name__
    attempts = getattr(error, "attempts", 0)
    if not isinstance(attempts, int) or attempts < 0:
        attempts = 0
    return kind, _safe_reason(f"{kind}: {message}"), attempts


async def run_isolated(
    calls: Mapping[str, Callable[[], Awaitable[T]]],
    *,
    ledger: FailureLedger | None = None,
    tool: str | None = None,
) -> IsolationResult[T]:
    """Run each provider independently; failures are recorded, not propagated.

    Providers are visited in mapping insertion order, so the result is
    deterministic. Only ``Exception`` is contained -- cancellation and system
    exits still propagate.
    """
    records = ledger or FailureLedger()
    existing_ids = {id(failure) for failure in records.failures}
    results: dict[str, T] = {}
    for provider, call in calls.items():
        try:
            results[provider] = await call()
        except Exception as exc:  # one provider must not abort the others
            records.record_error(provider, exc, tool=tool)
    new_failures = tuple(f for f in records.failures if id(f) not in existing_ids)
    return IsolationResult(results=results, failures=new_failures)
