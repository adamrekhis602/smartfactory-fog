"""Deterministic node runtime core.

This module deliberately has no threads, no sleep, and no real clock. All time is
provided by the injected clock. The real MQTT loop and queue runner live later in
main.py, outside NodeCore.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List

from bus import Bus
from election import elect_leader, my_stations, station_owner
from offload import allocate_offers, node_margin
from plan import CAPACITY, baseline_rate, effective_states, line_plan
from station import StationController


class DuplicateNodeIdError(RuntimeError):
    """Raised when another running process uses this node's configured ID."""


class FakeClock:
    """Simple fake clock used by tests; time advances explicitly."""

    def __init__(self, now: float = 0.0):
        self.now = float(now)

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


@dataclass
class SensorReading:
    """A sensor event from one station, produced by the local machine simulator."""

    station: str
    node: str
    metric: str
    value: float
    ts: float


@dataclass
class Presence:
    """Presence lease for a station. A fresh message refreshes the lease."""

    station: str
    node: str
    present: bool
    ts: float


@dataclass
class PeerHeartbeat:
    """A heartbeat published by a peer node."""

    node: str
    ts: float
    instance_id: str | None = None


@dataclass
class PeerState:
    """A peer state publication, including the timestamp used for staleness checks."""

    node: str
    station: str
    status: str
    ts: float


@dataclass
class PeerLeft:
    """A node is known to be gone, either from LWT or a shutdown message."""

    node: str
    ts: float


@dataclass
class Plan:
    """A plan message for the line, or a local fallback plan snapshot."""

    leader: str
    assignments: Dict[str, float]
    ts: float
    reason: str = "published"


