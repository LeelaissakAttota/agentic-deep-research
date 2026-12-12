"""Per-run LLM call budget and the rate-limit stop path.

The budget is a hard, per-run cap on logical gateway calls (not HTTP retries).
When it is exhausted the run stops with a ``RuntimeControlError`` the
orchestrator turns into a terminal status and a partial report, rather than
silently continuing into another provider call.
"""

from __future__ import annotations

from typing import Any

from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.runtime.contracts import FailureKind, OperationKind, RuntimeControlError


class LlmCallBudgetExceeded(RuntimeControlError):
    """The per-run LLM call cap was reached before the next call."""

    def __init__(self, *, limit: int, calls: int, operation: str = "llm") -> None:
        super().__init__(
            f"LLM call budget exhausted ({calls}/{limit})",
            failure_kind=FailureKind.BUDGET,
            operation=operation,
            operation_kind=OperationKind.MODEL,
            details={"budget": "llm_calls", "limit": limit, "calls": calls},
        )
        self.budget_exceeded = True
        self.rate_limited = False


class RateLimitedRunError(RuntimeControlError):
    """OpenRouter returned HTTP 429/daily-limit after bounded retries."""

    def __init__(self, *, retries: int, message: str = "OpenRouter rate limit exhausted") -> None:
        super().__init__(
            message,
            failure_kind=FailureKind.TRANSIENT,
            operation="llm",
            operation_kind=OperationKind.MODEL,
            details={"rate_limited": True, "rate_limit_retries": retries},
        )
        self.rate_limited = True


class CallBudgetModelGateway(ModelGateway):
    """Wrap a gateway and enforce a per-run logical-call cap."""

    def __init__(
        self,
        inner: ModelGateway,
        *,
        max_calls: int,
        counter: list[int] | None = None,
    ) -> None:
        if max_calls < 1:
            raise ValueError("max_calls must be at least 1")
        self._inner = inner
        self._max_calls = max_calls
        self._counter = counter if counter is not None else []

    @property
    def calls(self) -> int:
        return len(self._counter)

    async def generate(self, request: ModelRequest) -> ModelResponse:
        if len(self._counter) >= self._max_calls:
            raise LlmCallBudgetExceeded(limit=self._max_calls, calls=len(self._counter))
        self._counter.append(1)
        return await self._inner.generate(request)

    async def transcribe(self, request: ModelRequest) -> ModelResponse:
        if len(self._counter) >= self._max_calls:
            raise LlmCallBudgetExceeded(limit=self._max_calls, calls=len(self._counter))
        self._counter.append(1)
        return await self._inner.transcribe(request)

    async def health_check(self) -> bool:
        return await self._inner.health_check()

    async def aclose(self) -> None:
        seen: set[int] = set()
        stack: list[Any] = [self._inner]
        while stack:
            obj = stack.pop()
            if obj is None or id(obj) in seen:
                continue
            seen.add(id(obj))
            close = getattr(obj, "aclose", None)
            if callable(close):
                await close()
            for attr in ("_inner", "inner", "_pricing_policy", "_guard"):
                stack.append(getattr(obj, attr, None))
