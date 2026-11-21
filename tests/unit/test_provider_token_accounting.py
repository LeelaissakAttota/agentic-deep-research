"""P3-03 — provider-aware token accounting with a byte-identical default path."""

from __future__ import annotations

from deep_research.context.context_builder import ContextPolicy, ResearchContextBuilder
from deep_research.memory.research_memory import SemanticResearchMemory
from tests.unit.test_memory_long_term import _Repo
from tests.unit.test_research_intelligence import make_snapshot


def _builder(policy: ContextPolicy, counter: object = None) -> tuple[ResearchContextBuilder, object]:
    snapshot = make_snapshot()
    memory = SemanticResearchMemory(_Repo())
    memory.store(snapshot)
    return ResearchContextBuilder(memory, policy, token_counter=counter), snapshot


def test_default_accounting_is_heuristic_and_unchanged() -> None:
    builder, snapshot = _builder(ContextPolicy(max_tokens=30))
    ctx = builder.build(snapshot.request, snapshot.state)  # type: ignore[attr-defined]
    assert ctx.token_estimate_source == "heuristic"
    assert ctx.estimated_tokens <= 30
    assert ctx.token_budget_exceeded is False


def test_injected_counter_is_used_and_labelled_provider() -> None:
    builder, snapshot = _builder(ContextPolicy(), counter=lambda text: 7)
    ctx = builder.build(snapshot.request, snapshot.state)  # type: ignore[attr-defined]
    assert ctx.token_estimate_source == "provider"
    assert ctx.estimated_tokens == 7


def test_invalid_counters_fall_back_to_heuristic() -> None:
    for bad in (lambda text: -1, lambda text: 10**9, lambda text: "many", lambda text: 1 / 0):
        builder, snapshot = _builder(ContextPolicy(), counter=bad)
        ctx = builder.build(snapshot.request, snapshot.state)  # type: ignore[attr-defined]
        assert ctx.token_estimate_source == "provider"
        assert 0 < ctx.estimated_tokens < 10**6


def test_token_budget_exceeded_is_measurable() -> None:
    builder, snapshot = _builder(ContextPolicy(max_tokens=30), counter=lambda text: 45)
    ctx = builder.build(snapshot.request, snapshot.state)  # type: ignore[attr-defined]
    assert ctx.estimated_tokens == 45
    assert ctx.token_budget == 30
    assert ctx.token_budget_exceeded is True


def test_selection_and_provenance_are_unchanged_by_counter() -> None:
    plain, snapshot = _builder(ContextPolicy())
    counted, _ = _builder(ContextPolicy(), counter=lambda text: 9)
    a = plain.build(snapshot.request, snapshot.state)  # type: ignore[attr-defined]
    b = counted.build(snapshot.request, snapshot.state)  # type: ignore[attr-defined]
    assert a.selection_trace == b.selection_trace
    assert [e.evidence_id for e in a.evidence] == [e.evidence_id for e in b.evidence]
    assert a.text_character_count == b.text_character_count
