"""In-memory integration harness joining Fog nodes and machine models."""

from __future__ import annotations

from typing import Any

from bus import InMemoryBus
from codec import Codec
from node import FakeClock, NodeCore, PeerHeartbeat

from model import MachineModel


class InMemoryLine:
    def __init__(self, *, collaboration: bool = True, seed: int = 0) -> None:
        self.clock = FakeClock()
        self.bus = InMemoryBus()
        self.codecs = {node_id: Codec() for node_id in "ABC"}
        self.active_nodes = set("ABC")
        self.machines = {
            node_id: MachineModel(node_id, self.clock, seed=seed + ord(node_id))
            for node_id in "ABC"
        }
        self.nodes = {
            node_id: NodeCore(
                node_id,
                self.bus,
                self.clock,
                collaboration=collaboration,
            )
            for node_id in "ABC"
        }
        self._connect_machines()
        self._connect_sensors()
        for node_id, node in self.nodes.items():
            node.last_seen = {
                peer_id: self.clock.now
                for peer_id in "ABC"
                if peer_id != node_id
            }
            node._refresh_view()
        self._tick_nodes()
        self._next_sensor_ts = self.clock.now + 1.0

    def _connect_machines(self) -> None:
        for machine_id, machine in self.machines.items():
            self.bus.subscribe(
                f"fog/{machine_id}/actuators",
                lambda _topic, payload, target=machine: target.on_actuator(payload),
            )
            self.bus.subscribe(
                f"usine/{machine_id}/cmd",
                lambda _topic, payload, target=machine: target.on_cmd(payload),
            )

    def _connect_sensors(self) -> None:
        for machine_id in "ABC":
            for metric in ("vibration", "temperature", "energy", "presence"):
                topic = f"usine/{machine_id}/{metric}"
                self.bus.subscribe(topic, self._dispatch_sensor)

    def _dispatch_sensor(self, topic: str, payload: Any) -> None:
        for node_id in tuple(self.active_nodes):
            event = self.codecs[node_id].decode(topic, payload)
            if event is not None:
                self.nodes[node_id].handle_event(event)

    def _tick_nodes(self) -> None:
        for node_id in tuple(self.active_nodes):
            node = self.nodes[node_id]
            for peer_id in self.active_nodes:
                if peer_id != node_id:
                    node.handle_event(PeerHeartbeat(peer_id, self.clock.now))
            node.tick()

    def step(self, seconds: int = 1) -> None:
        end_time = self.clock.now + float(seconds)
        while self.clock.now < end_time:
            deadlines = [end_time, self._next_sensor_ts]
            deadlines.extend(
                deadline
                for node_id in self.active_nodes
                if (deadline := self.nodes[node_id].next_deadline) is not None
                and deadline > self.clock.now
            )
            self.clock.advance(min(deadlines) - self.clock.now)

            for node_id in tuple(self.active_nodes):
                node = self.nodes[node_id]
                if node.next_deadline is not None and node.next_deadline <= self.clock.now:
                    node.process_timers()

            if self.clock.now >= self._next_sensor_ts:
                self._publish_machine_readings()
                self._tick_nodes()
                self._next_sensor_ts += 1.0

    def _publish_machine_readings(self) -> None:
        for machine_id, machine in self.machines.items():
            readings = machine.step()
            for metric in ("vibration", "temperature", "energy"):
                self.bus.publish(
                    f"usine/{machine_id}/{metric}",
                    {"value": getattr(readings, metric), "ts": self.clock.now},
                    source=f"machine-{machine_id}",
                )

    def command(self, machine_id: str, action: str) -> None:
        self.bus.publish(
            f"usine/{machine_id}/cmd",
            {"action": action, "ts": self.clock.now},
            source="test-harness",
        )

    def presence(self, machine_id: str, present: bool) -> None:
        self.bus.publish(
            f"usine/{machine_id}/presence",
            {"present": present, "ts": self.clock.now},
            source="test-harness",
        )

    def kill_node(self, node_id: str) -> None:
        self.active_nodes.discard(node_id)
        self.bus.isolate_node(node_id)
        self.nodes[node_id]._offline = True

    @property
    def work_rates(self) -> dict[str, float]:
        return {machine_id: machine.work_rate for machine_id, machine in self.machines.items()}

    @property
    def line_rate(self) -> float:
        return round(sum(self.work_rates.values()), 1)

    def leader(self) -> str | None:
        alive = [self.nodes[node_id].leader for node_id in self.active_nodes]
        return min((leader for leader in alive if leader is not None), default=None)
