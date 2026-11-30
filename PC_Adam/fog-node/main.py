"""Real MQTT runtime for one Fog node."""

from __future__ import annotations

import argparse
import os
import logging
import queue
import signal
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from bus import (
    BrokerConnected,
    BrokerConnectFailed,
    BrokerDisconnected,
    BusPublished,
    MqttBus,
    QueuedPacket,
)
from codec import BusMessage, Codec
from node import DuplicateNodeIdError, NodeCore


@dataclass
class SystemClock:
    @property
    def now(self) -> float:
        return time.monotonic()


def _logger(node_id: str) -> logging.LoggerAdapter:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [node=%(node_id)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    return logging.LoggerAdapter(logging.getLogger("fog-node"), {"node_id": node_id})


def _ascii(value: Any) -> str:
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def _state_reason(controller) -> str:
    if controller.state == "PANNE":
        return "critical_vibration"
    if controller.state == "RALENTI" and controller.human_present:
        return "operator_present"
    if controller.state == "ATTENTION" and controller.warning_active:
        return "maintenance_warning"
    return "input_changed_or_condition_cleared"


def _log_changes(core, logger, known_alive, known_states, known_owners, previous_leader):
    alive = core.alive_set()
    for peer in sorted(alive - known_alive):
        if peer != core.node_id:
            logger.info("node joined peer=%s", peer)
    for peer in sorted(known_alive - alive):
        if peer != core.node_id:
            logger.warning("node left peer=%s", peer)
    known_alive.clear()
    known_alive.update(alive)

    current_leader = core.leader
    if current_leader != previous_leader:
        logger.info(
            "leader changed previous=%s current=%s",
            previous_leader or "none",
            current_leader or "none",
        )
    previous_leader = current_leader

    for station, controller in core.controllers.items():
        previous_state = known_states.get(station, controller.state)
        if controller.state != previous_state:
            logger.info(
                "station state station=%s previous=%s current=%s reason=%s",
                station,
                previous_state,
                controller.state,
                _state_reason(controller),
            )
            known_states[station] = controller.state
        owner = core.ownership(station)
        previous_owner = known_owners.get(station, owner)
        if owner != previous_owner:
            if owner == core.node_id:
                logger.info(
                    "station adopted station=%s previous_owner=%s owner=%s",
                    station,
                    previous_owner or "none",
                    owner,
                )
            known_owners[station] = owner
    return previous_leader


def _log_order(core, logger, known: dict[str, Any]) -> None:
    """Journalise une nouvelle commande, les nouveaux quotas et la fin de commande."""
    order = core.order
    order_id = order["id"] if order is not None else None
    if order_id != known.get("order"):
        known.clear()
        known["order"] = order_id
        if order is not None:
            logger.info("order started id=%s total=%d", _ascii(order_id), order["total"])
    if order is None:
        return
    quotas = {station: core.quota_for(station) for station in core.nodes}
    if quotas != known.get("quotas"):
        produced = core.produced_counts()
        logger.info(
            "order quotas id=%s %s transferred_total=%d",
            _ascii(order_id),
            " ".join(f"{s}={produced[s]}/{quotas[s]}" for s in core.nodes),
            core.transferred_total,
        )
        known["quotas"] = quotas
    done = sum(core.produced_counts().values()) >= order["total"]
    if done and not known.get("done"):
        logger.info("order finished id=%s total=%d", _ascii(order_id), order["total"])
    known["done"] = done


def _log_offload(logger, topic: str, payload: dict[str, Any], direction: str) -> None:
    if topic.endswith("/request"):
        logger.info(
            "offload request %s id=%s from=%s pieces=%.1f",
            direction,
            payload.get("id", "?"),
            payload.get("from", "?"),
            float(payload.get("pieces", 0.0)),
        )
    elif topic.endswith("/offer"):
        logger.info(
            "offload offer %s req=%s from=%s pieces=%.1f cost=%.3f",
            direction,
            payload.get("req", "?"),
            payload.get("from", "?"),
            float(payload.get("pieces", 0.0)),
            float(payload.get("cost", 0.0)),
        )
    elif topic.endswith("/award"):
        logger.info(
            "offload award %s req=%s awards=%s",
            direction,
            payload.get("req", "?"),
            _ascii(payload.get("awards", {})),
        )


def _environment(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    args = parser.parse_args([] if argv is None else argv)
    node_id = os.getenv("NODE_ID", "A").strip().upper()
    peers = [peer.strip().upper() for peer in os.getenv("PEERS", "").split(",")]
    selected_nodes = {node_id, *(peer for peer in peers if peer)}
    selected_nodes.update(("A", "B", "C"))
    nodes = [node for node in ("A", "B", "C") if node in selected_nodes]
    return {
        "node_id": node_id,
        "nodes": nodes,
        "host": args.host,
        "port": args.port,
        "keepalive": int(os.getenv("MQTT_KEEPALIVE", "5")),
        "line_target": float(os.getenv("LINE_TARGET", "120")),
        "collaboration": os.getenv("COLLABORATION", "on").strip().lower(),
        "tool_wear": float(os.getenv("TOOL_WEAR", "0")),
        "order_per_machine": int(os.getenv("ORDER_PER_MACHINE", "100")),
    }


def run() -> int:
    settings = _environment(sys.argv[1:])
    logger = _logger(settings["node_id"])
    peers = ",".join(node for node in settings["nodes"] if node != settings["node_id"])
    logger.info(
        "startup config peers=%s mqtt=%s:%s target=%.1f collaboration=%s tool_wear=%.2f"
        " order_per_machine=%d",
        peers or "none",
        _ascii(settings["host"]),
        settings["port"],
        settings["line_target"],
        _ascii(settings["collaboration"]),
        settings["tool_wear"],
        settings["order_per_machine"],
    )
    incoming: queue.Queue[Any] = queue.Queue()
    instance_id = uuid.uuid4().hex
    bus = MqttBus(
        settings["node_id"],
        settings["host"],
        settings["port"],
        incoming,
        keepalive=settings["keepalive"],
        instance_id=instance_id,
    )
    core = NodeCore(
        settings["node_id"],
        bus,
        SystemClock(),
        settings["nodes"],
        instance_id=instance_id,
        collaboration=settings["collaboration"],
        tool_wear=settings["tool_wear"],
        line_target=settings["line_target"],
        grace_period=4.0,
        order_per_machine=settings["order_per_machine"],
    )
    core.pause_for_disconnect()
    codec = Codec()

    for topic in (
        "usine/+/vibration",
        "usine/+/temperature",
        "usine/+/energy",
        "usine/+/presence",
        "usine/+/cmd",
        "fog/heartbeat/+",
        "fog/leader",
        "fog/maintenance",
        "fog/+/alert",
    ):
        bus.subscribe(topic, lambda _topic, _payload: None)

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())

    known_alive = {settings["node_id"]}
    known_states = {station: controller.state for station, controller in core.controllers.items()}
    known_owners = {station: core.ownership(station) for station in settings["nodes"]}
    previous_leader = None
    known_order: dict[str, Any] = {}
    core.tick()
    previous_leader = _log_changes(
        core,
        logger,
        known_alive,
        known_states,
        known_owners,
        previous_leader,
    )
    bus.start()
    next_tick = time.monotonic() + 1.0
    next_heartbeat = time.monotonic() + 2.0
    published_leader = None
    duplicate_node_id = False
    leader_since = core.clock.now
    next_status = time.monotonic() + 10.0

    try:
        while not stop.is_set():
            wake_at = min(next_tick, next_heartbeat)
            core_deadline = core.next_deadline
            if core_deadline is not None:
                seconds_until_core_deadline = max(core_deadline - core.clock.now, 0.0)
                wake_at = min(wake_at, time.monotonic() + seconds_until_core_deadline)
            timeout = max(0.0, wake_at - time.monotonic())
            try:
                queued = incoming.get(timeout=timeout)
            except queue.Empty:
                queued = None

            if isinstance(queued, BrokerConnected):
                logger.info("mqtt connected reason=%s", _ascii(queued.reason_code))
                core.begin_grace()
                bus.resubscribe()
                bus.republish_retained()
                bus.publish(
                    f"fog/heartbeat/{settings['node_id']}",
                    {
                        "id": settings["node_id"],
                        "instance_id": core.instance_id,
                        "ts": core.clock.now,
                        "leader": core.leader,
                    },
                )
            elif isinstance(queued, BrokerConnectFailed):
                logger.warning(
                    "mqtt retrying host=%s port=%s reason=%s",
                    _ascii(settings["host"]),
                    settings["port"],
                    _ascii(queued.reason),
                )
            elif isinstance(queued, QueuedPacket):
                core.set_message_arrival(queued.arrived_at)
                try:
                    decoded = codec.decode(queued.topic, queued.payload)
                    if decoded is None:
                        logger.warning("malformed payload ignored topic=%s", _ascii(queued.topic))
                    elif isinstance(decoded, BusMessage):
                        if decoded.topic.startswith("fog/offload/"):
                            _log_offload(logger, decoded.topic, decoded.payload, "received")
                        bus.dispatch(decoded.topic, decoded.payload)
                    else:
                        core.handle_event(decoded)
                except DuplicateNodeIdError:
                    logger.error("duplicate node id")
                    duplicate_node_id = True
                    stop.set()
                finally:
                    core.set_message_arrival(None)
            elif isinstance(queued, BrokerDisconnected):
                core.pause_for_disconnect()
                logger.warning(
                    "mqtt disconnected retrying=yes reason=%s",
                    _ascii(queued.reason_code),
                )
            elif isinstance(queued, BusPublished):
                _log_offload(logger, queued.topic, queued.payload, "sent")
            elif queued is None:
                core.process_timers()

            now = time.monotonic()
            if now >= next_tick:
                core.tick()
                next_tick = now + 1.0
            previous_leader = _log_changes(
                core,
                logger,
                known_alive,
                known_states,
                known_owners,
                previous_leader,
            )
            _log_order(core, logger, known_order)
            if now >= next_heartbeat:
                bus.publish(
                    f"fog/heartbeat/{settings['node_id']}",
                    {
                        "id": settings["node_id"],
                        "instance_id": core.instance_id,
                        "ts": core.clock.now,
                        "leader": core.leader,
                    },
                )
                next_heartbeat = now + 2.0

            current_leader = core.leader
            if current_leader != published_leader:
                published_leader = current_leader
                leader_since = core.clock.now
                bus.publish(
                    "fog/leader",
                    {
                        "leader": current_leader,
                        "since": leader_since,
                        "alive": sorted(core.alive_set()),
                    },
                    retain=True,
                )
            if now >= next_status:
                line_rate = sum(core.applied_assignments.values())
                stations = ",".join(core.my_stations()) or "none"
                order = core.order
                progress = "none"
                if order is not None:
                    produced = core.produced_counts()
                    progress = (
                        f"{sum(produced.values())}/{order['total']} ("
                        + " ".join(
                            f"{s}={produced[s]}/{core.quota_for(s)}" for s in core.nodes
                        )
                        + ")"
                    )
                logger.info(
                    "status leader=%s my_stations=%s line_rate=%.1f order=%s",
                    current_leader or "none",
                    stations,
                    line_rate,
                    _ascii(progress),
                )
                next_status = now + 10.0
    finally:
        core.shutdown()
        bus.close()
        logger.info("shutdown codec_errors_total=%d", codec.codec_errors_total)
    return 1 if duplicate_node_id else 0


if __name__ == "__main__":
    sys.exit(run())
