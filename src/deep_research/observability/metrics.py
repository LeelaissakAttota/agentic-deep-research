"""Opt-in Prometheus-compatible metrics with no mandatory dependency (P2-06).

Metric names and label keys/values are fixed allowlists. No prompt, document, URL, exception
message, user input or credential can enter a metric or a label, so the exposition is safe to
scrape. The registry produces Prometheus text format directly; ``prometheus-client`` is not
required.
"""

from __future__ import annotations

import math
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Final

COUNTER_NAMES: Final = frozenset(
    {
        "adr_operations_total",
        "adr_operation_failures_total",
        "adr_model_calls_total",
        "adr_cache_events_total",
    }
)
HISTOGRAM_NAMES: Final = frozenset({"adr_operation_duration_seconds"})
METRIC_NAMES: Final = COUNTER_NAMES | HISTOGRAM_NAMES
LABEL_KEYS: Final = frozenset({"kind", "outcome", "failure_kind"})
LABEL_VALUES: Final = frozenset(
    {
        "model",
        "tool",
        "success",
        "error",
        "hit",
        "miss",
        "transient",
        "permanent",
        "timeout",
        "budget",
        "configuration",
        "emergency_stop",
        "unknown",
    }
)
SAFE_VALUE: Final = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
BUCKETS: Final = (0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 30.0)


def safe_label(key: str, value: Any) -> str:
    """Return an allowlisted, non-sensitive label value or ``unknown``."""
    if key not in LABEL_KEYS:
        return "unknown"
    try:
        text = str(value).strip().lower().replace("-", "_").replace(".", "_")
    except Exception:  # a hostile __str__ must never break instrumentation
        return "unknown"
    return text if text in LABEL_VALUES and SAFE_VALUE.fullmatch(text) else "unknown"


def _labels(labels: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((key, safe_label(key, value)) for key, value in labels.items() if key in LABEL_KEYS))


@dataclass
class _Histogram:
    buckets: list[int] = field(default_factory=lambda: [0] * len(BUCKETS))
    total: float = 0.0
    count: int = 0

    def observe(self, value: float) -> None:
        if not math.isfinite(value) or value < 0:
            return
        for index, upper in enumerate(BUCKETS):
            if value <= upper:
                self.buckets[index] += 1
        self.total += value
        self.count += 1


class MetricsRegistry:
    """In-memory, thread-safe counters and histograms for operational metrics only."""

    def __init__(self, *, enabled: bool, namespace: str = "adr") -> None:
        if not SAFE_VALUE.fullmatch(namespace):
            raise ValueError("invalid metrics namespace")
        self.enabled = enabled
        self.namespace = namespace
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._histograms: dict[tuple[str, tuple[tuple[str, str], ...]], _Histogram] = {}

    def _name(self, name: str) -> str:
        if name not in METRIC_NAMES:
            raise ValueError(f"unsupported metric: {name}")
        return f"{self.namespace}_{name[len('adr_') :]}" if self.namespace != "adr" else name

    def increment(self, name: str, value: float = 1.0, **labels: Any) -> None:
        # A disabled registry is a true no-op, including for unknown names.
        if not self.enabled:
            return
        if name not in COUNTER_NAMES:
            raise ValueError(f"unsupported counter: {name}")
        # Counters must be monotonic: reject negative and non-finite deltas.
        if not math.isfinite(value) or value < 0:
            return
        try:
            key = (name, _labels(labels))
            with self._lock:
                self._counters[key] = self._counters.get(key, 0.0) + value
        except Exception:  # instrumentation must never break the instrumented operation
            return

    def observe(self, name: str, value: float, **labels: Any) -> None:
        if not self.enabled:
            return
        if name not in HISTOGRAM_NAMES:
            raise ValueError(f"unsupported histogram: {name}")
        try:
            key = (name, _labels(labels))
            with self._lock:
                self._histograms.setdefault(key, _Histogram()).observe(value)
        except Exception:  # instrumentation must never break the instrumented operation
            return

    def render(self) -> str:
        if not self.enabled:
            return ""
        lines: list[str] = []
        with self._lock:
            counters: dict[str, list[tuple[tuple[tuple[str, str], ...], float]]] = {}
            for (name, labels), value in self._counters.items():
                counters.setdefault(name, []).append((labels, value))
            for name, counter_entries in sorted(counters.items()):
                metric = self._name(name)
                lines.extend([f"# HELP {metric} Operational counter (allowlisted labels only).", f"# TYPE {metric} counter"])
                for labels, value in sorted(counter_entries):
                    lines.append(f"{metric}{_format_labels(labels)} {value:g}")
            histograms: dict[str, list[tuple[tuple[tuple[str, str], ...], _Histogram]]] = {}
            for (name, labels), hist in self._histograms.items():
                histograms.setdefault(name, []).append((labels, hist))
            for name, histogram_entries in sorted(histograms.items()):
                metric = self._name(name)
                lines.extend([f"# HELP {metric} Operational duration histogram (seconds).", f"# TYPE {metric} histogram"])
                for labels, hist in sorted(histogram_entries):
                    suffix = _format_labels(labels)
                    # _Histogram.observe already stores cumulative per-boundary counts;
                    # summing them again here would overcount every bucket.
                    for upper, count in zip(BUCKETS, hist.buckets):
                        label_text = _format_labels((*labels, ("le", f"{upper:g}")))
                        lines.append(f"{metric}_bucket{label_text} {count}")
                    lines.append(f"{metric}_bucket{_format_labels((*labels, ('le', '+Inf')))} {hist.count}")
                    lines.append(f"{metric}_sum{suffix} {hist.total:g}")
                    lines.append(f"{metric}_count{suffix} {hist.count}")
        return "\n".join(lines) + ("\n" if lines else "")

    def snapshot(self) -> dict[str, Any]:
        """Safe structured view for tests/status (never includes user content)."""
        with self._lock:
            return {
                "enabled": self.enabled,
                "namespace": self.namespace,
                "metrics": sorted(self._counters),
                "histograms": sorted(self._histograms),
            }


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    return "{" + ",".join(f'{key}="{value}"' for key, value in sorted(labels)) + "}"


def build_metrics(settings: Any) -> MetricsRegistry:
    """Build a registry from ``ScaleSettings``; disabled by default."""
    return MetricsRegistry(
        enabled=bool(getattr(settings, "metrics_enabled", False)), namespace=str(getattr(settings, "metrics_namespace", "adr"))
    )
