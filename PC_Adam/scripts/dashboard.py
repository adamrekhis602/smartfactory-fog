"""Tableau de bord web SmartFactory : affiche tout le trafic MQTT et envoie des commandes.

Aucun changement dans les noeuds : ce script est un simple client MQTT de plus.
Lancement : python scripts/dashboard.py --host 100.93.163.16  puis ouvrir http://localhost:8080
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
import uuid
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import paho.mqtt.client as mqtt

MACHINES = ("A", "B", "C")
ALIVE_WINDOW = 6.0  # meme regle que les noeuds : heure d'arrivee locale
ACTIONS = {"panne", "reparer", "defaut", "presence"}
ORDER_MAX = 10000  # garde-fou pour la saisie de la quantite
HTML_PATH = Path(__file__).with_name("dashboard.html")


class Board:
    """Etat vu par le tableau de bord. Les ages utilisent l'horloge locale monotone."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.connected = False
        self.st = {m: {} for m in MACHINES}  # derniere valeur par champ
        self.seen = {m: {} for m in MACHINES}  # heure d'arrivee locale par champ
        self.line: dict = {}
        self.events: deque = deque(maxlen=60)
        self.presence_on: set[str] = set()
        self.msg_count = 0
        self.msg_window: deque = deque()
        # Ordre de fabrication : commande en cours, quotas du chef, compteurs des machines
        self.order: dict = {}
        self.chef_note: dict = {}  # dernier message « machine du chef en panne » par machine
        self.opened_at = time.monotonic()  # les premiers messages sont d'anciens etats retenus
        self.quotas: dict = {}
        self.counters: dict = {}  # machine -> (commande, pieces faites)

    def event(self, text: str, kind: str = "info") -> None:
        self.events.appendleft({"t": time.strftime("%H:%M:%S"), "text": text, "kind": kind})

    def put(self, m: str, key: str, value) -> None:
        self.st[m][key] = value
        self.seen[m][key] = time.monotonic()

    def age(self, m: str, key: str) -> float | None:
        t = self.seen[m].get(key)
        return None if t is None else round(time.monotonic() - t, 1)

    def on_message(self, topic: str, raw: bytes) -> None:
        try:
            p = json.loads(raw) if raw else {}
        except ValueError:
            return
        if not isinstance(p, dict):
            return
        parts = topic.split("/")
        now = time.monotonic()
        with self.lock:
            self.msg_count += 1
            self.msg_window.append(now)
            while self.msg_window and now - self.msg_window[0] > 10:
                self.msg_window.popleft()
            self._handle(parts, p)

    def _handle(self, parts: list[str], p: dict) -> None:
        if parts[0] == "usine" and len(parts) == 3 and parts[1] in MACHINES:
            m, kind = parts[1], parts[2]
            if kind in ("vibration", "temperature", "energy"):
                self.put(m, kind, p.get("value"))
            elif kind == "presence":
                self.put(m, "present", bool(p.get("present")))
            elif kind == "production" and p.get("order") is not None:
                order_id, produced = str(p.get("order")), int(p.get("produced") or 0)
                previous = self.counters.get(m)
                if previous and previous[0] == order_id:
                    if produced > previous[1] and order_id == self.order.get("id"):
                        self.order["seen_running"] = True  # on voit la commande avancer
                    produced = max(previous[1], produced)  # un compteur ne recule jamais
                self.counters[m] = (order_id, produced)
                self._check_order_done()
            elif kind == "alive":
                was = self.st[m].get("machine_alive")
                self.put(m, "machine_alive", p.get("alive") is True)
                if was is not None and was != (p.get("alive") is True):
                    self.event(f"Machine {m} {'en ligne' if p.get('alive') else 'hors ligne'}",
                               "ok" if p.get("alive") else "bad")
            return
        if parts[0] != "fog":
            return
        if len(parts) == 3 and parts[1] == "heartbeat" and parts[2] in MACHINES:
            m = parts[2]
            if p.get("alive") is False:
                self.seen[m].pop("heartbeat", None)
                self.event(f"Noeud {m} : message de deces (LWT)", "bad")
            else:
                if self.age(m, "heartbeat") is None or self.age(m, "heartbeat") > ALIVE_WINDOW:
                    self.event(f"Noeud {m} vivant", "ok")
                self.put(m, "heartbeat", True)
        elif len(parts) == 3 and parts[1] in MACHINES and parts[2] == "state":
            m = parts[1]
            old = (self.st[m].get("status"), self.st[m].get("owner"))
            self.put(m, "status", p.get("status"))
            self.put(m, "owner", p.get("owner"))
            if old[0] and old != (p.get("status"), p.get("owner")):
                who = "par son noeud" if p.get("owner") == m else f"adopte par {p.get('owner')}"
                self.event(f"Poste {m} : {p.get('status')} ({who})",
                           "warn" if p.get("status") != "NORMAL" else "ok")
                if (p.get("status") == "PANNE" and old[0] != "PANNE" and self.line.get("leader") == m
                        and time.monotonic() - self.chef_note.get(m, -1e9) > 30):
                    self.chef_note[m] = time.monotonic()
                    self.event(f"Machine {m} en panne : le noeud {m} reste chef "
                               "(l'ordinateur fonctionne toujours, seule la machine est cassee)", "info")
        elif len(parts) == 3 and parts[1] in MACHINES and parts[2] == "actuators":
            self.put(parts[1], "rate", p.get("rate"))
        elif len(parts) == 3 and parts[1] in MACHINES and parts[2] == "alert":
            self.event(f"Alerte poste {parts[1]} : {p.get('type', '?')} (de {p.get('from', '?')})", "warn")
        elif parts[1:] == ["leader"]:
            if not p.get("leader"):
                return  # noeud en train de s'arreter (il ne voit plus personne) : on l'ignore
            previous = self.line.get("leader")
            settling = time.monotonic() - self.opened_at < 8.0
            if previous not in (None, p.get("leader")) and not settling:
                # Vie des noeuds vue par le tableau de bord lui-meme (un noeud qui redemarre
                # ne voit encore personne et annoncerait a tort que les autres sont morts).
                age = self.age(previous, "heartbeat") if previous in MACHINES else None
                if age is None:
                    why = "election"
                elif age > ALIVE_WINDOW:
                    why = f"le noeud {previous} ne repond plus"
                else:
                    why = f"le noeud {p.get('leader')} est revenu : plus petit identifiant vivant"
                self.event(f"Nouveau chef : noeud {p.get('leader')} ({why})", "warn")
            self.line["leader"] = p.get("leader")
            self.line["alive_list"] = p.get("alive")
        elif parts[1:] == ["line", "plan"]:
            self.line["work"] = p.get("work")
            self.line["plan_reason"] = p.get("reason")
        elif parts[1:] == ["line", "order"] and p.get("id"):
            if p.get("id") != self.order.get("id"):
                self.order = {"id": str(p["id"]), "total": int(p.get("total") or 0),
                              "started": time.monotonic(), "finished": None, "seen_running": False}
                self.quotas = {}
                self.event(f"Nouvelle commande {p['id']} : {self.order['total']} pieces", "cmd")
        elif parts[1:] == ["line", "quotas"]:
            if p.get("order") != self.order.get("id") or not isinstance(p.get("quotas"), dict):
                return
            old = self.quotas.get("quotas") or {}
            new = {k: int(v) for k, v in p["quotas"].items()}
            self.quotas = {"quotas": new, "transferred": int(p.get("transferred") or 0),
                           "reason": p.get("reason")}
            done = p.get("produced") or {}
            if old and new != old:
                gains = ", ".join(f"{m} +{new[m] - old.get(m, 0)}" for m in MACHINES
                                  if new.get(m, 0) > old.get(m, 0))
                losses = ", ".join(f"{m} {new[m] - old.get(m, 0)}" for m in MACHINES
                                   if new.get(m, 0) < old.get(m, 0))
                basis = p.get("basis") or {}
                stopped = [m for m in MACHINES if basis.get(m) in ("PANNE", "DEAD", "HORS_LIGNE")]
                if p.get("reason") == "equilibrage":
                    text = f"Equilibrage (une machine a fini en avance) : {gains}, pris a {losses}"
                elif stopped and any(new.get(m, 0) < old.get(m, 0) for m in stopped):
                    who = ", ".join(f"{m} arretee a {done.get(m, '?')} pieces" for m in stopped)
                    text = f"Redistribution ({who}) : {gains}"
                else:
                    text = f"Redistribution (etat des machines change) : {gains}, pris a {losses}"
                self.event(text, "nego")
        elif parts[1:] == ["line", "kpi"]:
            self.line["kpi"] = {k: p.get(k) for k in ("rate", "baseline_rate", "pieces_saved_per_min")}
        elif len(parts) == 3 and parts[1] == "offload":
            if parts[2] == "request":
                self.event(f"{p.get('from')} demande de l'aide : {p.get('pieces')} pieces/min", "nego")
            elif parts[2] == "offer":
                self.event(f"  {p.get('from')} offre {p.get('pieces')} (cout {p.get('cost')})", "nego")
            elif parts[2] == "award":
                aw = p.get("awards") or {}
                parts_txt = ", ".join(f"{k} +{v:g}" for k, v in aw.items()) if isinstance(aw, dict) else aw
                self.event(f"  Chef attribue : {parts_txt or 'rien'}", "nego")
        elif parts[1:] == ["maintenance"]:
            self.event(f"Maintenance : {p}", "warn")

    def produced(self, m: str) -> int:
        c = self.counters.get(m)
        return c[1] if c and c[0] == self.order.get("id") else 0

    def _check_order_done(self) -> None:
        total = self.order.get("total") or 0
        if total and self.order.get("finished") is None:
            if sum(self.produced(m) for m in MACHINES) >= total:
                self.order["finished"] = time.monotonic()
                if not self.order["seen_running"]:  # deja finie avant l'ouverture du tableau
                    self.event(f"Commande {self.order['id']} deja terminee ({total} pieces)", "ok")
                    return
                took = self.order["finished"] - self.order["started"]
                self.event(f"Commande {self.order['id']} terminee : {total} pieces en {took:.0f} s",
                           "ok")

    def order_snapshot(self) -> dict | None:
        if not self.order:
            return None
        total = self.order["total"]
        q = self.quotas.get("quotas") or {}
        if not q:  # avant le premier message du chef : parts egales
            base, extra = divmod(total, len(MACHINES))
            q = {m: base + (1 if i < extra else 0) for i, m in enumerate(MACHINES)}
        produced = {m: self.produced(m) for m in MACHINES}
        end = self.order["finished"] or time.monotonic()
        return {
            "id": self.order["id"],
            "total": total,
            "produced_total": sum(produced.values()),
            "produced": produced,
            "quotas": q,
            "transferred": self.quotas.get("transferred", 0),
            "elapsed": round(end - self.order["started"], 1) if self.order["seen_running"] else None,
            "finished": self.order["finished"] is not None,
        }

    def snapshot(self) -> dict:
        with self.lock:
            machines = {}
            for m in MACHINES:
                s = self.st[m]
                hb = self.age(m, "heartbeat")
                ma = self.age(m, "machine_alive")
                machines[m] = {
                    "node_alive": hb is not None and hb < ALIVE_WINDOW,
                    "heartbeat_age": hb,
                    "machine_alive": bool(s.get("machine_alive")) and ma is not None and ma < ALIVE_WINDOW,
                    "status": s.get("status"),
                    "owner": s.get("owner"),
                    "rate": s.get("rate"),
                    "rate_age": self.age(m, "rate"),
                    "vibration": s.get("vibration"),
                    "temperature": s.get("temperature"),
                    "energy": s.get("energy"),
                    "present": bool(s.get("present")) and (self.age(m, "present") or 99) < 5,
                    "presence_forced": m in self.presence_on,
                }
            return {
                "connected": self.connected,
                "machines": machines,
                "line": self.line,
                "events": list(self.events),
                "msg_per_s": round(len(self.msg_window) / 10.0, 1),
                "msg_total": self.msg_count,
                "order": self.order_snapshot(),
            }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    ap.add_argument("--web-port", type=int, default=int(os.getenv("DASHBOARD_PORT", "8080")))
    ap.add_argument("--bind", default="127.0.0.1", help="0.0.0.0 pour l'ouvrir aux autres PC")
    ap.add_argument("--open", action="store_true", help="ouvre le navigateur au demarrage")
    args = ap.parse_args()

    board = Board()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"dashboard-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    client.reconnect_delay_set(min_delay=1, max_delay=10)

    def on_connect(c, u, flags, rc, props):
        with board.lock:
            board.connected = not rc.is_failure
            board.event(f"Connecte au broker {args.host}:{args.port}", "ok")
        for t in ("fog/#", "usine/+/alive", "usine/+/vibration", "usine/+/temperature",
                  "usine/+/energy", "usine/+/presence", "usine/+/production"):
            c.subscribe(t, qos=0)

    def on_disconnect(c, u, flags, rc, props):
        with board.lock:
            board.connected = False
            board.event("Deconnecte du broker", "bad")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = lambda c, u, msg: board.on_message(msg.topic, msg.payload)
    client.connect_async(args.host, args.port, keepalive=5)
    client.loop_start()

    def send(topic: str, payload: dict) -> None:
        client.publish(topic, json.dumps(payload), qos=1)

    def presence_loop() -> None:  # bail de presence : republie toutes les 2 s, comme inject.py
        while True:
            with board.lock:
                active = list(board.presence_on)
            for m in active:
                send(f"usine/{m}/presence", {"present": True, "ts": time.time()})
            time.sleep(2.0)

    threading.Thread(target=presence_loop, daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/state":
                self._reply(200, json.dumps(board.snapshot()).encode(), "application/json")
            elif self.path in ("/", "/index.html"):
                self._reply(200, HTML_PATH.read_bytes(), "text/html; charset=utf-8")
            else:
                self._reply(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/api/cmd":
                return self._reply(404, b"not found", "text/plain")
            try:
                n = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
                action, m = req.get("action"), req.get("machine")
                if action == "commande":
                    quantity = int(req.get("quantity"))
                    assert 1 <= quantity <= ORDER_MAX
                else:
                    assert action in ACTIONS and m in MACHINES
            except (ValueError, TypeError, AssertionError):
                return self._reply(400, b'{"ok":false}', "application/json")
            if action == "commande":
                order_id = f"CMD-{uuid.uuid4().hex[:6].upper()}"
                with board.lock:
                    board.event(f"Commande : nouvelle commande de {quantity} pieces", "cmd")
                client.publish("fog/line/order",
                               json.dumps({"id": order_id, "total": quantity,
                                           "created_by": "tableau de bord", "ts": time.time()}),
                               qos=1, retain=True)
            elif action == "presence":
                on = bool(req.get("on"))
                with board.lock:
                    (board.presence_on.add if on else board.presence_on.discard)(m)
                    board.event(f"Commande : presence {m} {'ON' if on else 'OFF'}", "cmd")
                send(f"usine/{m}/presence", {"present": on, "ts": time.time()})
            else:
                with board.lock:
                    board.event(f"Commande : {action} {m}", "cmd")
                send(f"usine/{m}/cmd", {"action": action, "ts": time.time()})
            self._reply(200, b'{"ok":true}', "application/json")

    server = ThreadingHTTPServer((args.bind, args.web_port), Handler)
    print(f"Tableau de bord : http://localhost:{args.web_port}  (broker {args.host}:{args.port})")
    print("Ctrl+C pour arreter.")
    if args.open:
        threading.Timer(1.0, webbrowser.open, (f"http://localhost:{args.web_port}",)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with board.lock:
            leftover = list(board.presence_on)
        for m in leftover:
            send(f"usine/{m}/presence", {"present": False, "ts": time.time()})
        time.sleep(0.3)
        client.disconnect()
        client.loop_stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
