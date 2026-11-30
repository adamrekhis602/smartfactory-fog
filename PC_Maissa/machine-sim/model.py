"""Pure deterministic model for one simulated production machine."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MachineReadings:
    vibration: float
    temperature: float
    energy: float


class MachineModel:
    """One machine driven only by an injected clock and explicit calls."""

    SAFE_WORK_RATE = 15.0
    MAX_WORK_RATE = 54.0
    WATCHDOG_TIMEOUT = 5.0
    TEMPERATURE_RELAXATION = 0.1

    def __init__(self, machine_id: str, clock: Any, seed: int = 0) -> None:
        self.machine_id = machine_id
        self.clock = clock
        self._random = random.Random(seed)
        self.vibration = 2.0
        self.temperature = 38.0
        self.defect_active = False
        self.failed = False
        self._commanded_rate = self.SAFE_WORK_RATE
        self._last_actuator_ts: float | None = None
        self._last_step_ts = float(clock.now)

    @property
    def work_rate(self) -> float:
        if self.failed:
            return 0.0
        if self._last_actuator_ts is None:
            return self.SAFE_WORK_RATE
        if float(self.clock.now) - self._last_actuator_ts >= self.WATCHDOG_TIMEOUT:
            return self.SAFE_WORK_RATE
        return self._commanded_rate

    def on_cmd(self, action: str | dict[str, Any]) -> None:
        if isinstance(action, dict):
            action = str(action.get("action", action.get("command", "")))
        if action == "defaut":
            self.defect_active = True
        elif action == "panne":
            self.failed = True
            self.vibration = max(self.vibration, 8.0)
        elif action == "reparer":
            self.failed = False
            self.defect_active = False
            self.vibration = 2.0
        else:
            raise ValueError(f"unknown machine action: {action}")

    def on_actuator(self, rate: float | dict[str, Any]) -> None:
        if isinstance(rate, dict):
            rate = rate.get("rate", rate.get("target", 0.0))
        self._commanded_rate = min(max(float(rate), 0.0), self.MAX_WORK_RATE)
        self._last_actuator_ts = float(self.clock.now)

    def step(self) -> MachineReadings:
        now = float(self.clock.now)
        elapsed = max(now - self._last_step_ts, 0.0)
        work = self.work_rate

        if self.failed:
            work = 0.0
        elif self.defect_active:
            self.vibration += 0.05 * work / 40.0 * elapsed

        temperature_target = (
            38.0 + 0.2 * work + 2.0 * max(self.vibration - 2.0, 0.0)
        )
        self.temperature += (
            temperature_target - self.temperature
        ) * self.TEMPERATURE_RELAXATION * elapsed
        energy = 1.2 + 0.035 * work + self._random.uniform(-0.02, 0.02)
        self._last_step_ts = now
        return MachineReadings(
            vibration=round(self.vibration, 4),
            temperature=round(self.temperature, 3),
            energy=round(max(energy, 0.0), 4),
        )
