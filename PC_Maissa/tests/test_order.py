"""Ordre de fabrication : compteurs de pièces, quotas et redistribution du reste."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "fog-node"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "machine-sim"))

from bus import InMemoryBus  # noqa: E402
from codec import Codec, encode_payload  # noqa: E402
from model import MachineModel  # noqa: E402
from node import FakeClock, NodeCore, PeerHeartbeat, PeerLeft, SensorReading  # noqa: E402
from order import (  # noqa: E402
    assign_quotas,
    even_quotas,
    quota_weights,
    remaining_by_machine,
    split_integer,
    transferred_pieces,
)


# ----- Fonctions pures -------------------------------------------------------------------

def test_split_integer_is_exact_and_deterministic():
    assert split_integer(100, {"A": 1, "B": 1, "C": 1}) == {"A": 34, "B": 33, "C": 33}
    assert split_integer(7, {"A": 54, "B": 0, "C": 54}) == {"A": 4, "B": 0, "C": 3}
    assert split_integer(10, {"A": 0, "B": 0}) == {"A": 0, "B": 0}
    assert sum(split_integer(301, {"A": 52.7, "B": 14.6, "C": 52.7}).values()) == 301


def test_panne_at_half_order_gives_remaining_to_the_two_others():
    # Exemple de l'énoncé : 40 pièces chacune, B tombe en panne après 20 pièces.
    produced = {"A": 20, "B": 20, "C": 20}
    weights = quota_weights({"A": "NORMAL", "B": "PANNE", "C": "NORMAL"})
    quotas = assign_quotas(120, produced, weights)
    assert quotas == {"A": 50, "B": 20, "C": 50}
    assert remaining_by_machine(quotas, produced) == {"A": 30, "B": 0, "C": 30}
    assert transferred_pieces({"A": 40, "B": 40, "C": 40}, quotas) == 20


def test_slow_machine_gets_a_smaller_share_and_offline_machine_none():
    weights = quota_weights({"A": "NORMAL", "B": "RALENTI", "C": "HORS_LIGNE"})
    assert weights["C"] == 0.0 and weights["A"] > weights["B"] > 0.0
    quotas = assign_quotas(300, {}, weights)
    assert sum(quotas.values()) == 300 and quotas["C"] == 0


def test_even_quotas_and_no_worker_keeps_remaining_unassigned():
    assert even_quotas(300, "ABC") == {"A": 100, "B": 100, "C": 100}
    weights = quota_weights({"A": "PANNE", "B": "PANNE", "C": "DEAD"})
    assert assign_quotas(300, {"A": 5, "B": 6, "C": 7}, weights) == {"A": 5, "B": 6, "C": 7}


# ----- Machine simulée -------------------------------------------------------------------

def test_machine_counts_pieces_and_stops_at_its_quota():
    clock = FakeClock(0.0)
    machine = MachineModel("A", clock)
    machine.on_order("CMD-1")
    machine.on_actuator({"rate": 40.0, "order": "CMD-1", "limit": 10})
    for _ in range(30):  # 30 s à 40 pièces/min = 20 pièces, mais quota de 10
        clock.advance(1.0)
        readings = machine.step()
        machine.on_actuator({"rate": 40.0, "order": "CMD-1", "limit": 10})
    assert machine.produced == 10 and readings.produced == 10
    assert machine.finished and machine.work_rate == 0.0

    machine.on_actuator({"rate": 40.0, "order": "CMD-1", "limit": 13})  # quota augmenté
    for _ in range(6):
        clock.advance(1.0)
        machine.step()
    assert machine.produced == 13


def test_machine_one_piece_every_1_5_s_at_40_per_min_and_none_in_panne():
    clock = FakeClock(0.0)
    machine = MachineModel("B", clock)
    machine.on_order("CMD-1")
    machine.on_actuator({"rate": 40.0, "order": "CMD-1", "limit": 100})
    for _ in range(60):
        clock.advance(1.0)
        machine.step()
        machine.on_actuator({"rate": 40.0, "order": "CMD-1", "limit": 100})
    assert machine.produced == 40
    machine.on_cmd("panne")
    for _ in range(10):
        clock.advance(1.0)
        machine.step()
    assert machine.produced == 40


def test_machine_new_order_resets_counter_and_restart_restores_it():
    clock = FakeClock(0.0)
    machine = MachineModel("C", clock)
    machine.restore_counter("CMD-1", 17)  # dernier compteur retenu sur le broker
    machine.on_order("CMD-1")
    assert machine.produced == 17
    machine.on_actuator({"rate": 40.0, "order": "OLD", "limit": 3})
    assert machine.limit is None  # quota d'une autre commande ignoré
    machine.on_order("CMD-2")
    assert machine.produced == 0


def test_actuator_payload_carries_order_and_limit():
    raw = encode_payload(
        "fog/B/actuators",
        {"target": 54.0, "order": "CMD-1", "limit": 50, "ts": 1.0},
    )
    decoded = Codec().decode("fog/B/actuators", raw)
    assert decoded.payload == {"rate": 54.0, "order": "CMD-1", "limit": 50}
    plain = encode_payload("fog/B/actuators", {"target": 15.0, "order": None, "ts": 1.0})
    assert plain == b'{"rate":15.0,"ts":1.0}'


# ----- Noeuds Fog ------------------------------------------------------------------------

def _cluster(*, collaboration=True, per_machine=40):
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    nodes = {
        n: NodeCore(n, bus, clock, collaboration=collaboration, order_per_machine=per_machine)
        for n in "ABC"
    }
    for n, node in nodes.items():
        for peer in "ABC":
            if peer != n:
                node.handle_event(PeerHeartbeat(peer, 0.0))
    for node in nodes.values():
        node.tick()
    return clock, bus, nodes


def _produce(bus, order_id, counts):
    for station, produced in counts.items():
        bus.publish(
            f"usine/{station}/production",
            {"id": station, "order": order_id, "produced": produced},
            retain=True,
            source=station,
        )


def _sensor(nodes, station, vibration):
    for node in nodes.values():
        node.handle_event(SensorReading(station, station, "vibration", vibration, 0.0))


def test_leader_creates_one_order_with_even_quotas():
    _clock, bus, nodes = _cluster()
    order = bus.retained_message("fog/line/order")
    assert order["total"] == 120 and order["created_by"] == "A"
    assert bus.message_count("fog/line/order") == 1
    assert all(node.order["id"] == order["id"] for node in nodes.values())
    assert bus.retained_message("fog/line/quotas")["quotas"] == {"A": 40, "B": 40, "C": 40}
    actuator = bus.last_message("fog/B/actuators")
    assert actuator["order"] == order["id"] and actuator["limit"] == 40


def test_panne_redistributes_remaining_pieces_and_repair_takes_a_share_back():
    _clock, bus, nodes = _cluster()
    order_id = nodes["A"].order["id"]
    _produce(bus, order_id, {"A": 20, "B": 20, "C": 20})

    _sensor(nodes, "B", 8.0)  # panne de B après 20 pièces
    quotas = bus.retained_message("fog/line/quotas")
    assert quotas["quotas"] == {"A": 50, "B": 20, "C": 50}
    assert quotas["reason"] == "redistribution" and quotas["moved"] == 20
    assert quotas["transferred"] == 20
    assert all(node.quota_for("C") == 50 for node in nodes.values())
    assert bus.last_message("fog/B/actuators")["target"] == 0.0

    _produce(bus, order_id, {"A": 35, "C": 35})
    _sensor(nodes, "B", 2.0)  # réparation : B reprend une part du reste
    quotas = bus.retained_message("fog/line/quotas")["quotas"]
    assert sum(quotas.values()) == 120
    assert quotas["B"] > 20 and quotas["A"] < 50 and quotas["C"] < 50
    assert bus.last_message("fog/B/actuators")["limit"] == quotas["B"]
    # Rendre des pièces à B réparée n'est pas « sauver » des pièces : le total reste 20.
    assert bus.retained_message("fog/line/quotas")["transferred"] == 20


def test_machine_that_reached_its_quota_gets_rate_zero():
    _clock, bus, nodes = _cluster()
    _produce(bus, nodes["A"].order["id"], {"C": 40})
    assert nodes["C"].applied_assignments["C"] == 0.0
    assert bus.last_message("fog/C/actuators")["target"] == 0.0


def test_finished_machine_takes_work_from_a_late_one_after_3_s():
    clock, bus, nodes = _cluster()
    order_id = nodes["A"].order["id"]
    _produce(bus, order_id, {"A": 40, "B": 30, "C": 20})
    clock.advance(3.0)
    nodes["A"].tick()
    quotas = bus.retained_message("fog/line/quotas")
    assert quotas["reason"] == "equilibrage"
    assert sum(quotas["quotas"].values()) == 120 and quotas["quotas"]["A"] > 40


def test_collaboration_off_keeps_fixed_share_and_loses_the_rest():
    _clock, bus, nodes = _cluster(collaboration=False)
    order_id = nodes["A"].order["id"]
    _produce(bus, order_id, {"A": 20, "B": 20, "C": 20})
    _sensor(nodes, "B", 8.0)
    assert bus.retained_message("fog/line/quotas") is None
    assert nodes["A"].quota_for("A") == 40 and nodes["C"].quota_for("C") == 40


def test_dead_node_with_running_machine_keeps_its_pieces():
    clock, bus, nodes = _cluster()
    before = bus.message_count("fog/line/quotas")
    for n in "AB":
        nodes[n].handle_event(PeerLeft("C", 0.0))
    clock.advance(7.0)
    for n in "AB":
        nodes[n].tick()
    assert bus.message_count("fog/line/quotas") == before
    assert nodes["B"].quota_for("C") == 40


def test_offline_machine_is_redistributed_and_new_leader_keeps_quotas():
    clock, bus, nodes = _cluster()
    order_id = nodes["A"].order["id"]
    _produce(bus, order_id, {"A": 10, "B": 10, "C": 10})
    bus.publish("usine/C/alive", {"id": "C", "alive": False}, retain=True, source="C")
    assert bus.retained_message("fog/line/quotas")["quotas"] == {"A": 55, "B": 55, "C": 10}

    count = bus.message_count("fog/line/quotas")
    for n in "BC":
        nodes[n].handle_event(PeerLeft("A", 0.0))
    clock.advance(1.0)
    for n in "BC":
        nodes[n].tick()
    assert nodes["B"].leader == "B"
    assert bus.message_count("fog/line/quotas") == count  # même état : pas de recalcul
    assert nodes["B"].quota_for("A") == 55


def test_new_order_from_dashboard_resets_counters():
    _clock, bus, nodes = _cluster()
    _produce(bus, nodes["A"].order["id"], {"A": 40, "B": 40, "C": 40})
    bus.publish("fog/line/order", {"id": "CMD-NEW", "total": 300}, retain=True)
    assert all(node.order["id"] == "CMD-NEW" for node in nodes.values())
    assert nodes["B"].produced_counts() == {"A": 0, "B": 0, "C": 0}
    assert bus.retained_message("fog/line/quotas")["quotas"] == {"A": 100, "B": 100, "C": 100}
    assert bus.last_message("fog/A/actuators")["target"] > 0.0
