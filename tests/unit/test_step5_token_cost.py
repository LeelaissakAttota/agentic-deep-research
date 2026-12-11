"""Step 5: per-agent token ledger, free=$0 cost estimate, run budget stop and dashboard table."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from deep_research.api import research_service as rs
from deep_research.core.agents.llm_support import ask_json
from deep_research.core.config import Settings
from deep_research.dashboard.core import token_usage_table, verification_stats
from deep_research.models.metered_gateway import MeteredModelGateway
from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse
from deep_research.runtime.contracts import FailureKind, RuntimeLimits
from deep_research.runtime.cost import CostBudgetExceeded, PriceCatalog
from deep_research.runtime.harness import ExecutionHarness, InMemoryRuntimeObserver
from deep_research.runtime.token_ledger import TokenLedger, current_operation, price_per_million


class UsageGateway(ModelGateway):
    def __init__(self, model_id: str, usage: dict[str, Any]) -> None:
        self.model_id, self.usage, self.calls = model_id, usage, 0

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        return ModelResponse(text='{"ok": true}', model_id=self.model_id, usage=dict(self.usage))

    async def health_check(self) -> bool:
        return True


CATALOG = PriceCatalog(version="t", as_of="2026-12-04", prices_per_million_tokens={"paid/model": 2.0}, free_models=["local-llama"])


def test_price_rules_free_catalog_unknown() -> None:
    assert price_per_million("openrouter/some-model:free", None) == (0.0, "free")
    assert price_per_million("local-llama", CATALOG) == (0.0, "free")
    assert price_per_million("paid/model", CATALOG) == (2.0, "catalog")
    assert price_per_million("other/model", CATALOG) == (None, "unknown")


def test_ledger_groups_per_agent_and_estimates_cost() -> None:
    ledger = TokenLedger()
    ledger.record("planning", "paid/model", {"prompt_tokens": 400_000, "completion_tokens": 100_000})
    ledger.record("planning", "paid/model", {"total_tokens": 500_000})
    ledger.record("evaluation", "x:free", {"total_tokens": 9_000})
    ledger.record("analysis", "other/model", {})  # no usage reported -> conservative 1 token
    rows = {(r["agent"], r["model_id"]): r for r in ledger.rows(CATALOG)}
    planner = rows[("planner", "paid/model")]
    assert (planner["calls"], planner["total_tokens"], planner["cost_usd"]) == (2, 1_000_000, 2.0)
    assert planner["prompt_tokens"] == 400_000 and planner["completion_tokens"] == 100_000
    assert rows[("evaluator", "x:free")]["cost_usd"] == 0.0
    assert rows[("analyst", "other/model")]["cost_usd"] is None
    summary = ledger.summary(CATALOG)
    assert summary["cost"] == {"status": "partial", "total_usd": 2.0, "currency": "USD", "catalog_version": "t"}
    assert summary["calls"] == 4 and ledger.spent_usd(CATALOG) == 2.0
    only_free = TokenLedger()
    only_free.record("planning", "m:free", {"total_tokens": 10})
    assert only_free.summary(None)["cost"]["status"] == "estimated"
    assert only_free.summary(None)["cost"]["total_usd"] == 0.0


def test_ledger_never_stores_text() -> None:
    ledger = TokenLedger()
    ledger.record("planning", "m", {"total_tokens": 3, "prompt": "SECRET PROMPT", "api_key": "sk-x"})
    assert "SECRET" not in json.dumps(ledger.summary(None)) and "sk-x" not in json.dumps(ledger.summary(None))


def test_ask_json_attributes_tokens_to_the_calling_agent() -> None:
    ledger = TokenLedger()
    inner = UsageGateway("m:free", {"total_tokens": 42})
    gateway = MeteredModelGateway(
        inner, lambda _t: None, record_usage=lambda model, usage: ledger.record(current_operation(), model, usage)
    )

    async def go() -> None:
        await ask_json(gateway, "p", max_tokens=10, timeout_seconds=5, operation="planning")
        await ask_json(gateway, "p", max_tokens=10, timeout_seconds=5, operation="evaluation")
        await ask_json(gateway, "p", max_tokens=10, timeout_seconds=5)

    asyncio.run(go())
    assert [e.agent for e in ledger.entries()] == ["planner", "evaluator", "unattributed"]
    assert current_operation() == "unattributed"  # attribution does not leak after the call


def test_ledger_hook_failure_never_fails_the_call() -> None:
    def boom(_m: Any, _u: Any) -> None:
        raise RuntimeError("db down")

    seen: list[int] = []
    gateway = MeteredModelGateway(UsageGateway("m", {"total_tokens": 7}), seen.append, record_usage=boom)
    asyncio.run(gateway.generate(ModelRequest(prompt="x")))
    assert seen == [7]


def _app_with_run(tmp_path: Path, cap: float, model: str) -> tuple[rs.ResearchApplication, rs._RunContext]:
    catalog = tmp_path / "prices.json"
    catalog.write_text(
        json.dumps({"version": "t", "as_of": "2026-12-04", "prices_per_million_tokens": {"paid/model": 1000.0}}), encoding="utf-8"
    )
    app = rs.ResearchApplication(Settings(_env_file=None, cost_hard_cap_usd=cap, cost_catalog_path=str(catalog)), session_repository=None)
    harness = ExecutionHarness(RuntimeLimits(max_tokens_total=10_000_000), observer=InMemoryRuntimeObserver(max_events=50))
    return app, rs._RunContext(harness=harness)


def test_run_budget_stops_the_next_model_call_once_spend_reaches_cap(tmp_path: Path) -> None:
    app, ctx = _app_with_run(tmp_path, cap=0.5, model="paid/model")
    app._check_run_spend(ctx, "planning")  # nothing spent yet: allowed
    ctx.token_ledger.record("planning", "paid/model", {"total_tokens": 400})  # 0.40 USD
    app._check_run_spend(ctx, "evaluation")  # below cap: allowed
    ctx.token_ledger.record("evaluation", "paid/model", {"total_tokens": 100})  # total 0.50 USD
    with pytest.raises(CostBudgetExceeded) as caught:
        app._check_run_spend(ctx, "analysis")
    assert caught.value.failure_kind == FailureKind.BUDGET
    from deep_research.core.orchestration.master_research_orchestrator import _run_level_control_error

    assert _run_level_control_error(caught.value) is caught.value  # orchestrator treats it as a run-level stop


def test_free_models_never_trip_the_run_budget(tmp_path: Path) -> None:
    app, ctx = _app_with_run(tmp_path, cap=0.01, model="x:free")
    ctx.token_ledger.record("planning", "x:free", {"total_tokens": 5_000_000})
    app._check_run_spend(ctx, "evaluation")


def test_cap_zero_disables_the_run_budget(tmp_path: Path) -> None:
    app, ctx = _app_with_run(tmp_path, cap=0.0, model="paid/model")
    ctx.token_ledger.record("planning", "paid/model", {"total_tokens": 5_000_000})
    app._check_run_spend(ctx, "evaluation")


def test_charge_hook_installed_by_the_orchestrator_enforces_the_run_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, ctx = _app_with_run(tmp_path, cap=0.5, model="paid/model")
    monkeypatch.setattr(rs.ResearchApplication, "_agent_gateway", lambda self: None)
    token = rs._RUN_CONTEXT.set(ctx)
    try:
        app._build_orchestrator()
        hook = rs._current_run().budget_hook
        assert hook is not None
        hook("planning")
        rs._current_run().token_ledger.record("planning", "paid/model", {"total_tokens": 600})
        with pytest.raises(CostBudgetExceeded):
            hook("evaluation")
    finally:
        rs._RUN_CONTEXT.reset(token)


def test_bounded_gateway_feeds_the_run_ledger(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from deep_research.core import provider_wiring as pw

    monkeypatch.setattr(pw, "build_provider_gateway", lambda *a, **k: UsageGateway("m:free", {"total_tokens": 11}))
    app, ctx = _app_with_run(tmp_path, cap=0.0, model="m:free")
    token = rs._RUN_CONTEXT.set(ctx)
    try:
        gateway = app._bounded_gateway("text_generation")  # type: ignore[arg-type]
        assert gateway is not None
        asyncio.run(ask_json(gateway, "p", max_tokens=5, timeout_seconds=5, operation="report_summary"))
        report = app._token_usage_report(ctx, "run-1")
    finally:
        rs._RUN_CONTEXT.reset(token)
    assert report is not None and report["rows"][0]["agent"] == "reporter"
    assert report["rows"][0]["total_tokens"] == 11 and report["cost"]["total_usd"] == 0.0
    assert "persisted" not in report  # store is off by default


def test_postgres_store_without_table_or_tenant_never_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from deep_research.persistence import token_usage_store as store

    assert store.persist(lambda: None, "t1", "r", [{"agent": "a"}]) == "no_database"
    assert store.persist(lambda: None, None, "r", [{"agent": "a"}]) == "no_tenant"

    def broken() -> Any:
        raise RuntimeError("postgresql://user:pw@host/db")

    assert store.persist(broken, "t1", "r", [{"agent": "a"}]) == "error:RuntimeError"  # no URL text


def test_dashboard_table_and_cost_line() -> None:
    report = {
        "token_usage": {
            "rows": [
                {
                    "agent": "planner",
                    "model_id": "m:free",
                    "calls": 1,
                    "prompt_tokens": 5,
                    "completion_tokens": 2,
                    "total_tokens": 7,
                    "cost_usd": 0.0,
                    "price_source": "free",
                },
                {
                    "agent": "analyst",
                    "model_id": "u",
                    "calls": 1,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 1,
                    "cost_usd": None,
                    "price_source": "unknown",
                },
            ],
            "calls": 2,
            "total_tokens": 8,
            "cost": {"status": "partial", "total_usd": 0.0, "currency": "USD"},
            "budget_usd": 1.0,
        }
    }
    table = token_usage_table(report)
    assert table is not None and [r["cost (USD)"] for r in table["rows"]] == ["0.000000", "unknown"]
    assert "8 tokens" in table["line"] and "partial" in table["line"] and "run budget USD 1.00" in table["line"]
    assert token_usage_table({}) is None
    run = {"params": {"mode": "live"}, "result": {}}
    assert "partial: some prices unknown" in verification_stats(run, report)["cost"]
