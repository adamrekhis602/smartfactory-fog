"""Verifie que le broker MQTT est joignable et liste les noeuds Fog deja vus."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time

import paho.mqtt.client as mqtt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument("--wait", type=float, default=4.0)
    args = parser.parse_args()

    print(f"1) Reseau : connexion TCP a {args.host}:{args.port} ...")
    try:
        with socket.create_connection((args.host, args.port), timeout=3):
            pass
    except OSError as exc:
        print(f"   [ECHEC] {exc}")
        print("   -> Verifier : IP du PC d'Adam, broker lance, pare-feu ouvert, meme reseau.")
        return 1
    print("   [OK]")

    print("2) MQTT : connexion au broker ...")
    seen: dict[str, str] = {}
    connected = {"rc": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        connected["rc"] = reason_code
        client.subscribe("fog/heartbeat/+")
        client.subscribe("usine/+/alive")

    def on_message(client, userdata, msg):
        try:
            payload = json.loads(msg.payload or b"{}")
        except ValueError:
            return
        parts = msg.topic.split("/")
        if len(parts) == 3 and parts[0] == "fog" and parts[1] == "heartbeat":
            kind, name = "noeud", parts[2]
        elif len(parts) == 3 and parts[0] == "usine" and parts[2] == "alive":
            kind, name = "machine", parts[1]
        else:
            return
        alive = payload.get("alive", True)
        seen[f"{kind} {name}"] = "vivant" if alive is not False else "mort"

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"check-{socket.gethostname()}-{os.getpid()}"
    )
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(args.host, args.port, keepalive=5)
    except OSError as exc:
        print(f"   [ECHEC] {exc}")
        return 1
    client.loop_start()
    deadline = time.monotonic() + args.wait
    while time.monotonic() < deadline:
        time.sleep(0.2)
    client.disconnect()
    client.loop_stop()
    if connected["rc"] is None or connected["rc"].is_failure:
        print(f"   [ECHEC] refus du broker : {connected['rc']}")
        return 1
    print("   [OK]")
    print("3) Vus sur le broker :", ", ".join(f"{k} ({v})" for k, v in sorted(seen.items())) or "rien")
    return 0


if __name__ == "__main__":
    sys.exit(main())
