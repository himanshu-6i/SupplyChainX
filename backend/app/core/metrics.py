"""Lightweight, thread-safe Prometheus-format metrics registry.

Avoids binary dependency issues while emitting standard Prometheus text
exposition format (v0.0.4) scrapeable directly by Prometheus & Grafana.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Iterable

LabelKey = tuple[tuple[str, str], ...]


def _normalize_labels(labels: dict[str, str] | None) -> LabelKey:
    if not labels:
        return ()
    return tuple(sorted((k, str(v)) for k, v in labels.items()))


def _format_labels(key: LabelKey) -> str:
    if not key:
        return ""
    inner = ",".join(
        f'{k}="{v.replace(chr(92), chr(92)*2).replace(chr(34), chr(92)+chr(34))}"'
        for k, v in key
    )
    return "{" + inner + "}"


class MetricsRegistry:
    """Thread-safe counters, gauges, and histograms."""

    DEFAULT_BUCKETS: tuple[float, ...] = (
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.5,
        1.0,
        2.5,
        5.0,
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[LabelKey, float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._gauges: dict[str, dict[LabelKey, float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._histograms: dict[str, dict[LabelKey, dict[str, float]]] = defaultdict(dict)
        self._help: dict[str, tuple[str, str]] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register("http_requests_total", "counter", "Total HTTP requests processed.")
        self.register(
            "http_request_duration_seconds",
            "histogram",
            "HTTP request latency in seconds.",
        )
        self.register("orders_created_total", "counter", "Total orders created.")
        self.register(
            "orders_status_transitions_total",
            "counter",
            "Total order state machine transitions.",
        )
        self.register(
            "inventory_reservation_conflicts_total",
            "counter",
            "Optimistic locking conflicts during inventory reservation.",
        )
        self.register(
            "events_published_total",
            "counter",
            "Total domain events published via outbox relay.",
        )
        self.register(
            "events_consumed_total",
            "counter",
            "Total domain events processed by consumers.",
        )
        self.register(
            "event_retries_total",
            "counter",
            "Total retry attempts executed for failed events or operations.",
        )
        self.register(
            "dlq_messages_total",
            "counter",
            "Total messages routed to the Dead Letter Queue.",
        )
        self.register("dlq_depth", "gauge", "Current unresolved Dead Letter Queue depth.")
        self.register(
            "outbox_pending_count",
            "gauge",
            "Current pending events waiting in transactional outbox.",
        )
        self.register(
            "circuit_breaker_state",
            "gauge",
            "Circuit breaker state (0=CLOSED, 1=HALF_OPEN, 2=OPEN).",
        )
        self.register(
            "active_shipments_gauge",
            "gauge",
            "Current number of active shipments in transit or dispatched.",
        )
        self.register(
            "cache_operations_total",
            "counter",
            "Cache hits and misses by namespace.",
        )
        self.register(
            "rate_limited_requests_total",
            "counter",
            "Requests rejected by sliding-window rate limiter.",
        )

    def register(self, name: str, metric_type: str, help_text: str) -> None:
        with self._lock:
            self._help[name] = (metric_type, help_text)

    def inc_counter(
        self, name: str, amount: float = 1.0, labels: dict[str, str] | None = None
    ) -> None:
        key = _normalize_labels(labels)
        with self._lock:
            self._counters[name][key] += amount

    def set_gauge(
        self, name: str, value: float, labels: dict[str, str] | None = None
    ) -> None:
        key = _normalize_labels(labels)
        with self._lock:
            self._gauges[name][key] = float(value)

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
        buckets: Iterable[float] | None = None,
    ) -> None:
        key = _normalize_labels(labels)
        bucket_tuple = tuple(buckets) if buckets is not None else self.DEFAULT_BUCKETS
        with self._lock:
            state = self._histograms[name].get(key)
            if state is None:
                state = {"_sum": 0.0, "_count": 0.0}
                for b in bucket_tuple:
                    state[str(b)] = 0.0
                self._histograms[name][key] = state
            state["_sum"] += value
            state["_count"] += 1.0
            for b in bucket_tuple:
                if value <= b:
                    state[str(b)] += 1.0

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            counters = {
                name: {dict(k).__repr__(): v for k, v in series.items()}
                for name, series in self._counters.items()
            }
            totals = {
                name: sum(series.values()) for name, series in self._counters.items()
            }
            gauges = {
                name: [
                    {"labels": dict(k), "value": v} for k, v in series.items()
                ]
                for name, series in self._gauges.items()
            }
            req_hist = self._histograms.get("http_request_duration_seconds", {})
            total_count = sum(s["_count"] for s in req_hist.values())
            total_sum = sum(s["_sum"] for s in req_hist.values())
            avg_latency_ms = (total_sum / total_count * 1000.0) if total_count else 0.0
            p95_ms = self._estimate_quantile_ms(req_hist, 0.95)
            return {
                "counter_totals": totals,
                "counters": counters,
                "gauges": gauges,
                "http_avg_latency_ms": round(avg_latency_ms, 2),
                "http_p95_latency_ms": round(p95_ms, 2),
                "http_total_observations": int(total_count),
            }

    def _estimate_quantile_ms(
        self, series_map: dict[LabelKey, dict[str, float]], quantile: float
    ) -> float:
        if not series_map:
            return 0.0
        bucket_totals: dict[float, float] = {b: 0.0 for b in self.DEFAULT_BUCKETS}
        total = 0.0
        for state in series_map.values():
            total += state["_count"]
            for b in self.DEFAULT_BUCKETS:
                bucket_totals[b] += state.get(str(b), 0.0)
        if total == 0:
            return 0.0
        threshold = total * quantile
        prev_b = 0.0
        prev_c = 0.0
        for b in self.DEFAULT_BUCKETS:
            c = bucket_totals[b]
            if c >= threshold:
                span = max(c - prev_c, 1e-9)
                frac = (threshold - prev_c) / span
                return (prev_b + frac * (b - prev_b)) * 1000.0
            prev_b = b
            prev_c = c
        return self.DEFAULT_BUCKETS[-1] * 1000.0

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            all_names = sorted(
                set(self._help.keys())
                | set(self._counters.keys())
                | set(self._gauges.keys())
                | set(self._histograms.keys())
            )
            for name in all_names:
                mtype, help_text = self._help.get(name, ("gauge", ""))
                if help_text:
                    lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {mtype}")

                if name in self._counters:
                    for key, val in sorted(self._counters[name].items()):
                        lines.append(f"{name}{_format_labels(key)} {val}")
                if name in self._gauges:
                    for key, val in sorted(self._gauges[name].items()):
                        lines.append(f"{name}{_format_labels(key)} {val}")
                if name in self._histograms:
                    for key, state in sorted(self._histograms[name].items()):
                        base_labels = dict(key)
                        for b in self.DEFAULT_BUCKETS:
                            lbl = _normalize_labels({**base_labels, "le": str(b)})
                            lines.append(
                                f"{name}_bucket{_format_labels(lbl)} {state.get(str(b), 0.0)}"
                            )
                        inf_lbl = _normalize_labels({**base_labels, "le": "+Inf"})
                        lines.append(
                            f"{name}_bucket{_format_labels(inf_lbl)} {state['_count']}"
                        )
                        lines.append(
                            f"{name}_sum{_format_labels(key)} {state['_sum']}"
                        )
                        lines.append(
                            f"{name}_count{_format_labels(key)} {state['_count']}"
                        )
        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()
