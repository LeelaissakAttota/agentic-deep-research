"""Step 5: per-run, per-agent token ledger with an offline cost estimate.

Every metered model call (``MeteredModelGateway``) is attributed to the agent
operation that made it (``ask_json(..., operation=...)`` sets a ContextVar for
the duration of the call). The ledger only stores counts and model ids - never
prompts, replies or credentials.

Cost rules (no network, never fabricated):

* a model id ending in ``:free`` (OpenRouter free tier) or listed in the
  catalog's ``free_models`` costs ``0.0``;
* otherwise the catalog's ``prices_per_million_tokens`` rate is used;
* a model with no price evidence is ``None`` (``unknown``), never guessed.
"""

from __future__ import annotations

import contextvars
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from deep_research.runtime.cost import PriceCatalog

UNATTRIBUTED = "unattributed"

# Operation label (the same strings the agents pass to their budget hook) -> agent.
AGENT_FOR_OPERATION: dict[str, str] = {
    "planning": "planner",
    "tool_choice": "researcher",
    "analysis": "analyst",
    "evaluation": "evaluator",
    "report_summary": "reporter",
    "claim_verification": "verifier",
    "reflection": "learning",
    "followup": "assistant",
}

_OPERATION: contextvars.ContextVar[str | None] = contextvars.ContextVar("adr_model_operation", default=None)


def current_operation() -> str:
    return _OPERATION.get() or UNATTRIBUTED


@contextmanager
def attributed(operation: str | None) -> Iterator[None]:
    """Attribute model calls made inside the block to ``operation`` (no-op for None)."""
    if not operation:
        yield
        return
    token = _OPERATION.set(operation)
    try:
        yield
    finally:
        _OPERATION.reset(token)


def is_free_model(model_id: str, catalog: PriceCatalog | None) -> bool:
    model = model_id.strip()
    if model.endswith(":free"):
        return True
    return catalog is not None and model in set(catalog.free_models)


def price_per_million(model_id: str, catalog: PriceCatalog | None) -> tuple[float | None, str]:
    """(USD per 1M tokens, source) where source is ``free``, ``catalog`` or ``unknown``."""
    if is_free_model(model_id, catalog):
        return 0.0, "free"
    if catalog is not None and model_id in catalog.prices_per_million_tokens:
        return float(catalog.prices_per_million_tokens[model_id]), "catalog"
    return None, "unknown"


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


@dataclass(frozen=True)
class TokenEntry:
    agent: str
    model_id: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class TokenLedger:
    """Thread-safe, bounded list of model-call token counts for one run."""

    MAX_ENTRIES = 10_000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: list[TokenEntry] = []
        self.dropped = 0

    def record(self, operation: str, model_id: Any, usage: Any, *, fallback_tokens: int = 1) -> None:
        usage = usage if isinstance(usage, dict) else {}
        prompt = _count(usage.get("prompt_tokens"))
        completion = _count(usage.get("completion_tokens"))
        total = _count(usage.get("total_tokens")) or (prompt + completion) or fallback_tokens
        agent = AGENT_FOR_OPERATION.get(operation, operation if operation else UNATTRIBUTED)[:64]
        entry = TokenEntry(agent, (str(model_id) if model_id else "unknown")[:200], prompt, completion, total)
        with self._lock:
            if len(self._entries) >= self.MAX_ENTRIES:
                self.dropped += 1
                return
            self._entries.append(entry)

    def entries(self) -> list[TokenEntry]:
        with self._lock:
            return list(self._entries)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def rows(self, catalog: PriceCatalog | None) -> list[dict[str, Any]]:
        """One row per (agent, model): calls, token counts, cost (None = unknown)."""
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for entry in self.entries():
            row = grouped.setdefault(
                (entry.agent, entry.model_id),
                {
                    "agent": entry.agent,
                    "model_id": entry.model_id,
                    "calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                },
            )
            row["calls"] += 1
            row["prompt_tokens"] += entry.prompt_tokens
            row["completion_tokens"] += entry.completion_tokens
            row["total_tokens"] += entry.total_tokens
        for row in grouped.values():
            rate, source = price_per_million(row["model_id"], catalog)
            row["price_source"] = source
            row["cost_usd"] = None if rate is None else round(row["total_tokens"] / 1_000_000.0 * rate, 6)
        return sorted(grouped.values(), key=lambda r: (r["agent"], r["model_id"]))

    def spent_usd(self, catalog: PriceCatalog | None) -> float:
        """Known spend so far (free = 0; unknown prices are not counted)."""
        known: list[float] = [float(r["cost_usd"]) for r in self.rows(catalog) if r["cost_usd"] is not None]
        return round(sum(known), 6)

    def summary(self, catalog: PriceCatalog | None) -> dict[str, Any]:
        rows = self.rows(catalog)
        known = [r for r in rows if r["cost_usd"] is not None]
        status = "estimated" if rows and len(known) == len(rows) else ("partial" if known else "unknown")
        return {
            "rows": rows,
            "calls": sum(r["calls"] for r in rows),
            "total_tokens": sum(r["total_tokens"] for r in rows),
            "cost": {
                "status": status,
                "total_usd": round(sum(r["cost_usd"] for r in known), 6) if known else None,
                "currency": catalog.currency if catalog is not None else "USD",
                "catalog_version": catalog.version if catalog is not None else None,
            },
            "dropped_entries": self.dropped,
        }