class NodeCore:
    """Deterministic, synchronous node core.

    Public API:
    - handle_event(event)
    - tick()

    Time is driven only by the injected clock. There are no background threads
    and no sleeping inside the core.
    """

    NODES = ["A", "B", "C"]
    STATE_TTL = 6.0
    PRESENCE_LEASE = 5.0
    PLAN_TTL = 10.0
    PLAN_INTERVAL = 5.0
    ACTUATOR_REFRESH = 1.0
    LINE_TARGET = 120.0

    def __init__(
        self,
        node_id: str,
        bus: Bus,
        clock: FakeClock,
        nodes: Iterable[str] | None = None,
        *,
        collaboration: bool | str = True,
        temperature: float = 20.0,
        tool_wear: float = 0.0,
        line_target: float = 120.0,
        instance_id: str | None = None,
        grace_period: float = 0.0,
    ):
        self.node_id = node_id
        self.instance_id = instance_id or uuid.uuid4().hex
        self.bus = bus
        self.clock = clock
        self.grace_period = max(float(grace_period), 0.0)
        self._grace_until = clock.now + self.grace_period
        self.nodes = list(nodes) if nodes is not None else list(self.NODES)
        if isinstance(collaboration, str):
            mode = collaboration.strip().lower()
            if mode not in {"on", "off"}:
                raise ValueError("collaboration must be true, false, 'on', or 'off'")
            self.collaboration = mode == "on"
        else:
            self.collaboration = bool(collaboration)
        self.temperature = float(temperature)
        self.tool_wear = float(tool_wear)
        self.line_target = float(line_target)
        self.share = self.line_target / len(self.NODES)
        self.controllers = {
            station: StationController(station, clock, node_id) for station in self.nodes
        }
        self.last_seen: Dict[str, float] = {}
        self.peer_states: Dict[str, Dict[str, Any]] = {}
        self._station_input_ts: Dict[str, float] = {}
        self._leader = None
        self._owners: Dict[str, str | None] = {}
        self._offline = False
        self._presence_leases: Dict[str, float] = {}
        self._last_state_pub_ts: Dict[str, float] = {}
        self._state_publish_interval = 10.0
        self._received_plan: Plan | None = None
        self._last_plan_received_ts = clock.now
        self._last_plan_publish_ts: float | None = None
        self._last_plan_states: tuple[tuple[str, str], ...] | None = None
        self._last_plan_leader: str | None = None
        self._last_plan_assignments: tuple[tuple[str, float], ...] | None = None
        self._fallback_active = False
        self.messages_by_type: Dict[str, int] = {}
        self.negotiations_total = 0
        self.negotiation_duration = 0.0
        self.offload_pieces_total = 0.0
        self.negotiation_fallback_total = 0
        self._request_sequence = 0
        self._last_shortfall = 0.0
        self._active_request_id: str | None = None
        self._requests_seen: Dict[str, Dict[str, Any]] = {}
        self._latest_request_by_node: Dict[str, str] = {}
        self._pending_requests: Dict[str, Dict[str, Any]] = {}
        self._offers_by_request: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._awards_by_request: Dict[str, Dict[str, float]] = {}
        self._fallback_request_ids: set[str] = set()
        self._negotiation_deadline: float | None = None
        self._negotiation_started: Dict[str, float] = {}
        self.applied_assignments: Dict[str, float] = {
            station: self.share for station in self.nodes
        }
        self._last_actuator_commands: Dict[str, tuple[float, str, str | None]] = {}
        self._last_actuator_publish_ts: Dict[str, float] = {}
        self._last_state_status: Dict[str, str] = {}
        self._message_arrived_at: float | None = None
        self.bus.subscribe("fog/line/plan", self._on_plan_message)
        for station in self.nodes:
            self.bus.subscribe(f"fog/{station}/state", self._on_station_state_message)
            self.bus.subscribe(f"usine/{station}/cmd", self._on_machine_command)
        self.bus.subscribe("fog/offload/request", self._on_offload_request)
        self.bus.subscribe("fog/offload/offer", self._on_offload_offer)
        self.bus.subscribe("fog/offload/award", self._on_offload_award)

    @property
    def leader(self):
        self._refresh_view()
        return self._leader

    @property
    def grace_active(self) -> bool:
        return self.clock.now < self._grace_until

    def begin_grace(self) -> None:
        self._grace_until = self.clock.now + self.grace_period

    def pause_for_disconnect(self) -> None:
        self._grace_until = float("inf")

    def set_message_arrival(self, arrived_at: float | None) -> None:
        self._message_arrived_at = arrived_at

    def _arrival_time(self) -> float:
        return self.clock.now if self._message_arrived_at is None else self._message_arrived_at

    @property
    def next_deadline(self) -> float | None:
        deadlines = []
        if self._leader == self.node_id and self._negotiation_deadline is not None:
            deadlines.append(self._negotiation_deadline)
        if self.collaboration and self._active_request_id is not None:
            request = self._requests_seen.get(self._active_request_id)
            if (
                request is not None
                and self._active_request_id not in self._fallback_request_ids
                and self._active_request_id not in self._awards_by_request
            ):
                deadlines.append(request["arrived_at"] + 2.0)
        return min(deadlines) if deadlines else None

    def process_timers(self) -> None:
        self._refresh_negotiation_fallbacks()
        self._process_negotiation_deadline()
        self._enforce_plan()

    def handle_event(self, event):
        """Apply one event to the runtime state."""
        previous_leader = self._leader
        if isinstance(event, SensorReading):
            self._apply_sensor(event)
        elif isinstance(event, Presence):
            self._apply_presence(event)
        elif isinstance(event, PeerHeartbeat):
            if event.node == self.node_id:
                if event.instance_id and event.instance_id != self.instance_id:
                    raise DuplicateNodeIdError(self.node_id)
            else:
                self.last_seen[event.node] = self._arrival_time()
            self._offline = False
        elif isinstance(event, PeerState):
            self.peer_states[event.station] = {
                "status": event.status,
                "ts": event.ts,
                "owner": event.node,
                "arrived_at": self._arrival_time(),
            }
        elif isinstance(event, PeerLeft):
            if event.node == self.node_id:
                self._offline = True
            self.last_seen.pop(event.node, None)
            self.peer_states = {
                station: report
                for station, report in self.peer_states.items()
                if report["owner"] != event.node
            }

        self._refresh_view()
        if previous_leader != self._leader:
            self._restart_request_after_leader_change()
        if isinstance(event, Plan):
            self._accept_plan(event)
        self._refresh_offload_request()
        self._refresh_negotiation_fallbacks()
        self._process_negotiation_deadline()
        self._enforce_plan()
        self._maybe_publish_plan()
        if isinstance(event, (Presence, SensorReading)):
            if self.ownership(event.station) == self.node_id:
                self._publish_own_state(event.station)

    def handle_command(self, station: str, action: str) -> None:
        if action == "reparer":
            self.controllers[station].clear_failure_history()
            self._last_shortfall = -1.0
            self._refresh_offload_request()
            self._enforce_plan()
            self._maybe_publish_plan()
            if self.ownership(station) == self.node_id:
                self._publish_own_state(station)

    def _on_machine_command(self, topic: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        station = topic.split("/")[1]
        action = str(payload.get("action", payload.get("command", "")))
        if action == "reparer":
            self.handle_command(station, action)

    def tick(self) -> None:
        self._refresh_presence()
        for controller in self.controllers.values():
            controller.tick()
        self._refresh_view()
        self._refresh_offload_request()
        self.process_timers()
        self._maybe_publish_plan()
        self._publish_own_state()

    def _apply_sensor(self, event: SensorReading) -> None:
        controller = self.controllers[event.station]
        arrived_at = self._arrival_time()
        controller.apply_sensor(event.metric, event.value, ts=arrived_at)
        self._station_input_ts[event.station] = arrived_at
        if event.station == self.node_id and event.metric == "temperature":
            self.temperature = float(event.value)
        self._refresh_view()

    def _apply_presence(self, event: Presence) -> None:
        arrived_at = self._arrival_time()
        self._presence_leases[event.station] = arrived_at
        self._station_input_ts[event.station] = arrived_at
        controller = self.controllers[event.station]
        controller.apply_presence(event.present, ts=event.ts)
        self._refresh_view()

    def _refresh_presence(self) -> None:
        now = self.clock.now
        for station, ts in list(self._presence_leases.items()):
            if now - ts > self.PRESENCE_LEASE:
                self.controllers[station].apply_presence(False, ts=now)
                del self._presence_leases[station]

    def _refresh_view(self) -> None:
        alive = self.alive_set()
        self._leader = elect_leader(alive) if alive else None

        for station in self.nodes:
            if self.grace_active or not self.collaboration:
                owner = self.node_id if station == self.node_id else None
            else:
                owner = station_owner(station, self.nodes, alive)
            self._owners[station] = owner
            self.controllers[station].on_owner_change(owner)

    def my_stations(self) -> List[str]:
        if self.grace_active or not self.collaboration:
            return [self.node_id]
        return my_stations(self.node_id, self.nodes, self.alive_set())

    def ownership(self, station: str) -> str | None:
        if self.grace_active or not self.collaboration:
            return self.node_id if station == self.node_id else None
        return self._owners.get(station, station_owner(station, self.nodes, self.alive_set()))

    def alive_set(self) -> set[str]:
        alive = {
            node
            for node, ts in self.last_seen.items()
            if self.clock.now - ts <= self.STATE_TTL
        }
        if not self._offline:
            alive.add(self.node_id)
        return alive

    def state_for(self, node: str) -> str:
        if node == self.node_id and self.ownership(node) == self.node_id:
            return self.controllers[node].state
        return effective_states(self.peer_states, self.nodes, self.alive_set()).get(node, "DEAD")

    def presence_valid(self, station: str) -> bool:
        ts = self._presence_leases.get(station)
        if ts is None:
            return False
        return self.clock.now - ts <= self.PRESENCE_LEASE

    def _record_message(self, message_type: str) -> None:
        self.messages_by_type[message_type] = self.messages_by_type.get(message_type, 0) + 1

    def _publish_offload(self, message_type: str, payload: Dict[str, Any]) -> None:
        self._record_message(f"{message_type}_sent")
        self.bus.publish(f"fog/offload/{message_type}", payload, source=self.node_id)

    def _refresh_offload_request(self) -> None:
        if self.grace_active or not self.collaboration or self.node_id not in self.controllers:
            return
        local_state = self.controllers[self.node_id].state
        shortfall = round(max(self.share - CAPACITY[local_state], 0.0), 1)
        if shortfall == self._last_shortfall:
            return
        self._last_shortfall = shortfall
        if shortfall <= 0.0:
            self._active_request_id = None
            return

        self._request_sequence += 1
        request_id = f"{self.node_id}-{self._request_sequence}"
        request = {
            "id": request_id,
            "from": self.node_id,
            "pieces": shortfall,
            "ts": self.clock.now,
            "arrived_at": self.clock.now,
        }
        self._active_request_id = request_id
        self._requests_seen[request_id] = request
        self._latest_request_by_node[self.node_id] = request_id
        self._negotiation_started[request_id] = self.clock.now
        self._publish_offload(
            "request",
            {key: value for key, value in request.items() if key != "arrived_at"},
        )

    def _restart_request_after_leader_change(self) -> None:
        if (
            not self.collaboration
            or self.grace_active
            or self._active_request_id is None
            or self._leader is None
        ):
            return
        request = self._requests_seen.get(self._active_request_id)
        if request is None:
            return
        resent = {**request, "ts": self.clock.now, "arrived_at": self.clock.now}
        self._requests_seen[self._active_request_id] = resent
        self._negotiation_started[self._active_request_id] = self.clock.now
        self._fallback_request_ids.discard(self._active_request_id)
        self._publish_offload(
            "request",
            {key: value for key, value in resent.items() if key != "arrived_at"},
        )

    def _on_offload_request(self, _topic: str, payload: Any) -> None:
        if self.grace_active or not self.collaboration or not isinstance(payload, dict):
            return
        try:
            request = {
                "id": str(payload["id"]),
                "from": str(payload["from"]),
                "pieces": max(float(payload["pieces"]), 0.0),
                "ts": float(payload["ts"]),
                "arrived_at": self._arrival_time(),
            }
        except (KeyError, TypeError, ValueError):
            return
        self._record_message("request_received")
        request_id = request["id"]
        previous_id = self._latest_request_by_node.get(request["from"])
        if previous_id is not None and previous_id != request_id:
            self._pending_requests.pop(previous_id, None)
            self._offers_by_request.pop(previous_id, None)
        self._requests_seen[request_id] = request
        self._latest_request_by_node[request["from"]] = request_id

        if self._leader == self.node_id:
            if (
                self._negotiation_deadline is not None
                and self.clock.now >= self._negotiation_deadline
            ):
                self._process_negotiation_deadline()
            if request_id not in self._pending_requests:
                self.negotiations_total += 1
                self._negotiation_started[request_id] = self.clock.now
            self._pending_requests[request_id] = request
            if self._negotiation_deadline is None:
                self._negotiation_deadline = self.clock.now + 0.4

        if request["from"] != self.node_id:
            self._send_offer(request)

    def _send_offer(self, request: Dict[str, Any]) -> None:
        local_state = self.controllers[self.node_id].state
        spare, cost = node_margin(
            local_state,
            self.temperature,
            self.tool_wear,
            share=self.share,
        )
        committed = sum(
            awards.get(self.node_id, 0.0)
            for request_id, awards in self._awards_by_request.items()
            if (
                self._latest_request_by_node.get(
                    self._requests_seen.get(request_id, {}).get("from", "")
                )
                == request_id
            )
        )
        offer = {
            "req": request["id"],
            "from": self.node_id,
            "pieces": round(max(spare - committed, 0.0), 1),
            "cost": cost,
        }
        self._publish_offload("offer", offer)

    def _on_offload_offer(self, _topic: str, payload: Any) -> None:
        if self.grace_active or not self.collaboration or not isinstance(payload, dict):
            return
        try:
            offer = {
                "req": str(payload["req"]),
                "from": str(payload["from"]),
                "pieces": max(float(payload["pieces"]), 0.0),
                "cost": max(float(payload["cost"]), 0.0),
            }
        except (KeyError, TypeError, ValueError):
            return
        self._record_message("offer_received")
        if self._leader != self.node_id or offer["req"] not in self._pending_requests:
            return
        self._offers_by_request.setdefault(offer["req"], {})[offer["from"]] = offer

    def _process_negotiation_deadline(self) -> None:
        if (
            self.grace_active
            or self._leader != self.node_id
            or self._negotiation_deadline is None
            or self.clock.now < self._negotiation_deadline
        ):
            return
        requests = [
            request
            for request_id, request in self._pending_requests.items()
            if self._latest_request_by_node.get(request["from"]) == request_id
        ]
        alive = self.alive_set()
        offers = [
            offer
            for request_id in self._pending_requests
            for offer in self._offers_by_request.get(request_id, {}).values()
            if offer["from"] in alive
        ]
        awards = allocate_offers(requests, offers)
        self._negotiation_deadline = None
        for request in requests:
            request_id = request["id"]
            granted = awards.get(request_id, {})
            self.negotiation_duration += max(
                self.clock.now - request["arrived_at"],
                0.0,
            )
            self.offload_pieces_total += sum(granted.values())
            self._pending_requests.pop(request_id, None)
            self._offers_by_request.pop(request_id, None)
            self._publish_offload("award", {"req": request_id, "awards": granted})

    def _on_offload_award(self, _topic: str, payload: Any) -> None:
        if self.grace_active or not self.collaboration or not isinstance(payload, dict):
            return
        request_id = str(payload.get("req", ""))
        raw_awards = payload.get("awards")
        if not request_id or not isinstance(raw_awards, dict):
            return
        if request_id not in self._requests_seen:
            return
        request = self._requests_seen[request_id]
        if self._latest_request_by_node.get(request["from"]) != request_id:
            return
        awards = {
            str(node): max(float(pieces), 0.0)
            for node, pieces in raw_awards.items()
        }
        self._record_message("award_received")
        self._awards_by_request[request_id] = awards
        self._enforce_plan()
        self._maybe_publish_plan()

    def _refresh_negotiation_fallbacks(self) -> None:
        if self.grace_active or not self.collaboration:
            return
        for request_id, request in self._requests_seen.items():
            if (
                request["from"] != self.node_id
                or self._latest_request_by_node.get(request["from"]) != request_id
            ):
                continue
            if request_id in self._fallback_request_ids:
                continue
            granted = sum(self._awards_by_request.get(request_id, {}).values())
            if granted <= 0.0 and self.clock.now - request["arrived_at"] >= 2.0:
                self._fallback_request_ids.add(request_id)
                self.negotiation_fallback_total += 1

    def _offload_assignments(self, states: Dict[str, str]) -> Dict[str, float]:
        if not self.collaboration:
            return {
                station: min(self.share, CAPACITY[state])
                for station, state in states.items()
            }

        pending_award = any(
            self._latest_request_by_node.get(request["from"]) == request_id
            and request_id not in self._awards_by_request
            and request_id not in self._fallback_request_ids
            and self.clock.now - request["arrived_at"] < 2.0
            for request_id, request in self._requests_seen.items()
        )
        if pending_award:
            return dict(self.applied_assignments)

        fallback = any(
            self._latest_request_by_node.get(request["from"]) == request_id
            and request_id in self._fallback_request_ids
            for request_id, request in self._requests_seen.items()
        )
        stale_plan = self.clock.now - self._last_plan_received_ts >= self.PLAN_TTL
        if fallback or stale_plan:
            if self._received_plan is not None and not stale_plan:
                return dict(self._received_plan.assignments)
            return line_plan(self.line_target, states)[1]

        assignments = {
            station: min(self.share, CAPACITY[state])
            for station, state in states.items()
        }
        for request_id, request in self._requests_seen.items():
            if self._latest_request_by_node.get(request["from"]) != request_id:
                continue
            requester_state = states.get(request["from"])
            if requester_state is None:
                continue
            current_shortfall = max(
                self.share - CAPACITY[requester_state],
                0.0,
            )
            if current_shortfall <= 0.0:
                continue
            for supplier, pieces in self._awards_by_request.get(request_id, {}).items():
                if supplier in assignments:
                    assignments[supplier] += min(pieces, current_shortfall)
        return assignments

    def _on_plan_message(self, _topic: str, payload: Any) -> None:
        if self.grace_active or not self.collaboration:
            return
        self.messages_by_type["plan_received"] = self.messages_by_type.get("plan_received", 0) + 1
        if not isinstance(payload, dict):
            return
        try:
            plan = Plan(
                leader=payload["leader"],
                assignments=payload["assignments"],
                ts=float(payload["ts"]),
                reason=payload.get("reason", "published"),
            )
        except (KeyError, TypeError, ValueError):
            return
        self.handle_event(plan)

    def _on_station_state_message(self, _topic: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        try:
            owner = str(payload.get("owner", payload.get("id", "")))
            if owner == self.node_id:
                return
            event = PeerState(
                owner,
                str(payload.get("station", payload.get("machine"))),
                str(payload["status"]),
                float(payload["ts"]),
            )
        except (KeyError, TypeError, ValueError):
            return
        self.handle_event(event)

    def _accept_plan(self, plan: Plan) -> None:
        if self.grace_active or not self.collaboration:
            return
        if plan.leader != self._leader or plan.leader not in self.alive_set():
            return
        self._received_plan = plan
        self._last_plan_received_ts = self._arrival_time()
        self._fallback_active = False

    def _state_snapshot(self) -> Dict[str, str]:
        if self.grace_active:
            return {self.node_id: self.controllers[self.node_id].state}
        states: Dict[str, str] = {}
        alive = self.alive_set()
        remote_states = effective_states(self.peer_states, self.nodes, alive)
        for station in self.nodes:
            if self.ownership(station) == self.node_id:
                previous = self.peer_states.get(station)
                if (
                    previous is not None
                    and previous["owner"] != self.node_id
                    and previous["owner"] not in alive
                ):
                    states[station] = "DEAD"
                else:
                    states[station] = self.controllers[station].state
            else:
                states[station] = remote_states[station]
        return states

    def _enforce_plan(self) -> None:
        states = self._state_snapshot()
        if self.grace_active or not self.collaboration:
            assignments = {
                self.node_id: min(
                    self.share,
                    CAPACITY[self.controllers[self.node_id].state],
                )
            }
        else:
            assignments = self._offload_assignments(states)
        self._fallback_active = any(
            self._latest_request_by_node.get(request["from"]) == request_id
            and request_id in self._fallback_request_ids
            for request_id, request in self._requests_seen.items()
        ) or (
            not self.grace_active
            and self.clock.now - self._last_plan_received_ts >= self.PLAN_TTL
        )

        for station in self.nodes:
            if self.grace_active and station != self.node_id:
                continue
            if not self.collaboration and station != self.node_id:
                continue
            state = (
                self.controllers[station].state
                if self.ownership(station) == self.node_id
                else states[station]
            )
            command = min(
                max(float(assignments.get(station, 0.0)), 0.0),
                CAPACITY[state],
            )
            self.applied_assignments[station] = command
            owner = self.ownership(station)
            if owner != self.node_id:
                continue
            signature = (command, state, owner)
            previous_publish = self._last_actuator_publish_ts.get(station)
            if (
                self._last_actuator_commands.get(station) == signature
                and previous_publish is not None
                and self.clock.now - previous_publish < self.ACTUATOR_REFRESH
            ):
                continue
            self.bus.publish(
                f"fog/{station}/actuators",
                {
                    "station": station,
                    "owner": owner,
                    "state": state,
                    "target": command,
                    "ts": self.clock.now,
                },
                source=self.node_id,
            )
            self._last_actuator_commands[station] = signature
            self._last_actuator_publish_ts[station] = self.clock.now

    def _maybe_publish_plan(self) -> None:
        if self.grace_active or not self.collaboration or self._leader != self.node_id:
            return

        states = self._state_snapshot()
        signature = tuple(sorted(states.items()))
        assignments = dict(self.applied_assignments)
        assignment_signature = tuple(sorted(assignments.items()))
        leader_changed = self._last_plan_leader != self.node_id
        state_changed = self._last_plan_states != signature
        assignments_changed = self._last_plan_assignments != assignment_signature
        periodic = (
            self._last_plan_publish_ts is None
            or self.clock.now - self._last_plan_publish_ts >= self.PLAN_INTERVAL
        )
        if not (leader_changed or state_changed or assignments_changed or periodic):
            return

        reason = (
            "leader_change"
            if leader_changed
            else "state_change"
            if state_changed
            else "assignment_change"
            if assignments_changed
            else "periodic"
        )
        rate = sum(assignments.values())
        payload = {
            "leader": self.node_id,
            "assignments": assignments,
            "states": states,
            "rate": rate,
            "ts": self.clock.now,
            "reason": reason,
        }
        self._last_plan_publish_ts = self.clock.now
        self._last_plan_states = signature
        self._last_plan_leader = self.node_id
        self._last_plan_assignments = assignment_signature
        self.messages_by_type["plan"] = self.messages_by_type.get("plan", 0) + 1
        self.bus.publish("fog/line/plan", payload, retain=True, source=self.node_id)

        self.messages_by_type["kpi"] = self.messages_by_type.get("kpi", 0) + 1
        self.bus.publish(
            "fog/line/kpi",
            {
                "leader": self.node_id,
                "ts": self.clock.now,
                "rate": rate,
                "baseline_rate": baseline_rate(self.line_target, states),
                "pieces_saved_per_min": max(
                    rate - baseline_rate(self.line_target, states),
                    0.0,
                ),
            },
            source=self.node_id,
        )

    def _publish_own_state(self, station: str | None = None) -> None:
        if self.grace_active:
            stations = [self.node_id]
        else:
            stations = [station] if station is not None else self.nodes
        for station in stations:
            if self.ownership(station) != self.node_id:
                continue
            last_published = self._last_state_pub_ts.get(station)
            changed = self._last_state_status.get(station) != self.controllers[station].state
            if (
                last_published is not None
                and not changed
                and self.clock.now - last_published < self._state_publish_interval
            ):
                continue
            payload = {
                "id": self.node_id,
                "station": station,
                "status": self.controllers[station].state,
                "owner": self.node_id,
                "ts": self.clock.now,
            }
            self.bus.publish(f"fog/{station}/state", payload, retain=True, source=self.node_id)
            self._last_state_pub_ts[station] = self.clock.now
            self._last_state_status[station] = self.controllers[station].state
            self.peer_states[station] = {
                "status": self.controllers[station].state,
                "owner": self.node_id,
                "ts": self.clock.now,
                "arrived_at": self.clock.now,
            }
            self.messages_by_type["state"] = self.messages_by_type.get("state", 0) + 1

    def shutdown(self) -> None:
        self._offline = True
        self.bus.publish(
            f"fog/heartbeat/{self.node_id}",
            {
                "id": self.node_id,
                "instance_id": self.instance_id,
                "alive": False,
            },
            source=self.node_id,
        )


__all__ = [
    "FakeClock",
    "NodeCore",
    "DuplicateNodeIdError",
    "SensorReading",
    "Presence",
    "PeerHeartbeat",
    "PeerState",
    "PeerLeft",
    "Plan",
    "StationController",
]
