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
    produced: int = 0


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
        # Ordre de fabrication : compteur de pièces de la commande en cours.
        self.order_id: str | None = None
        self.produced = 0
        self.limit: int | None = None  # quota envoyé par le noeud Fog (None = pas de limite)
        self._piece_progress = 0.0
        self._pending_restore: tuple[str, int] | None = None

    @property
    def finished(self) -> bool:
        """Vrai quand la machine a atteint son quota pour la commande en cours."""
        return self.limit is not None and self.produced >= self.limit

    @property
    def work_rate(self) -> float:
        if self.failed or self.finished:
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

    def on_order(self, order_id: str) -> None:
        """Nouvelle commande : le compteur repart de zéro (ou reprend s'il était sauvegardé)."""
        order_id = str(order_id)
        if order_id == self.order_id:
            return
        self.order_id = order_id
        self.limit = None
        self._piece_progress = 0.0
        pending = self._pending_restore
        self.produced = pending[1] if pending is not None and pending[0] == order_id else 0
        self._pending_restore = None

    def restore_counter(self, order_id: str, produced: int) -> None:
        """Reprend le dernier compteur publié (ex. machine relancée en pleine commande)."""
        order_id, produced = str(order_id), max(int(produced), 0)
        if order_id == self.order_id:
            self.produced = max(self.produced, produced)
        else:
            self._pending_restore = (order_id, produced)

    def on_actuator(self, rate: float | dict[str, Any]) -> None:
        if isinstance(rate, dict):
            order = rate.get("order")
            limit = rate.get("limit")
            if order is not None and str(order) == self.order_id:
                self.limit = None if limit is None else max(int(limit), 0)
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
        self._produce(work, elapsed)
        self._last_step_ts = now
        return MachineReadings(
            vibration=round(self.vibration, 4),
            temperature=round(self.temperature, 3),
            energy=round(max(energy, 0.0), 4),
            produced=self.produced,
        )

    def _produce(self, work: float, elapsed: float) -> None:
        """Compte les pièces finies : à 40 pièces/min, une pièce toutes les 1,5 s."""
        self._piece_progress += max(work, 0.0) / 60.0 * elapsed
        while self._piece_progress >= 1.0 - 1e-9:  # tolérance d'arrondi
            if self.finished:
                self._piece_progress = 0.0
                break
            self.produced += 1
            self._piece_progress = max(self._piece_progress - 1.0, 0.0)
