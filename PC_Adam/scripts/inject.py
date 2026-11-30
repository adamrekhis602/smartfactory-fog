"""Send presence and machine-fault commands to a local MQTT broker."""

from __future__ import annotations

import argparse
import json
import os
import time
import uuid

import paho.mqtt.client as mqtt


def _publish(client, topic: str, payload: dict) -> None:
    info = client.publish(
        topic,
        json.dumps(payload, separators=(",", ":")),
        qos=1,
        retain=False,
    )
    info.wait_for_publish(timeout=3.0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("presence", "defaut", "panne", "reparer"))
    parser.add_argument("machine", choices=("A", "B", "C"))
    parser.add_argument("value", nargs="?", choices=("on", "off"))
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument(
        "--keepalive",
        type=int,
        default=int(os.getenv("MQTT_KEEPALIVE", "5")),
    )
    arguments = parser.parse_args()

    if arguments.action == "presence" and arguments.value is None:
        parser.error("presence requires on or off")
    if arguments.action != "presence" and arguments.value is not None:
        parser.error("machine fault commands do not take on/off")

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"inject-{arguments.machine}-{os.getpid()}-{uuid.uuid4().hex}",
    )
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect(arguments.host, arguments.port, keepalive=arguments.keepalive)
    client.loop_start()

    try:
        if arguments.action == "presence":
            topic = f"usine/{arguments.machine}/presence"
            present = arguments.value == "on"
            if not present:
                _publish(client, topic, {"present": False, "ts": time.time()})
                return
            try:
                while True:
                    _publish(client, topic, {"present": True, "ts": time.time()})
                    time.sleep(2.0)
            except KeyboardInterrupt:
                _publish(client, topic, {"present": False, "ts": time.time()})
            return

        _publish(
            client,
            f"usine/{arguments.machine}/cmd",
            {"action": arguments.action, "ts": time.time()},
        )
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
