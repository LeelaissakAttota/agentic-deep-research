"""Opt-in monetary cost estimates (P4-02) and hard budget pre-reservation (P8-06).

``PriceCatalog``/``estimate`` stay advisory: they never affect budgets, routing or
execution, use no network, and are `unknown` rather than fabricated when pricing
evidence is missing. Separately, the opt-in ``CostBudget`` enforces a configured
monetary cap by pre-reserving an explicit worst-case amount and failing closed
when it would be exceeded. The shipped catalog is versioned but empty until an
operator supplies prices.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from pydantic import BaseModel, Field

from deep_research.runtime.contracts import BudgetUsage, CostEstimate, FailureKind, RuntimeControlError


class PriceCatalog(BaseModel):
    """Versioned offline price catalog: blended USD per 1M tokens by model id."""

    schema_version: int = 1
    version: str
    as_of: str
    currency: str = "USD"
    prices_per_million_tokens: dict[str, float] = Field(default_factory=dict)
    # Step 5: model ids that cost nothing (besides any id ending in ":free").
    free_models: list[str] = Field(default_factory=list)


def load_catalog(path: str | Path) -> PriceCatalog | None:
    """Load a catalog, returning None on any malformed or missing evidence."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        catalog = PriceCatalog.model_validate(payload)
    except (OSError, ValueError, TypeError):
        return None
    if not catalog.version.strip() or not catalog.as_of.strip():
        return None
    if any(not isinstance(value, (int, float)) or value < 0 for value in catalog.prices_per_million_tokens.values()):
        return None
    return catalog


def estimate(usage: BudgetUsage, model_ids: list[str], catalog: PriceCatalog | None) -> CostEstimate:
    """Compute a labelled estimate from measured tokens only; never guess prices."""
    prices = catalog.prices_per_million_tokens if catalog is not None else {}
    by_model: dict[str, float | None] = {model: prices.get(model) for model in model_ids}
    if catalog is None:
        return CostEstimate(status="unknown", reason="no_catalog", by_model=by_model)
    matched = [model for model in model_ids if model in prices]
    if not matched:
        return CostEstimate(
            status="unknown",
            reason="missing_price",
            catalog_version=catalog.version,
            catalog_as_of=catalog.as_of,
            currency=catalog.currency,
            by_model=by_model,
        )
    if len(matched) != 1 or not model_ids:
        return CostEstimate(
            status="unknown",
            reason="ambiguous_model_split",
            catalog_version=catalog.version,
            catalog_as_of=catalog.as_of,
            currency=catalog.currency,
            by_model=by_model,
        )
    rate = prices[matched[0]]
    total = round(usage.tokens / 1_000_000.0 * rate, 6)
    return CostEstimate(
        status="estimated",
        catalog_version=catalog.version,
        catalog_as_of=catalog.as_of,
        currency=catalog.currency,
        total=total,
        by_model=by_model,
    )


class CostBudgetExceeded(RuntimeControlError):
    """A pre-reservation would exceed the configured monetary cap."""

    def __init__(self, reserved: float, requested: float, cap: float, *, operation: str) -> None:
        self.reserved_usd = reserved
        self.requested_usd = requested
        self.cap_usd = cap
        super().__init__(
            f"Cost budget exceeded: reserving {requested:.6f} USD (total {reserved + requested:.6f} USD) "
            f"would exceed the {cap:.6f} USD cap",
            failure_kind=FailureKind.BUDGET,
            operation=operation,
            details={"reserved_usd": reserved, "requested_usd": requested, "cap_usd": cap},
        )


class CostBudget:
    """Bounded, opt-in monetary budget with pre-reservation.

    Enforcement is driven entirely by the caller (``research_service`` checks the
    configured cap before this class is used). No network, IO or hidden pricing:
    costs come only from an operator-supplied :class:`PriceCatalog`.
    """

    def __init__(self, cap_usd: float, *, catalog: PriceCatalog | None = None) -> None:
        if not math.isfinite(cap_usd) or cap_usd <= 0:
            raise ValueError("cost cap must be a finite positive number of USD")
        self.cap_usd = float(cap_usd)
        self.catalog = catalog
        self.reserved_usd = 0.0

    def cost_for_tokens(self, tokens: int, model_id: str | None) -> float | None:
        """USD cost for ``tokens`` at ``model_id``; None when pricing evidence is missing."""
        if tokens < 0:
            raise ValueError("tokens cannot be negative")
        if model_id is None or self.catalog is None:
            return None
        rate = self.catalog.prices_per_million_tokens.get(model_id)
        if rate is None:
            return None
        return round(tokens / 1_000_000.0 * rate, 6)

    def would_exceed(self, cost_usd: float) -> bool:
        """True when reserving ``cost_usd`` would breach the cap."""
        if not math.isfinite(cost_usd) or cost_usd < 0:
            raise ValueError("cost must be a finite non-negative number of USD")
        return self.reserved_usd + cost_usd > self.cap_usd + 1e-12

    def reserve(self, cost_usd: float, *, operation: str = "cost.reserve") -> float:
        """Pre-reserve ``cost_usd``; raise :class:`CostBudgetExceeded` when the cap would be exceeded."""
        if self.would_exceed(cost_usd):
            raise CostBudgetExceeded(self.reserved_usd, float(cost_usd), self.cap_usd, operation=operation)
        self.reserved_usd += float(cost_usd)
        return self.reserved_usd

    def snapshot(self) -> dict[str, float]:
        """Sanitized budget state (no catalog contents or credentials)."""
        return {
            "cap_usd": self.cap_usd,
            "reserved_usd": self.reserved_usd,
            "remaining_usd": max(0.0, self.cap_usd - self.reserved_usd),
        }
