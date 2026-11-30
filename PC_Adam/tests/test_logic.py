import random
from collections import deque

from election import alive_nodes, elect_leader, my_stations, station_owner
from offload import allocate_offers, node_margin
from plan import baseline_rate, effective_states, line_plan, pieces_saved_per_min
from predictor import time_to_threshold
from rules import next_state, update_warning

NODES = ["A", "B", "C"]


# ---------- machine à états ----------
def test_state_priority():
    assert next_state(8.0, True, True) == "PANNE"      # la panne prime sur la présence
    assert next_state(3.0, True, False) == "RALENTI"   # la présence prime sur l'alerte
    assert next_state(4.5, False, True) == "ATTENTION"
    assert next_state(2.1, False, False) == "NORMAL"


def test_warning_hysteresis():
    assert update_warning(55.0, False) is True    # entrée sous 60 s
    assert update_warning(87.0, False) is False   # 87 s : pas d'alerte si on n'y est pas
    assert update_warning(87.0, True) is True     # ... mais on y reste si on y est déjà
    assert update_warning(130.0, True) is False   # sortie au-delà de 120 s
    assert update_warning(None, True) is False    # tendance stable : fin d'alerte


def _simulate_drift(seconds=220, seed=1):
    """Poste B qui dérive. La charge assignée dépend de l'état (boucle de rétroaction)."""
    random.seed(seed)
    vib, window, warning, work_b = 2.0, deque(maxlen=30), False, 40.0
    history = []
    for t in range(seconds):
        vib += 0.05 * work_b / 40.0
        window.append((t, vib + random.uniform(-0.05, 0.05)))
        warning = update_warning(time_to_threshold(list(window), 7.0), warning)
        state = next_state(vib, False, warning)
        _, work = line_plan(120, {"A": "NORMAL", "B": state, "C": "NORMAL"})
        work_b = work["B"]
        history.append(state)
    return history


def test_no_flapping_and_time_gained():
    history = _simulate_drift()
    changes = [(a, b) for a, b in zip(history, history[1:]) if a != b]
    assert changes == [("NORMAL", "ATTENTION"), ("ATTENTION", "PANNE")]
    # sans réduction de charge la panne arriverait vers t = 100 s
    assert history.index("PANNE") > 120


# ---------- prédiction ----------
def test_prediction_time_to_critical():
    samples = [(i, 2 + 0.05 * i) for i in range(20)]
    assert round(time_to_threshold(samples, 7.0)) == 81


def test_prediction_ignores_flat_and_short_series():
    assert time_to_threshold([(i, 2.0) for i in range(20)], 7.0) is None
    assert time_to_threshold([(0, 2.0), (1, 3.0)], 7.0) is None


# ---------- plan de ligne ----------
def test_plan_nominal():
    rate, work = line_plan(120, {"A": "NORMAL", "B": "NORMAL", "C": "NORMAL"})
    assert rate == 120.0 and work == {"A": 40.0, "B": 40.0, "C": 40.0}


def test_operator_near_B_keeps_full_throughput():
    states = {"A": "NORMAL", "B": "RALENTI", "C": "NORMAL"}
    rate, work = line_plan(120, states)
    assert rate == 120.0
    assert work["B"] == 14.6 and work["A"] == work["C"] == 52.7
    assert baseline_rate(120, states) == 95.0


def test_B_attention():
    rate, work = line_plan(120, {"A": "NORMAL", "B": "ATTENTION", "C": "NORMAL"})
    assert rate == 120.0 and work == {"A": 48.0, "B": 24.0, "C": 48.0}


def test_graceful_degradation_on_failure():
    rate, work = line_plan(120, {"A": "NORMAL", "B": "PANNE", "C": "NORMAL"})
    assert rate == 108.0 and work == {"A": 54.0, "B": 0.0, "C": 54.0}


def test_all_down_gives_zero():
    rate, work = line_plan(40, {"A": "PANNE", "B": "DEAD", "C": "PANNE"})
    assert rate == 0.0 and set(work.values()) == {0.0}


