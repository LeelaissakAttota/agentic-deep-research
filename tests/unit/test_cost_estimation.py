"""P4-02 — opt-in, labelled and non-authoritative cost estimates."""

from __future__ import annotations

import json
from pathlib import Path

from deep_research.api.research_service import _normalize_runtime
from deep_research.core.config import Settings
from deep_research.runtime.contracts import BudgetUsage, RuntimeLimits
from deep_research.runtime.cost import PriceCatalog, estimate, load_catalog
from deep_research.runtime.harness import ExecutionHarness


def _catalog(**prices: float) -> PriceCatalog:
    return PriceCatalog(version="1", as_of="2026-11-21", prices_per_million_tokens=prices)


def test_cost_estimation_is_opt_in_and_defaults_off() -> None:
    settings = Settings(_env_file=None)
    assert settings.cost_estimation_enabled is False
    assert settings.cost_catalog_path.endswith("price_catalog.json")


def test_catalog_parsing_validation_and_shipped_empty_catalog() -> None:
    shipped = load_catalog(Path("config/price_catalog.json"))
    assert shipped is not None and shipped.prices_per_million_tokens == {}
    assert shipped.version and shipped.as_of


def test_malformed_or_missing_catalog_falls_back_to_none(tmp_path: Path) -> None:
    missing = load_catalog(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"version": "", "as_of": "x"}), encoding="utf-8")
    assert missing is None and load_catalog(bad) is None


def test_estimate_math_and_missing_price_unknown() -> None:
    usage = BudgetUsage(tokens=2_000_000)
    ok = estimate(usage, ["model/a"], _catalog(**{"model/a": 3.0}))
    assert ok.status == "estimated" and ok.total == 6.0
    assert ok.currency == "USD" and ok.catalog_version == "1"

    unknown = estimate(usage, ["model/b"], _catalog(**{"model/a": 3.0}))
    assert unknown.status == "unknown" and unknown.reason == "missing_price"
    assert unknown.total is None and unknown.by_model == {"model/b": None}

    no_catalog = estimate(usage, ["model/a"], None)
    assert no_catalog.status == "unknown" and no_catalog.reason == "no_catalog"


def test_ambiguous_model_split_is_unknown_not_guessed() -> None:
    usage = BudgetUsage(tokens=1_000_000)
    catalog = _catalog(**{"a": 1.0, "b": 2.0})
    result = estimate(usage, ["a", "b"], catalog)
    assert result.status == "unknown" and result.reason == "ambiguous_model_split"
    assert result.total is None


def test_default_report_has_no_cost_estimate() -> None:
    assert ExecutionHarness(RuntimeLimits()).report().cost_estimate is None


def test_estimate_does_not_change_budget_snapshot() -> None:
    harness = ExecutionHarness(RuntimeLimits(), cost_catalog=_catalog(**{"m": 1.0}))
    before = harness.budget.snapshot()
    estimate(before, ["m"], harness._cost_catalog)
    after = harness.budget.snapshot()
    # elapsed_seconds advances with the wall clock; compare accounting fields only.
    assert (after.tokens, after.model_calls, after.tool_calls, after.iterations_started) == (
        before.tokens, before.model_calls, before.tool_calls, before.iterations_started,
    )
    report = harness.report()
    assert report.usage.tokens == before.tokens


def test_runtime_key_order_preserves_cost_estimate() -> None:
    payload = {"usage": {}, "model_ids": [], "cost_estimate": {"status": "unknown"}}
    result = _normalize_runtime(payload)
    assert list(result.keys()).index("cost_estimate") >= 0
