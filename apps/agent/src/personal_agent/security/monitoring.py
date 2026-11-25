"""User-controlled monitoring toggles.

Settings live in process memory for the runtime session. They are never read
in the background: only an explicit tool call or UI request collects metrics.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass

METRICS = ("cpu", "memory", "disk", "battery", "network")


@dataclass
class MonitoringSettings:
    cpu: bool = True
    memory: bool = True
    disk: bool = True
    battery: bool = False
    network: bool = False

    def enabled(self, metric: str) -> bool:
        return bool(asdict(self).get(metric, False))

    def disable(self, metric: str) -> None:
        if metric in METRICS:
            setattr(self, metric, False)

    def enable(self, metric: str) -> None:
        if metric in METRICS:
            setattr(self, metric, True)


def from_environment() -> MonitoringSettings:
    settings = MonitoringSettings()
    for metric in METRICS:
        raw = os.environ.get(f"AGENT_MONITOR_{metric.upper()}")
        if raw is not None:
            setattr(settings, metric, raw.strip().lower() in {"1", "true", "yes", "on"})
    return settings
