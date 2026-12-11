"""P4-02 — opt-in, labelled and non-authoritative cost estimates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import SecretStr

from deep_research.api.research_service import ResearchApplication, ResearchSubmission, _normalize_runtime
from deep_research.core.config import Settings
from deep_research.runtime.contracts import BudgetUsage, FailureKind, RuntimeLimits
from deep_research.runtime.cost import CostBudget, CostBudgetExceeded, PriceCatalog, estimate, load_catalog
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
        before.tokens,
        before.model_calls,
        before.tool_calls,
        before.iterations_started,
    )
    report = harness.report()
    assert report.usage.tokens == before.tokens


def test_runtime_key_order_preserves_cost_estimate() -> None:
    payload = {"usage": {}, "model_ids": [], "cost_estimate": {"status": "unknown"}}
    result = _normalize_runtime(payload)
    assert list(result.keys()).index("cost_estimate") >= 0


# --- P8-06: hard cost cap / pre-reservation --------------------------------------


def test_cost_budget_pre_reservation_and_hard_cap() -> None:
    budget = CostBudget(1.0, catalog=_catalog(**{"m": 1.0}))
    assert budget.cost_for_tokens(500_000, "m") == 0.5
    assert budget.would_exceed(1.0) is False
    assert budget.reserve(0.4) == 0.4
    assert budget.reserve(0.6) == 1.0
    with pytest.raises(CostBudgetExceeded) as exc:
        budget.reserve(0.01)
    assert exc.value.failure_kind is FailureKind.BUDGET
    assert exc.value.cap_usd == 1.0 and exc.value.requested_usd == 0.01
    assert budget.reserved_usd == 1.0  # a rejected reservation is not charged
    assert budget.snapshot()["remaining_usd"] == 0.0


def test_cost_budget_never_fabricates_prices_and_validates_inputs() -> None:
    budget = CostBudget(1.0, catalog=_catalog(**{"m": 1.0}))
    assert budget.cost_for_tokens(1_000_000, "missing") is None
    assert budget.cost_for_tokens(1_000_000, None) is None
    assert CostBudget(1.0).cost_for_tokens(1_000_000, "m") is None  # no catalog
    with pytest.raises(ValueError):
        CostBudget(0)
    with pytest.raises(ValueError):
        budget.reserve(-1)
    with pytest.raises(ValueError):
        budget.cost_for_tokens(-1, "m")


def test_cost_cap_disabled_by_default_is_noop() -> None:
    settings = Settings(_env_file=None)
    assert settings.cost_hard_cap_usd == 0.0
    assert ResearchApplication(settings)._cost_cap_rejection() is None


def test_cost_cap_ignored_for_deterministic_runs() -> None:
    settings = Settings(_env_file=None, cost_hard_cap_usd=0.01, openrouter_model="m")
    app = ResearchApplication(settings)
    assert app.agentic is False
    assert app._cost_cap_rejection() is None


@pytest.mark.asyncio
async def test_submit_rejects_when_worst_case_cost_exceeds_cap(tmp_path: Path) -> None:
    catalog = tmp_path / "prices.json"
    catalog.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "version": "1",
                "as_of": "2026-11-22",
                "prices_per_million_tokens": {"m": 1000.0},
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(
        _env_file=None,
        cost_hard_cap_usd=1.0,
        cost_catalog_path=str(catalog),
        openrouter_model="m",
        max_tokens_total=50_000,
        research_mode="live",
        agent_mode="llm",
        openrouter_api_key=SecretStr("test-key"),
    )
    app = ResearchApplication(settings)
    response = await app.submit(ResearchSubmission(objective="costly research"))
    assert response.status == "failed"
    assert "cost budget exceeded" in (response.error or "").lower()


@pytest.mark.asyncio
async def test_submit_proceeds_when_worst_case_cost_fits_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = tmp_path / "prices.json"
    catalog.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "version": "1",
                "as_of": "2026-11-22",
                "prices_per_million_tokens": {"m": 1.0},
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(
        _env_file=None,
        cost_hard_cap_usd=1_000.0,
        cost_catalog_path=str(catalog),
        openrouter_model="m",
        max_tokens_total=50_000,
        research_mode="live",
        agent_mode="llm",
        openrouter_api_key=SecretStr("test-key"),
    )
    app = ResearchApplication(settings)
    assert app._cost_cap_rejection() is None

    def boom(self: ResearchApplication) -> object:
        raise RuntimeError("past cap check")

    # The sentinel proves submit continued past the cap check (no orchestrator run).
    monkeypatch.setattr(ResearchApplication, "_build_orchestrator", boom)
    with pytest.raises(RuntimeError, match="past cap check"):
        await app.submit(ResearchSubmission(objective="ok"))