def test_pieces_saved():
    normal = {"A": "NORMAL", "B": "NORMAL", "C": "NORMAL"}
    assert pieces_saved_per_min(120, normal) == 0.0
    assert pieces_saved_per_min(120, {**normal, "B": "RALENTI"}) == 25.0
    assert pieces_saved_per_min(120, {**normal, "B": "ATTENTION"}) == 13.0
    assert pieces_saved_per_min(120, {**normal, "B": "PANNE"}) == 28.0


# ---------- états périmés (retained d'un nœud mort) ----------
def test_effective_states_depend_on_owner_liveness_not_state_timestamp():
    reported = {
        "A": {"status": "NORMAL", "owner": "A", "ts": -300.0},
        "B": {"status": "RALENTI", "owner": "B", "ts": 300.0},
    }
    eff = effective_states(reported, NODES, alive={"A", "B"})
    assert eff == {"A": "NORMAL", "B": "RALENTI", "C": "DEAD"}
    assert effective_states(reported, NODES, alive={"B"}) == {
        "A": "DEAD",
        "B": "RALENTI",
        "C": "DEAD",
    }


# ---------- élection et adoption ----------
def test_leader_is_lowest_alive_id():
    assert elect_leader({"B", "C"}) == "B"
    assert elect_leader({"A", "B", "C"}) == "A"


def test_alive_nodes_timeout():
    last_seen = {"A": 100.0, "C": 115.0}
    assert alive_nodes(last_seen, now=120.0, me="B") == {"B", "C"}  # A : 20 s de silence


def test_station_owner_normal_and_adoption():
    assert station_owner("A", NODES, {"A", "B", "C"}) == "A"
    assert station_owner("A", NODES, {"B", "C"}) == "B"       # A mort : B adopte
    assert station_owner("C", NODES, {"A", "B"}) == "A"       # anneau : C -> A
    assert station_owner("A", NODES, {"C"}) == "C"
    assert station_owner("A", NODES, set()) is None


def test_my_stations():
    assert my_stations("B", NODES, {"A", "B", "C"}) == ["B"]
    assert my_stations("B", NODES, {"B", "C"}) == ["A", "B"]
    assert my_stations("C", NODES, {"B", "C"}) == ["C"]
    assert my_stations("C", NODES, {"C"}) == ["A", "B", "C"]


def test_every_station_has_exactly_one_owner():
    for alive in ({"A", "B", "C"}, {"B", "C"}, {"A", "C"}, {"C"}):
        owners = [s for n in alive for s in my_stations(n, NODES, alive)]
        assert sorted(owners) == NODES


def test_node_margin_uses_capacity_temperature_and_private_wear():
    normal_spare, cool_cost = node_margin("NORMAL", 20.0, 0.0)
    hot_spare, hot_cost = node_margin("NORMAL", 60.0, 0.0)
    worn_spare, worn_cost = node_margin("NORMAL", 20.0, 3.0)

    assert normal_spare == 14.0
    assert node_margin("NORMAL", 55.0, 0.0)[0] == 14.0
    assert hot_spare == 11.2
    assert worn_spare == normal_spare
    assert hot_cost > cool_cost
    assert worn_cost > cool_cost
    assert node_margin("RALENTI", 20.0, 0.0)[0] == 0.0


def test_allocate_offers_uses_oldest_request_and_never_double_books_supplier():
    requests = [
        {"id": "C-1", "from": "C", "pieces": 20.0, "ts": 2.0},
        {"id": "B-1", "from": "B", "pieces": 25.0, "ts": 1.0},
    ]
    offers = [
        {"req": "B-1", "from": "A", "pieces": 14.0, "cost": 2.0},
        {"req": "C-1", "from": "A", "pieces": 14.0, "cost": 1.0},
    ]

    awards = allocate_offers(requests, offers)

    assert awards == {"B-1": {"A": 14.0}, "C-1": {}}


def test_allocate_offers_prefers_cheapest_supplier_then_partially_covers():
    requests = [{"id": "B-1", "from": "B", "pieces": 25.0, "ts": 1.0}]
    offers = [
        {"req": "B-1", "from": "A", "pieces": 14.0, "cost": 4.0},
        {"req": "B-1", "from": "C", "pieces": 14.0, "cost": 1.0},
        {"req": "B-1", "from": "D", "pieces": 0.0, "cost": 0.5},
    ]

    awards = allocate_offers(requests, offers)

    assert awards == {"B-1": {"C": 14.0, "A": 11.0}}
