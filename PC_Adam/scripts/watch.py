"""Watch all SmartFactory MQTT traffic from a console."""

from __future__ import annotations

import argparse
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


@dataclass(frozen=True)
class WatchEvent:
    kind: str
    value: Any
    arrived_at: float


def _ascii(value: Any) -> str:
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def _configure_logging() -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    return logging.getLogger("smartfactory-watch")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument(
        "--keepalive",
        type=int,
        default=int(os.getenv("MQTT_KEEPALIVE", "5")),
    )
    parser.add_argument("--topic", action="append", dest="topics")
    args = parser.parse_args()
    topics = args.topics or ["fog/#", "usine/#"]
    logger = _configure_logging()
    logger.info(
        "watch startup host=%s port=%s topics=%s",
        _ascii(args.host),
        args.port,
        ",".join(topics),
    )

    events: queue.Queue[WatchEvent] = queue.Queue()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"smartfactory-watch-{os.getpid()}-{uuid.uuid4().hex}",
    )
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_connect = lambda _client, _userdata, _flags, reason, _props: events.put(
        WatchEvent("connected", reason, time.monotonic())
    )
    client.on_disconnect = lambda _client, _userdata, _flags, reason, _props: events.put(
        WatchEvent("disconnected", reason, time.monotonic())
    )
    client.on_connect_fail = lambda _client, _userdata: events.put(
        WatchEvent("retrying", "connection attempt failed", time.monotonic())
    )
    client.on_message = lambda _client, _userdata, message: events.put(
        WatchEvent(
            "message",
            (message.topic, bytes(message.payload)),
            time.monotonic(),
        )
    )

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())
    client.connect_async(args.host, args.port, keepalive=args.keepalive)
    client.loop_start()

    try:
        while not stop.is_set():
            try:
                event = events.get(timeout=0.5)
            except queue.Empty:
                continue
            if event.kind == "connected":
                logger.info("mqtt connected reason=%s", _ascii(event.value))
                for topic in topics:
                    client.subscribe(topic, qos=0)
            elif event.kind == "disconnected":
                logger.warning("mqtt disconnected retrying=yes reason=%s", _ascii(event.value))
            elif event.kind == "retrying":
                logger.warning("mqtt retrying reason=%s", _ascii(event.value))
            else:
                topic, payload = event.value
                logger.info("message topic=%s payload=%s", _ascii(topic), _ascii(payload))
    finally:
        client.disconnect()
        client.loop_stop()
        logger.info("watch stopped")


if __name__ == "__main__":
    main()
