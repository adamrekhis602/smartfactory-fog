"""Station-level controller used by a node for all stations.

The controller records machine state and keeps a warm warning window so a newly
adopted station does not flap between states immediately after ownership changes.
"""

from __future__ import annotations

from collections import deque

from predictor import time_to_threshold
from rules import next_state, update_warning


class StationController:
    """Passive controller for one station.

    A node keeps one controller per station, even for stations it does not own.
    Only the current owner republishes its station state, but the passive state is
    kept warm to avoid flapping during adoption.
    """

    def __init__(self, station: str, clock, node_id: str, warm_window: float = 5.0):
        self.station = station
        self.clock = clock
        self.node_id = node_id
        self.owner = node_id
        self.human_present = False
        self.warning_active = False
        self.vibration_window = deque(maxlen=30)
        self.state = "NORMAL"
        self.last_sensor_value = 0.0
        self.last_state_ts = clock.now
        self._owner_change_ts = clock.now
        self._warm_window = warm_window

    def on_owner_change(self, owner: str | None) -> None:
        if self.owner == owner:
            return
        self.owner = owner
        self._owner_change_ts = self.clock.now

    def apply_sensor(self, metric: str, value: float, *, ts: float | None = None) -> None:
        current_ts = self.clock.now if ts is None else ts
        if metric == "vibration":
            if self.state == "PANNE" and value < 7.0:
                self.clear_failure_history()
            self.last_sensor_value = value
            self.vibration_window.append((current_ts, value))
        self._refresh_state()

    def apply_presence(self, present: bool, *, ts: float | None = None) -> None:
        self.human_present = bool(present)
        self._refresh_state()

    def _refresh_state(self) -> None:
        ttc = time_to_threshold(list(self.vibration_window), 7.0) if self.vibration_window else None
        self.warning_active = update_warning(ttc, self.warning_active)
        self.state = next_state(self.last_sensor_value, self.human_present, self.warning_active)
        self.last_state_ts = self.clock.now

    def tick(self) -> None:
        if not self.owner and self.clock.now - self._owner_change_ts < self._warm_window:
            return
        ttc = time_to_threshold(list(self.vibration_window), 7.0) if self.vibration_window else None
        self.warning_active = update_warning(ttc, self.warning_active)
        self.state = next_state(self.last_sensor_value, self.human_present, self.warning_active)
        self.last_state_ts = self.clock.now

    def clear_failure_history(self) -> None:
        self.vibration_window.clear()
        self.warning_active = False
        self.last_sensor_value = 2.0
        self.state = next_state(self.last_sensor_value, self.human_present, False)
        self.last_state_ts = self.clock.now
