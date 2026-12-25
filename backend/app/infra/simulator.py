"""Shared runtime controller for the live telemetry simulator."""

from __future__ import annotations

import threading


class TelemetrySimulatorController:
    def __init__(self, enabled: bool = True, interval_seconds: float = 6.0, step_pct: float = 1.5) -> None:
        self._lock = threading.Lock()
        self.enabled = enabled
        self.interval_seconds = interval_seconds
        self.step_pct = step_pct
        self.total_ticks = 0

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "interval_seconds": self.interval_seconds,
                "step_pct": self.step_pct,
                "total_ticks": self.total_ticks,
            }

    def update(
        self,
        enabled: bool | None = None,
        interval_seconds: float | None = None,
        step_pct: float | None = None,
    ) -> dict[str, object]:
        with self._lock:
            if enabled is not None:
                self.enabled = bool(enabled)
            if interval_seconds is not None:
                self.interval_seconds = max(1.0, min(60.0, float(interval_seconds)))
            if step_pct is not None:
                self.step_pct = max(0.5, min(25.0, float(step_pct)))
            return {
                "enabled": self.enabled,
                "interval_seconds": self.interval_seconds,
                "step_pct": self.step_pct,
                "total_ticks": self.total_ticks,
            }

    def record_tick(self) -> None:
        with self._lock:
            self.total_ticks += 1


simulator_ctrl = TelemetrySimulatorController()
