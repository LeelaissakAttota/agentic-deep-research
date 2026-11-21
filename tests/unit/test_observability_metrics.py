"""Opt-in, secret-safe Prometheus metrics (P2-06)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from deep_research.models.openrouter_catalog import OpenRouterFreeModelCatalog
from deep_research.observability.metrics import MetricsRegistry, build_metrics, safe_label
from deep_research.runtime.contracts import PermanentExecutionError, RuntimeLimits
from deep_research.runtime.harness import ExecutionHarness
from deep_research.scale.config import ScaleSettings


def test_disabled_registry_is_noop() -> None:
    registry = MetricsRegistry(enabled=False)
    registry.increment("adr_operations_total", kind="model")
    assert registry.render() == "" and registry.snapshot()["metrics"] == []


def test_safe_labels_reject_arbitrary_content() -> None:
    assert safe_label("kind", "model") == "model"
    assert safe_label("outcome", "HIT") == "hit"
    assert safe_label("kind", "prompt: secret user text") == "unknown"
    assert safe_label("user", "anything") == "unknown"


def test_render_prometheus_format_and_histogram() -> None:
    registry = MetricsRegistry(enabled=True)
    registry.increment("adr_operations_total", kind="model")
    registry.increment("adr_operations_total", kind="model")
    registry.increment("adr_operation_failures_total", kind="model", failure_kind="timeout")
    registry.observe("adr_operation_duration_seconds", 0.05, kind="tool")
    text = registry.render()
    assert "# TYPE adr_operations_total counter" in text
    assert 'adr_operations_total{kind="model"} 2' in text
    assert "# TYPE adr_operation_duration_seconds histogram" in text
    assert 'adr_operation_duration_seconds_bucket{kind="tool",le="+Inf"} 1' in text
    assert "adr_operation_duration_seconds_count{kind=\"tool\"} 1" in text
    assert "secret" not in text.lower()


def test_unsupported_metric_rejected() -> None:
    registry = MetricsRegistry(enabled=True)
    with pytest.raises(ValueError):
        registry.increment("user_prompt_total")


def test_namespace_and_build_from_settings() -> None:
    registry = build_metrics(ScaleSettings(_env_file=None, metrics_enabled=True, metrics_namespace="research_app"))
    registry.increment("adr_operations_total", kind="tool")
    assert "research_app_operations_total" in registry.render()
    assert build_metrics(ScaleSettings(_env_file=None)).enabled is False
    with pytest.raises(ValueError):
        MetricsRegistry(enabled=True, namespace="Bad Namespace")


def test_harness_records_operations_and_failures() -> None:
    registry = MetricsRegistry(enabled=True)
    clock = [0.0]
    harness = ExecutionHarness(RuntimeLimits(), metrics=registry, monotonic=lambda: clock[0])
    started = {"value": False}

    async def ok() -> str:
        started["value"] = True
        clock[0] += 0.02
        return "ok"

    async def bad() -> None:
        clock[0] += 0.01
        raise PermanentExecutionError("bad", failure_kind="permanent")

    assert asyncio.run(harness.execute_model("m", ok)) == "ok"
    with pytest.raises(Exception):
        asyncio.run(harness.execute_tool("t", bad))
    text = registry.render()
    assert 'adr_operations_total{kind="model"} 1' in text
    assert 'adr_operations_total{kind="tool"} 1' in text
    assert 'adr_operation_failures_total{failure_kind="permanent",kind="tool"} 1' in text


def test_catalog_cache_hit_and_miss_events() -> None:
    from pydantic import SecretStr

    registry = MetricsRegistry(enabled=True)
    catalog = OpenRouterFreeModelCatalog(api_key=SecretStr("key"), cache_ttl_seconds=60, metrics=registry)

    class _Fake:
        def model_dump(self) -> dict[str, Any]:
            return {"version": 1, "saved_at": 0, "models": []}

    async def run() -> None:
        catalog._models = []  # noqa: SLF001 - deterministic forced miss
        catalog._loaded_at = 0  # noqa: SLF001
        catalog._disk_checked = True  # noqa: SLF001 - no disk cache in this test
        async def fetch() -> list[Any]:
            return []
        catalog._fetch = fetch  # type: ignore[method-assign]
        await catalog.list_models()
        catalog._loaded_at = __import__("time").time() + 1_000  # noqa: SLF001 - future timestamp = fresh
        catalog._models = [object()]  # noqa: SLF001
        await catalog.list_models()

    asyncio.run(run())
    text = registry.render()
    assert 'adr_cache_events_total{outcome="miss"} 1' in text
    assert 'adr_cache_events_total{outcome="hit"} 1' in text


def test_counter_is_monotonic_and_rejects_negative_delta() -> None:
    registry = MetricsRegistry(enabled=True)
    registry.increment("adr_model_calls_total", value=5)
    registry.increment("adr_model_calls_total", value=-3)
    registry.increment("adr_model_calls_total", value=float("nan"))
    assert "adr_model_calls_total 5" in registry.render()


def test_histogram_buckets_monotonic_and_match_count() -> None:
    registry = MetricsRegistry(enabled=True)
    for value in (0.05, 0.2, 2.0):
        registry.observe("adr_operation_duration_seconds", value, kind="model")
    text = registry.render()
    finite = [
        int(line.rsplit(" ", 1)[1])
        for line in text.splitlines()
        if "_bucket{" in line and 'le="+Inf"' not in line
    ]
    assert finite == sorted(finite)
    assert finite[-1] == 3  # largest observed value (2.0) is inside the final finite bucket
    assert 'adr_operation_duration_seconds_bucket{kind="model",le="+Inf"} 3' in text
    assert 'adr_operation_duration_seconds_count{kind="model"} 3' in text
    assert "adr_operation_duration_seconds_sum{kind=\"model\"} 2.25" in text


def test_concurrent_increment_observe_and_snapshot_safe() -> None:
    import threading

    registry = MetricsRegistry(enabled=True)

    def worker() -> None:
        for _ in range(200):
            registry.increment("adr_operations_total", kind="model")
            registry.observe("adr_operation_duration_seconds", 0.01, kind="model")
            registry.snapshot()
            registry.render()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    text = registry.render()
    assert 'adr_operations_total{kind="model"} 800' in text
    assert 'adr_operation_duration_seconds_count{kind="model"} 800' in text


def test_disabled_registry_ignores_unknown_names() -> None:
    registry = MetricsRegistry(enabled=False)
    registry.increment("not_a_metric")
    registry.observe("not_a_metric", 1.0)
    assert registry.render() == ""


def test_sensitive_content_never_appears_in_exposition() -> None:
    registry = MetricsRegistry(enabled=True)
    secret = "synthetic_sensitive_marker_for_test_only"
    registry.increment("adr_operations_total", kind=secret, outcome=secret, failure_kind=secret, user=secret)
    registry.observe("adr_operation_duration_seconds", 0.1, kind=secret)
    text = registry.render()
    assert secret not in text
    assert 'kind="unknown"' in text


def test_conflicting_metric_type_rejected() -> None:
    registry = MetricsRegistry(enabled=True)
    registry.increment("adr_operations_total")
    with pytest.raises(ValueError):
        registry.observe("adr_operations_total", 0.1)
    with pytest.raises(ValueError):
        registry.increment("adr_operation_duration_seconds")


def test_model_calls_counter_counts_provider_attempts_only() -> None:
    from deep_research.core.free_model_guard import ModelCapability
    from deep_research.models.guarded_gateway import GuardedModelGateway
    from deep_research.models.model_gateway import ModelGateway, ModelRequest, ModelResponse

    class _Gateway(ModelGateway):
        def __init__(self) -> None:
            self.calls = 0

        async def generate(self, request: ModelRequest) -> ModelResponse:
            self.calls += 1
            return ModelResponse(text="ok", model_id="fake")

        async def transcribe(self, request: ModelRequest) -> ModelResponse:
            self.calls += 1
            return ModelResponse(text="ok", model_id="fake")

        async def health_check(self) -> bool:
            return True

    class _Guard:
        def check(self, **kwargs: Any) -> None:
            return None

    registry = MetricsRegistry(enabled=True)
    inner = _Gateway()
    kwargs = {"model_id": "fake/free", "provider": "fake", "guard": _Guard(), "metrics": registry}
    guarded_text = GuardedModelGateway(inner, capability=ModelCapability.TEXT_GENERATION, **kwargs)
    guarded_audio = GuardedModelGateway(inner, capability=ModelCapability.AUDIO_TRANSCRIPTION, **kwargs)
    asyncio.run(guarded_text.generate(ModelRequest(prompt="x")))
    asyncio.run(guarded_audio.transcribe(ModelRequest(prompt="x")))
    asyncio.run(guarded_text.health_check())  # health checks are not model calls

    # A capability-mismatched call is rejected before any provider work: not counted.
    with pytest.raises(Exception):
        asyncio.run(guarded_audio.generate(ModelRequest(prompt="x")))

    assert inner.calls == 2
    text = registry.render()
    assert 'adr_model_calls_total{kind="model"} 2' in text


def test_metrics_failure_does_not_break_harness() -> None:
    class _BrokenMetrics:
        def increment(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("metrics unavailable")

        def observe(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("metrics unavailable")

    harness = ExecutionHarness(RuntimeLimits(), metrics=_BrokenMetrics())

    async def ok() -> str:
        return "ok"

    async def bad() -> None:
        raise PermanentExecutionError("bad", failure_kind="permanent")

    assert asyncio.run(harness.execute_model("m", ok)) == "ok"
    with pytest.raises(Exception):
        asyncio.run(harness.execute_tool("t", bad))
