from __future__ import annotations

from typing import Dict

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest


class PrometheusExporter:
    def __init__(self) -> None:
        self._registry = CollectorRegistry(auto_describe=True)
        self._gauges: Dict[str, Gauge] = {}

    @property
    def content_type(self) -> str:
        return CONTENT_TYPE_LATEST

    def set_values(self, values: Dict[str, float]) -> None:
        for name, value in values.items():
            g = self._gauges.get(name)
            if g is None:
                g = Gauge(
                    name,
                    "monitor reading",
                    registry=self._registry,
                )
                self._gauges[name] = g
            g.set(value)

    def render(self) -> bytes:
        return generate_latest(self._registry)
