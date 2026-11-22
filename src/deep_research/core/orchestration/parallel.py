"""P8-03: bounded task execution with deterministic, isolated evidence aggregation.

The model-call gateway is already bounded (P2-05). This module adds the missing
task-level concurrency cap without changing result ordering: tasks are created
only when a slot is free, results are settled in input order, and each task's
evidence stays attributed to that task before being deduplicated into session
state. Pure async infrastructure — no network, model or database calls.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar, cast
from uuid import UUID

from deep_research.domain.research.research_task import ResearchTask

T = TypeVar("T")

TASK_ID = "P8-03"
DEFAULT_MAX_PARALLEL_TASKS = 4
MAX_PARALLEL_TASKS_LIMIT = 16


class InvalidTaskConcurrency(ValueError):
    """Raised when a task-concurrency cap is outside the supported range."""


class BoundedTaskExecutor:
    """Run independent task factories with a hard per-run concurrency cap."""

    def __init__(self, limit: int = DEFAULT_MAX_PARALLEL_TASKS) -> None:
        if limit < 1 or limit > MAX_PARALLEL_TASKS_LIMIT:
            raise InvalidTaskConcurrency(
                f"task concurrency limit must be between 1 and {MAX_PARALLEL_TASKS_LIMIT}"
            )
        self.limit = limit

    async def run(
        self,
        factories: Sequence[Callable[[], Awaitable[T]]],
        *,
        return_exceptions: bool = False,
    ) -> list[T | BaseException]:
        """Execute factories under the cap; results stay in input order."""
        semaphore = asyncio.Semaphore(self.limit)

        async def guarded(factory: Callable[[], Awaitable[T]]) -> T:
            async with semaphore:
                return await factory()

        results: list[Any] = await asyncio.gather(
            *(guarded(factory) for factory in factories),
            return_exceptions=return_exceptions,
        )
        return cast(list[T | BaseException], results)


@dataclass(frozen=True)
class TaskEvidence:
    """Deterministic aggregation of per-task evidence with attribution preserved."""

    completed_task_ids: tuple[UUID, ...]
    failed_task_ids: tuple[UUID, ...]
    evidence_ids: tuple[UUID, ...]
    source_ids: tuple[UUID, ...]
    per_task: tuple[tuple[UUID, tuple[UUID, ...], tuple[UUID, ...]], ...]
    error: str | None


def _unique(items: Sequence[UUID]) -> tuple[UUID, ...]:
    """Stable de-duplication in task (plan) order."""
    return tuple(dict.fromkeys(items))


def aggregate_task_evidence(tasks: Sequence[ResearchTask]) -> TaskEvidence:
    """Aggregate finished task evidence without duplicate or lost writes.

    Tasks are read in plan order; each task's evidence and sources remain in
    ``per_task`` for attribution, while the session-wide lists are deduplicated
    with first-seen ordering. The function is a pure reader of task state.
    """
    completed: list[UUID] = []
    failed: list[UUID] = []
    evidence: list[UUID] = []
    sources: list[UUID] = []
    per_task: list[tuple[UUID, tuple[UUID, ...], tuple[UUID, ...]]] = []
    error: str | None = None

    for task in tasks:
        task_evidence = _unique(task.evidence_gathered)
        task_sources = _unique(task.sources_consulted)
        per_task.append((task.id, task_evidence, task_sources))
        if task.status == "completed":
            completed.append(task.id)
            evidence.extend(task_evidence)
            sources.extend(task_sources)
        elif task.status == "failed":
            failed.append(task.id)
            if task.error:
                # Last failure in plan order wins, matching the legacy merge.
                error = task.error

    return TaskEvidence(
        completed_task_ids=_unique(completed),
        failed_task_ids=_unique(failed),
        evidence_ids=_unique(evidence),
        source_ids=_unique(sources),
        per_task=tuple(per_task),
        error=error,
    )
