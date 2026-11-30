"""MQTT edge runner for one standalone simulated machine."""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import signal
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

import paho.mqtt.client as mqtt

from model import MachineModel

ROOT = os.path.dirname(os.path.dirname(__file__))
FOG_NODE = os.path.join(ROOT, "fog-node")
if FOG_NODE not in sys.path:
    sys.path.insert(0, FOG_NODE)

from codec import BusMessage, Codec, qos_for_topic  # noqa: E402


@dataclass(frozen=True)
class Incoming:
    topic: str
    payload: bytes
    arrived_at: float


@dataclass(frozen=True)
class Connected:
    reason_code: Any


@dataclass(frozen=True)
class Disconnected:
    reason_code: Any


@dataclass(frozen=True)
class ConnectFailed:
    reason: str


def _logger(machine_id: str) -> logging.LoggerAdapter:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [node=%(node_id)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    return logging.LoggerAdapter(
        logging.getLogger("machine-sim"),
        {"node_id": machine_id},
    )


def _ascii(value: Any) -> str:
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def _connection_settings(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument(
        "--keepalive",
        type=int,
        default=int(os.getenv("MQTT_KEEPALIVE", "5")),
    )
    args = parser.parse_args([] if argv is None else argv)
    return {"host": args.host, "port": args.port, "keepalive": args.keepalive}


def _is_duplicate_instance(payload: Any, machine_id: str, instance_id: str) -> bool:
    return (
        isinstance(payload, dict)
        and payload.get("id") == machine_id
        and payload.get("alive") is True
        and payload.get("instance_id") != instance_id
    )


def run(argv: list[str] | None = None) -> int:
    machine_id = os.getenv("NODE_ID", "A").strip().upper()
    connection = _connection_settings(argv)
    host = connection["host"]
    port = connection["port"]
    keepalive = connection["keepalive"]
    seed = int(os.getenv("MACHINE_SEED", "0"))
    instance_id = uuid.uuid4().hex
    logger = _logger(machine_id)
    logger.info(
        "startup config mqtt=%s:%s seed=%s watchdog_safe_rate=15.0",
        _ascii(host),
        port,
        seed,
    )
    incoming: queue.Queue[Any] = queue.Queue()
    clock = _RealtimeClock()
    machine = MachineModel(machine_id, clock, seed=seed)
    codec = Codec()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"machine-{machine_id}-{instance_id}",
    )
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.will_set(
        f"usine/{machine_id}/alive",
        json.dumps(
            {"id": machine_id, "instance_id": instance_id, "alive": False},
            separators=(",", ":"),
        ),
        qos=1,
        retain=True,
    )
    client.on_connect = lambda _client, _userdata, _flags, reason, _props: incoming.put(
        Connected(reason)
    )
    client.on_disconnect = lambda _client, _userdata, _flags, reason, _props: incoming.put(
        Disconnected(reason)
    )
    client.on_connect_fail = lambda _client, _userdata: incoming.put(
        ConnectFailed("connection attempt failed; automatic reconnect enabled")
    )
    client.on_message = lambda _client, _userdata, message: incoming.put(
        Incoming(message.topic, bytes(message.payload), time.monotonic())
    )

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())

    client.connect_async(host, port, keepalive=keepalive)
    client.loop_start()
    next_step = time.monotonic() + 1.0
    next_alive = time.monotonic() + 2.0
    next_reading_log = time.monotonic() + 10.0
    watchdog_active = machine._last_actuator_ts is None
    production_topic = f"usine/{machine_id}/production"
    published_counter: tuple[str | None, int, int | None] | None = None
    next_production = time.monotonic() + 5.0

    def publish_production() -> None:
        nonlocal published_counter, next_production
        client.publish(
            production_topic,
            json.dumps(
                {
                    "id": machine_id,
                    "order": machine.order_id,
                    "produced": machine.produced,
                    "limit": machine.limit,
                    "ts": clock.now,
                },
                separators=(",", ":"),
            ),
            qos=1,
            retain=True,
        )
        published_counter = (machine.order_id, machine.produced, machine.limit)
        next_production = time.monotonic() + 5.0

    duplicate_instance = False
    if watchdog_active:
        logger.warning("watchdog active no_actuator_command safe_rate=15.0")

    try:
        while not stop.is_set():
            timeout = max(0.0, next_step - time.monotonic())
            try:
                event = incoming.get(timeout=timeout)
            except queue.Empty:
                event = None

            if isinstance(event, Connected):
                logger.info("mqtt connected reason=%s", _ascii(event.reason_code))
                client.subscribe(f"usine/{machine_id}/cmd", qos=1)
                client.subscribe(f"fog/{machine_id}/actuators", qos=1)
                alive_topic = f"usine/{machine_id}/alive"
                client.subscribe(alive_topic, qos=1)
                # Compteur retenu d'abord : en cas de redémarrage on le reprend avant la commande.
                client.subscribe(production_topic, qos=1)
                client.subscribe("fog/line/order", qos=1)
                client.publish(
                    alive_topic,
                    json.dumps(
                        {
                            "id": machine_id,
                            "instance_id": instance_id,
                            "alive": True,
                        },
                        separators=(",", ":"),
                    ),
                    qos=1,
                    retain=True,
                )
                next_alive = time.monotonic() + 2.0
            elif isinstance(event, Disconnected):
                logger.warning(
                    "mqtt disconnected retrying=yes reason=%s",
                    _ascii(event.reason_code),
                )
            elif isinstance(event, ConnectFailed):
                logger.warning(
                    "mqtt retrying host=%s port=%s reason=%s",
                    _ascii(host),
                    port,
                    _ascii(event.reason),
                )
            elif isinstance(event, Incoming):
                if event.topic == f"usine/{machine_id}/alive":
                    try:
                        alive_message = json.loads(event.payload)
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        logger.warning("malformed alive payload ignored")
                        continue
                    if _is_duplicate_instance(alive_message, machine_id, instance_id):
                        logger.error("duplicate node id")
                        duplicate_instance = True
                        stop.set()
                    continue
                if event.topic in ("fog/line/order", production_topic):
                    try:
                        message = json.loads(event.payload)
                        if not isinstance(message, dict):
                            continue
                        if event.topic == "fog/line/order":
                            previous_order = machine.order_id
                            machine.on_order(str(message["id"]))
                            if machine.order_id != previous_order:
                                logger.info(
                                    "order received id=%s total=%s produced=%d",
                                    _ascii(machine.order_id),
                                    _ascii(message.get("total", "?")),
                                    machine.produced,
                                )
                        elif message.get("order") is not None:
                            machine.restore_counter(str(message["order"]), int(message["produced"]))
                    except (UnicodeDecodeError, ValueError, TypeError, KeyError):
                        logger.warning("malformed payload ignored topic=%s", _ascii(event.topic))
                    continue
                decoded = codec.decode(event.topic, event.payload)
                if isinstance(decoded, BusMessage):
                    if event.topic == f"usine/{machine_id}/cmd":
                        logger.info(
                            "command received action=%s",
                            _ascii(decoded.payload.get("action", "unknown")),
                        )
                        machine.on_cmd(decoded.payload)
                    elif event.topic == f"fog/{machine_id}/actuators":
                        logger.info(
                            "actuator received rate=%.1f limit=%s",
                            float(decoded.payload["rate"]),
                            decoded.payload.get("limit"),
                        )
                        machine.on_actuator(decoded.payload)
                elif decoded is None:
                    logger.warning("malformed payload ignored topic=%s", _ascii(event.topic))

            now = time.monotonic()
            if now >= next_alive:
                client.publish(
                    f"usine/{machine_id}/alive",
                    json.dumps(
                        {
                            "id": machine_id,
                            "instance_id": instance_id,
                            "alive": True,
                        },
                        separators=(",", ":"),
                    ),
                    qos=1,
                    retain=True,
                )
                next_alive = now + 2.0
            if now >= next_step:
                readings = machine.step()
                for metric in ("vibration", "temperature", "energy"):
                    topic = f"usine/{machine_id}/{metric}"
                    payload = json.dumps(
                        {"value": getattr(readings, metric), "ts": clock.now},
                        separators=(",", ":"),
                    )
                    client.publish(topic, payload, qos=qos_for_topic(topic), retain=False)
                counter = (machine.order_id, machine.produced, machine.limit)
                if counter != published_counter or now >= next_production:
                    if (
                        machine.finished
                        and published_counter is not None
                        and published_counter[1] < machine.produced
                    ):
                        logger.info(
                            "quota reached order=%s produced=%d",
                            _ascii(machine.order_id),
                            machine.produced,
                        )
                    publish_production()
                current_watchdog = (
                    not machine.failed
                    and machine._last_actuator_ts is not None
                    and clock.now - machine._last_actuator_ts >= machine.WATCHDOG_TIMEOUT
                )
                if current_watchdog != watchdog_active and current_watchdog:
                    logger.warning(
                        "watchdog triggered no_actuator_seconds=%.1f safe_rate=15.0",
                        clock.now - machine._last_actuator_ts,
                    )
                watchdog_active = current_watchdog
                if now >= next_reading_log:
                    logger.info(
                        "readings work_rate=%.1f vibration=%.3f temperature=%.2f energy=%.3f"
                        " produced=%d/%s",
                        machine.work_rate,
                        readings.vibration,
                        readings.temperature,
                        readings.energy,
                        machine.produced,
                        machine.limit if machine.limit is not None else "-",
                    )
                    next_reading_log = now + 10.0
                next_step = now + 1.0
    finally:
        client.publish(
            f"usine/{machine_id}/alive",
            json.dumps(
                {"id": machine_id, "instance_id": instance_id, "alive": False},
                separators=(",", ":"),
            ),
            qos=1,
            retain=True,
        )
        client.disconnect()
        client.loop_stop()
        logger.info("shutdown work_rate=%.1f", machine.work_rate)
    return 1 if duplicate_instance else 0


class _RealtimeClock:
    @property
    def now(self) -> float:
        return time.monotonic()


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
