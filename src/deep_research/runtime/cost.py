"""Opt-in, labelled monetary cost estimates (P4-02).

Estimates are advisory only: they never affect budgets, routing or execution, use
no network, and are `unknown` rather than fabricated when pricing evidence is
missing. The repository has no authoritative pricing source, so the shipped
catalog is versioned but empty until an operator supplies prices.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from deep_research.runtime.contracts import BudgetUsage, CostEstimate


class PriceCatalog(BaseModel):
    """Versioned offline price catalog: blended USD per 1M tokens by model id."""

    schema_version: int = 1
    version: str
    as_of: str
    currency: str = "USD"
    prices_per_million_tokens: dict[str, float] = Field(default_factory=dict)


def load_catalog(path: str | Path) -> PriceCatalog | None:
    """Load a catalog, returning None on any malformed or missing evidence."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        catalog = PriceCatalog.model_validate(payload)
    except (OSError, ValueError, TypeError):
        return None
    if not catalog.version.strip() or not catalog.as_of.strip():
        return None
    if any(not isinstance(value, (int, float)) or value < 0 for value in
           catalog.prices_per_million_tokens.values()):
        return None
    return catalog


def estimate(usage: BudgetUsage, model_ids: list[str],
             catalog: PriceCatalog | None) -> CostEstimate:
    """Compute a labelled estimate from measured tokens only; never guess prices."""
    prices = catalog.prices_per_million_tokens if catalog is not None else {}
    by_model: dict[str, float | None] = {model: prices.get(model) for model in model_ids}
    if catalog is None:
        return CostEstimate(status="unknown", reason="no_catalog", by_model=by_model)
    matched = [model for model in model_ids if model in prices]
    if not matched:
        return CostEstimate(
            status="unknown", reason="missing_price", catalog_version=catalog.version,
            catalog_as_of=catalog.as_of, currency=catalog.currency, by_model=by_model,
        )
    if len(matched) != 1 or not model_ids:
        return CostEstimate(
            status="unknown", reason="ambiguous_model_split", catalog_version=catalog.version,
            catalog_as_of=catalog.as_of, currency=catalog.currency, by_model=by_model,
        )
    rate = prices[matched[0]]
    total = round(usage.tokens / 1_000_000.0 * rate, 6)
    return CostEstimate(
        status="estimated", catalog_version=catalog.version, catalog_as_of=catalog.as_of,
        currency=catalog.currency, total=total, by_model=by_model,
    )
