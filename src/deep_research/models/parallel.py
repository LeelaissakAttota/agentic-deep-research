"""Bounded concurrency for model calls (Phase 8 / P2-05).

The orchestrator already runs independent research tasks concurrently. This wrapper caps how many
model calls may be in flight at once for one application run. It delegates every call to the
existing gateway exactly once, so harness/budget accounting, retry, timeout and failure semantics
remain those of the wrapped gateway. Results are not reordered: callers keep their own collection
order (``asyncio.gather`` preserves input order).
"""

from __future__ import annotations

import asyncio

from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse


class BoundedModelGateway(ModelGateway):
    """Limit concurrent model calls with an asyncio semaphore, delegating unchanged."""

    def __init__(self, inner: ModelGateway, *, max_concurrent: int = 2,
                 limiter: asyncio.Semaphore | None = None) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self._inner = inner
        self._limiter = limiter if limiter is not None else asyncio.Semaphore(max_concurrent)
        self.max_concurrent = max_concurrent

    async def generate(self, request: ModelRequest) -> ModelResponse:
        async with self._limiter:
            return await self._inner.generate(request)

    async def transcribe(self, request: ModelRequest) -> ModelResponse:
        async with self._limiter:
            return await self._inner.transcribe(request)

    async def health_check(self) -> bool:
        async with self._limiter:
            return await self._inner.health_check()
