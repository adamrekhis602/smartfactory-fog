"""Journal des changements en direct (a lancer dans son propre terminal).

Une ligne n'est ecrite que lorsque quelque chose CHANGE (chef, etat d'un poste, plan de
ligne, ordres de charge, depart d'un noeud, aide demandee...), avec l'heure.
Les commandes envoyees par inject.py apparaissent aussi, donc on voit
"commande -> reaction" dans l'ordre. Tout est ecrit dans live_log.txt (recree a chaque
lancement). Arreter avec Ctrl+C.
"""
import json
import os
import time
import argparse
import uuid

LOGFILE = "live_log.txt"
# Valeurs qui changent a chaque seconde : on les ignore pour ne pas noyer le journal
VOLATILE = {"ts", "since", "vibration", "temperature", "power_kw", "energy", "ttc",
            "time", "timestamp"}
last = {}


def significant(topic, payload):
    """Chaine stable pour comparer deux messages, ou None si le message est sans interet."""
    try:
        data = json.loads(payload)
    except ValueError:
        return payload.decode(errors="replace")[:100]
    if topic.startswith("fog/heartbeat/"):
        # un heartbeat normal est ignore ; seul un depart (alive=false) est note
        if isinstance(data, dict) and data.get("alive") is False:
            return "DEPART " + json.dumps(data, sort_keys=True)
        return None
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if k not in VOLATILE}
    return json.dumps(data, sort_keys=True)


def handle(topic, payload):
    """Retourne la ligne a afficher, ou None s'il n'y a rien de nouveau."""
    value = significant(topic, payload)
    if value is None:
        last.pop(topic, None)  # un noeud vivant : un futur depart sera bien note
        return None
    always = topic.endswith("/cmd")  # une commande repetee est toujours notee
    if not always and last.get(topic) == value:
        return None
    last[topic] = value
    return f"{time.strftime('%H:%M:%S')}  {topic:<24} {value}"


def on_message(client, userdata, msg):
    line = handle(msg.topic, msg.payload)
    if line:
        print(line, flush=True)
        with open(LOGFILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def on_connect(client, userdata, flags, reason_code, properties=None):
    client.subscribe("fog/#")
    client.subscribe("usine/+/presence")
    client.subscribe("usine/+/cmd")


def main():
    import paho.mqtt.client as mqtt

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    parser.add_argument(
        "--keepalive",
        type=int,
        default=int(os.getenv("MQTT_KEEPALIVE", "5")),
    )
    args = parser.parse_args()
    with open(LOGFILE, "w", encoding="utf-8") as f:
        f.write("Journal des changements - heure / sujet / contenu\n")
    print(
        f"Journal des changements (broker {args.host}:{args.port}). "
        f"Fichier : {LOGFILE}. Ctrl+C pour arreter."
    )
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"eventlog-{os.getpid()}-{uuid.uuid4().hex}",
    )
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, args.port, keepalive=args.keepalive)
    client.loop_forever()


if __name__ == "__main__":
    main()