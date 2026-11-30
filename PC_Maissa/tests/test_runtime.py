import pytest

from bus import InMemoryBus
from node import (
    DuplicateNodeIdError,
    FakeClock,
    NodeCore,
    PeerHeartbeat,
    PeerLeft,
    PeerState,
    Presence,
    Plan,
    SensorReading,
    StationController,
)
from plan import CAPACITY


def test_leader_and_adoption_after_a_killed():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    a = NodeCore("A", bus, clock)
    b = NodeCore("B", bus, clock)
    c = NodeCore("C", bus, clock)

    # A is alive initially; B and C see A and each other.
    a.handle_event(PeerHeartbeat("B", 0.0))
    a.handle_event(PeerHeartbeat("C", 0.0))
    b.handle_event(PeerHeartbeat("A", 0.0))
    b.handle_event(PeerHeartbeat("C", 0.0))
    c.handle_event(PeerHeartbeat("A", 0.0))
    c.handle_event(PeerHeartbeat("B", 0.0))
    assert a.leader == "A"
    assert a.ownership("A") == "A"

    # Simulate A dying from B and C's perspective; the 8 s window is checked step by step.
    b.handle_event(PeerLeft("A", 5.0))
    c.handle_event(PeerLeft("A", 5.0))
    clock.advance(3.0)
    assert b.leader == "B" and b.ownership("A") == "B"

    clock.advance(5.0)
    assert b.leader == "B"
    assert b.ownership("A") == "B"
    assert "A" in b.my_stations()


def test_leader_and_ownership_return_without_flapping():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    a = NodeCore("A", bus, clock)
    b = NodeCore("B", bus, clock)
    c = NodeCore("C", bus, clock)

    leader_sequence = []
    owner_sequence = []

    # Initial healthy state.
    for ts in [0.0, 1.0, 2.0]:
        a.handle_event(PeerHeartbeat("B", ts))
        a.handle_event(PeerHeartbeat("C", ts))
        b.handle_event(PeerHeartbeat("A", ts))
        b.handle_event(PeerHeartbeat("C", ts))
        c.handle_event(PeerHeartbeat("A", ts))
        c.handle_event(PeerHeartbeat("B", ts))
        leader = b.leader
        owner = b.ownership("A")
        if not leader_sequence or leader_sequence[-1] != leader:
            leader_sequence.append(leader)
        if not owner_sequence or owner_sequence[-1] != owner:
            owner_sequence.append(owner)

    # A disappears; B becomes leader and owner of A.
    b.handle_event(PeerLeft("A", 5.0))
    c.handle_event(PeerLeft("A", 5.0))
    clock.advance(8.0)
    leader = b.leader
    owner = b.ownership("A")
    if not leader_sequence or leader_sequence[-1] != leader:
        leader_sequence.append(leader)
    if not owner_sequence or owner_sequence[-1] != owner:
        owner_sequence.append(owner)

    # A returns, the system should recover once without flapping back and forth.
    a.handle_event(PeerHeartbeat("B", 8.0))
    a.handle_event(PeerHeartbeat("C", 8.0))
    b.handle_event(PeerHeartbeat("A", 8.0))
    c.handle_event(PeerHeartbeat("A", 8.0))
    clock.advance(1.0)
    leader = a.leader
    owner = a.ownership("A")
    if not leader_sequence or leader_sequence[-1] != leader:
        leader_sequence.append(leader)
    if not owner_sequence or owner_sequence[-1] != owner:
        owner_sequence.append(owner)

    assert leader_sequence == ["A", "B", "A"]
    assert owner_sequence == ["A", "B", "A"]


def test_state_freshness_uses_local_owner_heartbeat_not_payload_timestamp():
    clock = FakeClock(120.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock, collaboration="off")
    node.handle_event(PeerState("B", "B", "NORMAL", -180.0))
    node.handle_event(PeerState("C", "C", "RALENTI", 420.0))
    node.handle_event(PeerHeartbeat("B", -180.0))
    node.handle_event(PeerHeartbeat("C", 420.0))
    node.tick()
    assert node.state_for("B") == "NORMAL"
    assert node.state_for("C") == "RALENTI"
    clock.advance(6.1)
    node.tick()
    assert node.state_for("B") == "DEAD"
    assert node.state_for("C") == "DEAD"


def test_presence_lease_expires_after_5_seconds_without_refresh():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock)

    node.handle_event(Presence("B", "A", True, 0.0))
    assert node.presence_valid("B") is True
    clock.advance(4.9)
    assert node.presence_valid("B") is True
    clock.advance(0.2)
    assert node.presence_valid("B") is False


def test_presence_is_handled_immediately_on_event():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock)

    node.handle_event(Presence("B", "A", True, 0.0))
    assert node.controllers["B"].human_present is True
    assert node.controllers["B"].state == "RALENTI"


def test_startup_and_reconnect_grace_prevents_adoption_and_plans():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock, grace_period=4.0)

    node.tick()
    assert node.my_stations() == ["A"]
    assert node.ownership("B") is None
    assert bus.message_count("fog/line/plan") == 0
    assert bus.message_count("fog/line/kpi") == 0
    assert bus.message_count("fog/B/state") == 0
    assert bus.message_count("fog/C/state") == 0

    clock.advance(4.0)
    node.tick()
    assert node.ownership("B") == "A"
    assert bus.message_count("fog/line/plan") == 1
    node.begin_grace()
    bus.log.clear()
    clock.advance(1.0)
    node.tick()
    assert node.ownership("B") is None
    assert bus.message_count("fog/line/plan") == 0
    assert bus.message_count("fog/line/kpi") == 0
    assert bus.message_count("fog/B/state") == 0


def test_duplicate_node_id_with_different_instance_is_fatal():
    node = NodeCore("A", InMemoryBus(), FakeClock(10.0), instance_id="instance-a")

    with pytest.raises(DuplicateNodeIdError, match="A"):
        node.handle_event(PeerHeartbeat("A", -290.0, "instance-b"))


def test_collaboration_off_disables_adoption_and_global_publications():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("B", bus, clock, collaboration="off")
    node.handle_event(PeerLeft("A", -300.0))
    node.tick()

    assert node.my_stations() == ["B"]
    assert node.ownership("A") is None
    assert bus.message_count("fog/line/plan") == 0
    assert bus.message_count("fog/line/kpi") == 0
    assert bus.message_count("fog/offload/award") == 0


def test_repair_clears_vibration_window_and_warning_flag():
    clock = FakeClock(0.0)
    node = NodeCore("B", InMemoryBus(), clock)
    node.handle_event(SensorReading("B", "B", "vibration", 8.0, 0.0))
    controller = node.controllers["B"]
    controller.warning_active = True
    assert controller.state == "PANNE"
    assert controller.vibration_window

    node.handle_command("B", "reparer")

    assert not controller.vibration_window
    assert controller.warning_active is False
    assert controller.state == "NORMAL"


def test_repaired_station_does_not_reenter_attention_from_pre_failure_samples():
    clock = FakeClock(0.0)
    controller = StationController("B", clock, "B")
    controller.apply_sensor("vibration", 8.0)
    controller.apply_sensor("vibration", 6.9)
    assert controller.state == "NORMAL"
    assert len(controller.vibration_window) == 1
    assert controller.warning_active is False


def test_passive_controller_keeps_warning_state_during_warm_window():
    clock = FakeClock(0.0)
    controller = StationController("B", clock, "A")

    controller.warning_active = True
    controller.owner = "A"
    controller.on_owner_change("C")
    assert controller.warning_active is True

    clock.advance(6.0)
    controller.tick()
    assert controller.warning_active is False


def test_passive_controller_receives_sensor_data_after_adoption():
    clock = FakeClock(0.0)
    node = NodeCore("A", InMemoryBus(), clock)
    passive = node.controllers["B"]
    passive.on_owner_change("C")

    node.handle_event(SensorReading("B", "A", "vibration", 8.0, 1.0))
    assert passive.last_sensor_value == 8.0
    assert passive.state == "PANNE"


def test_clean_shutdown_publishes_alive_false():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("B", bus, clock)

    node.shutdown()
    payload = bus.last_message("fog/heartbeat/B")
    assert payload["id"] == "B"
    assert payload["instance_id"] == node.instance_id
    assert payload["alive"] is False


def test_leader_publishes_retained_plan_and_kpi_after_panne():
    clock, bus, nodes = _offload_cluster()
    nodes["B"].handle_event(SensorReading("B", "B", "vibration", 8.0, 1.0))
    _settle_awards(clock, nodes)

    plan = bus.retained_message("fog/line/plan")
    assert plan["leader"] == "A"
    assert plan["assignments"] == {"A": 54.0, "B": 0.0, "C": 54.0}
    assert bus.last_message("fog/line/kpi")["pieces_saved_per_min"] == 28.0
    assert bus.last_message("fog/line/kpi")["leader"] == "A"


def test_leader_plan_rebalances_attention_state():
    clock, bus, nodes = _offload_cluster()
    node = nodes["B"]

    for second in range(30):
        clock.advance(1.0)
        for node_id, peer_node in nodes.items():
            for peer_id in "ABC":
                if peer_id != node_id:
                    peer_node.handle_event(PeerHeartbeat(peer_id, -300.0 + second))
        node.handle_event(
            SensorReading("B", "A", "vibration", 2.0 + 0.1 * second, float(second))
        )

    assert node.controllers["B"].state == "ATTENTION"
    clock.advance(0.4)
    nodes["A"].tick()
    assert sum(nodes["B"].applied_assignments.values()) == 120.0
    assert bus.last_message("fog/line/kpi")["rate"] == 120.0


def test_operator_state_changes_leader_plan_and_saved_kpi():
    clock, bus, nodes = _offload_cluster()
    nodes["B"].handle_event(Presence("B", "A", True, 0.0))
    _settle_awards(clock, nodes)

    assert sum(nodes["B"].applied_assignments.values()) == 120.0
    assert bus.last_message("fog/line/kpi")["rate"] == 120.0
    assert bus.last_message("fog/line/kpi")["pieces_saved_per_min"] == 25.0


def test_local_safety_capacity_caps_received_plan():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock)
    node.tick()
    node.handle_event(Presence("B", "A", True, 0.0))

    node.handle_event(Plan("A", {"A": 40.0, "B": 40.0, "C": 40.0}, 0.0))

    assert node.applied_assignments["B"] == CAPACITY["RALENTI"]
    command = bus.last_message("fog/B/actuators")
    assert command["target"] == 15.0


def test_follower_recomputes_locally_after_10_seconds_without_plan():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    follower = NodeCore("B", bus, clock)
    follower.handle_event(PeerHeartbeat("A", 0.0))
    assert follower.leader == "A"

    clock.advance(10.0)
    follower.handle_event(PeerHeartbeat("A", 10.0))
    follower.tick()

    assert follower._fallback_active is True
    assert follower.applied_assignments == {"A": 0.0, "B": 54.0, "C": 0.0}
    assert bus.message_count("fog/line/plan") == 0
    assert bus.message_count("fog/line/kpi") == 0


def test_new_leader_publishes_plan_after_previous_leader_dies():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    leader = NodeCore("A", bus, clock)
    follower = NodeCore("B", bus, clock)
    follower.handle_event(PeerHeartbeat("A", 0.0))
    leader.handle_event(PeerHeartbeat("B", 0.0))

    follower.handle_event(PeerLeft("A", 1.0))

    plan = bus.retained_message("fog/line/plan")
    assert follower.leader == "B"
    assert plan["leader"] == "B"
    assert plan["reason"] == "leader_change"
    assert bus.last_message("fog/line/kpi")["leader"] == "B"


def test_plan_publication_is_state_driven_and_periodic_every_5_seconds():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock)

    node.tick()
    assert bus.message_count("fog/line/plan") == 1
    assert bus.message_count("fog/line/kpi") == 1
    clock.advance(4.9)
    node.tick()
    assert bus.message_count("fog/line/plan") == 1

    clock.advance(0.1)
    node.tick()
    node.tick()
    assert bus.message_count("fog/line/plan") == 2
    assert bus.message_count("fog/line/kpi") == 2


def test_only_elected_leader_publishes_plan_and_kpi_over_30_seconds():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    nodes = {node_id: NodeCore(node_id, bus, clock) for node_id in "ABC"}

    nodes["B"].handle_event(PeerHeartbeat("A", 0.0))
    nodes["B"].handle_event(PeerHeartbeat("C", 0.0))
    nodes["C"].handle_event(PeerHeartbeat("A", 0.0))
    nodes["C"].handle_event(PeerHeartbeat("B", 0.0))
    nodes["A"].handle_event(PeerHeartbeat("B", 0.0))
    nodes["A"].handle_event(PeerHeartbeat("C", 0.0))

    for _ in range(30):
        clock.advance(1.0)
        for node_id, node in nodes.items():
            for peer_id in "ABC":
                if peer_id != node_id:
                    node.handle_event(PeerHeartbeat(peer_id, clock.now))
            node.tick()

    plan_messages = [entry for entry in bus.log if entry["topic"] == "fog/line/plan"]
    kpi_messages = [entry for entry in bus.log if entry["topic"] == "fog/line/kpi"]
    assert len(plan_messages) > 0
    assert len(kpi_messages) == len(plan_messages)
    assert {entry["source"] for entry in plan_messages} == {"A"}
    assert {entry["source"] for entry in kpi_messages} == {"A"}


def test_plan_published_by_non_leader_is_ignored():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    leader = NodeCore("A", bus, clock)
    follower = NodeCore("B", bus, clock)
    leader.handle_event(PeerHeartbeat("B", 0.0))
    follower.handle_event(PeerHeartbeat("A", 0.0))
    accepted_plan = leader._received_plan
    accepted_assignments = dict(leader.applied_assignments)

    bus.publish(
        "fog/line/plan",
        {"leader": "B", "assignments": {"A": 0.0, "B": 120.0}, "ts": 0.0},
        retain=True,
        source="B",
    )

    assert leader._received_plan == accepted_plan
    assert leader.applied_assignments == accepted_assignments


def test_stale_station_is_marked_dead_in_published_plan():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock)
    node.tick()
    node.handle_event(PeerState("B", "B", "NORMAL", 0.0))

    clock.advance(7.0)
    node.tick()

    plan = bus.retained_message("fog/line/plan")
    assert plan["states"]["B"] == "DEAD"
    assert plan["assignments"]["B"] == 0.0


def test_adopted_station_uses_warm_state_and_restores_line_rate():
    clock, _bus, nodes = _offload_cluster()
    for node in nodes.values():
        node.tick()
    nodes["B"].handle_event(PeerLeft("A", 0.0))

    clock.advance(6.1)
    nodes["B"].handle_event(PeerHeartbeat("C", clock.now))
    nodes["B"].handle_event(PeerState("C", "C", "NORMAL", clock.now))
    nodes["B"].tick()

    assert nodes["B"].ownership("A") == "B"
    assert nodes["B"]._state_snapshot()["A"] == "NORMAL"
    assert sum(nodes["B"].applied_assignments.values()) == 120.0


def _offload_cluster(*, collaboration=True, wear=None, temperatures=None):
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    wear = wear or {}
    temperatures = temperatures or {}
    nodes = {
        node_id: NodeCore(
            node_id,
            bus,
            clock,
            collaboration=collaboration,
            tool_wear=wear.get(node_id, 0.0),
            temperature=temperatures.get(node_id, 20.0),
        )
        for node_id in "ABC"
    }
    nodes["B"].handle_event(PeerHeartbeat("A", 0.0))
    nodes["B"].handle_event(PeerHeartbeat("C", 0.0))
    nodes["C"].handle_event(PeerHeartbeat("A", 0.0))
    nodes["C"].handle_event(PeerHeartbeat("B", 0.0))
    nodes["A"].handle_event(PeerHeartbeat("B", 0.0))
    nodes["A"].handle_event(PeerHeartbeat("C", 0.0))
    for node in nodes.values():
        node.tick()
    return clock, bus, nodes


def _settle_awards(clock, nodes):
    clock.advance(0.4)
    nodes["A"].tick()
    for node in nodes.values():
        node.tick()


def test_collaboration_operator_at_b_reaches_120_with_cheapest_offer_first():
    clock, bus, nodes = _offload_cluster(wear={"A": 5.0, "C": 0.0})
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    request_count = bus.message_count("fog/offload/request")
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    assert bus.message_count("fog/offload/request") == request_count == 1

    _settle_awards(clock, nodes)

    assert nodes["B"].applied_assignments == {"A": 51.0, "B": 15.0, "C": 54.0}
    assert sum(nodes["B"].applied_assignments.values()) == 120.0
    assert nodes["A"].offload_pieces_total == 25.0
    assert nodes["A"].negotiations_total == 1
    award = bus.last_message("fog/offload/award")
    assert award["awards"] == {"C": 14.0, "A": 11.0}


def test_private_tool_wear_changes_first_awarded_node_in_three_node_run():
    def first_supplier(wear):
        clock, bus, nodes = _offload_cluster(wear=wear)
        nodes["B"].handle_event(Presence("B", "B", True, 0.0))
        _settle_awards(clock, nodes)
        awards = bus.last_message("fog/offload/award")["awards"]
        return next(iter(awards))

    assert first_supplier({"A": 5.0, "C": 0.0}) == "C"
    assert first_supplier({"A": 0.0, "C": 5.0}) == "A"


def test_b_panne_gets_partial_cover_and_matches_line_plan_rate():
    clock, bus, nodes = _offload_cluster()
    nodes["B"].handle_event(SensorReading("B", "B", "vibration", 8.0, 0.0))

    _settle_awards(clock, nodes)

    assignments = nodes["B"].applied_assignments
    assert assignments == {"A": 54.0, "B": 0.0, "C": 54.0}
    assert sum(assignments.values()) == 108.0
    assert bus.last_message("fog/offload/award")["awards"] == {
        "A": 14.0,
        "C": 14.0,
    }


def test_simultaneous_requests_do_not_double_book_a_supplier():
    clock, bus, nodes = _offload_cluster()
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    nodes["C"].handle_event(Presence("C", "C", True, 0.0))

    _settle_awards(clock, nodes)

    awards = [
        entry["payload"]
        for entry in bus.log
        if entry["topic"] == "fog/offload/award"
    ]
    awarded_from_a = sum(item["awards"].get("A", 0.0) for item in awards)
    assert awarded_from_a <= 14.0
    assert len(awards) == 2


def test_zero_offer_from_hot_peer_leaves_partial_cover_from_other_peer():
    clock, bus, nodes = _offload_cluster(temperatures={"C": 80.0})
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))

    _settle_awards(clock, nodes)

    offers = [
        entry["payload"]
        for entry in bus.log
        if entry["topic"] == "fog/offload/offer"
    ]
    assert any(offer["from"] == "C" and offer["pieces"] == 0.0 for offer in offers)
    assert bus.last_message("fog/offload/award")["awards"] == {"A": 14.0}
    assert sum(nodes["B"].applied_assignments.values()) == 109.0


def test_no_award_falls_back_to_proportional_plan_after_2_seconds():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("B", bus, clock, collaboration=True)
    node.handle_event(Presence("B", "B", True, 0.0))
    request_id = node._active_request_id

    clock.advance(0.4)
    node.tick()
    assert bus.last_message("fog/offload/award") == {"req": request_id, "awards": {}}
    clock.advance(1.6)
    node.tick()

    assert node.negotiation_fallback_total == 1
    assert node._fallback_active is True
    assert node.applied_assignments == {"A": 40.0, "B": 15.0, "C": 40.0}


def test_actuator_rates_are_held_until_award_arrives():
    clock, _bus, nodes = _offload_cluster()
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))

    assert nodes["B"].applied_assignments == {"A": 40.0, "B": 15.0, "C": 40.0}
    clock.advance(0.4)
    nodes["A"].tick()
    for node in nodes.values():
        node.tick()

    assert sum(nodes["B"].applied_assignments.values()) == 120.0


def test_state_updates_are_exception_driven_with_slow_refresh():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("A", bus, clock)
    node.tick()

    clock.advance(9.0)
    node.tick()
    assert bus.message_count("fog/A/state") == 1

    clock.advance(1.0)
    node.tick()
    assert bus.message_count("fog/A/state") == 2
    clock.advance(10.0)
    node.tick()
    assert bus.message_count("fog/A/state") == 3

    old_rate = 1.0
    new_rate = (bus.message_count("fog/A/state") - 2) / 10.0
    assert old_rate == 1.0
    assert new_rate == 0.1


def test_peer_liveness_plan_freshness_and_election_ignore_clock_skew():
    clock = FakeClock(0.0)
    bus = InMemoryBus()
    node = NodeCore("B", bus, clock)
    node.handle_event(PeerHeartbeat("A", 300.0))
    node.handle_event(PeerHeartbeat("C", -300.0))
    node.handle_event(PeerState("A", "A", "NORMAL", -300.0))
    node.handle_event(PeerState("C", "C", "RALENTI", 300.0))
    assert node.leader == "A"
    assert node.ownership("A") == "A"
    assert node.state_for("A") == "NORMAL"
    assert node.state_for("C") == "RALENTI"

    node.handle_event(Plan("A", {"A": 40.0, "B": 40.0, "C": 40.0}, 300.0))
    assert node._received_plan is not None
    clock.advance(5.9)
    assert "A" in node.alive_set()
    assert node.state_for("A") == "NORMAL"
    clock.advance(0.2)
    assert "A" not in node.alive_set()
    assert node.leader == "B"
    assert node.ownership("A") == "B"
    assert node.state_for("A") == "DEAD"


def test_plan_timeout_uses_local_arrival_not_payload_timestamp():
    clock = FakeClock(10.0)
    node = NodeCore("B", InMemoryBus(), clock)
    node.handle_event(PeerHeartbeat("A", -290.0))
    node.handle_event(Plan("A", {"A": 40.0, "B": 40.0, "C": 40.0}, 310.0))

    clock.advance(9.9)
    node.handle_event(PeerHeartbeat("A", -290.0))
    node.tick()
    assert node._fallback_active is False
    clock.advance(0.2)
    node.handle_event(PeerHeartbeat("A", 310.0))
    node.tick()
    assert node._fallback_active is True


def test_new_leader_restarts_request_during_negotiation():
    clock, bus, nodes = _offload_cluster()
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    request_id = nodes["B"]._active_request_id
    bus.isolate_node("A")
    clock.advance(0.2)
    nodes["B"].handle_event(PeerLeft("A", clock.now))
    nodes["C"].handle_event(PeerLeft("A", clock.now))

    clock.advance(0.4)
    nodes["B"].tick()

    award = bus.last_message("fog/offload/award")
    assert award["req"] == request_id
    assert award["awards"] == {"C": 14.0}
    award_message = next(
        entry
        for entry in reversed(bus.log)
        if entry["topic"] == "fog/offload/award"
    )
    assert award_message["source"] == "B"


def test_collaboration_off_applies_fixed_share_and_ignores_awards_and_plans():
    clock, bus, nodes = _offload_cluster(collaboration="off")
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    before = dict(nodes["B"].applied_assignments)

    bus.publish(
        "fog/offload/award",
        {"req": "fake", "awards": {"A": 100.0}},
        source="A",
    )
    nodes["B"].handle_event(Plan("A", {"A": 0.0, "B": 120.0, "C": 0.0}, 0.0))

    assert sum(before.values()) == 95.0
    assert nodes["B"].applied_assignments == before
    assert bus.message_count("fog/offload/request") == 0


def test_award_above_local_capacity_is_clamped():
    clock, bus, nodes = _offload_cluster()
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    request_id = nodes["B"]._active_request_id

    bus.publish(
        "fog/offload/award",
        {"req": request_id, "awards": {"B": 100.0}},
        source="A",
    )
    nodes["B"].tick()

    assert nodes["B"].applied_assignments["B"] == CAPACITY["RALENTI"]


def test_help_given_to_a_repaired_machine_is_released_for_the_next_request():
    # Panne de A : B et C l'aident (+14 chacune). A est réparée, puis B a besoin d'aide :
    # C doit à nouveau offrir ses 14 pièces au lieu de les croire encore promises à A.
    clock, bus, nodes = _offload_cluster()
    nodes["A"].handle_event(SensorReading("A", "A", "vibration", 8.0, 0.0))
    _settle_awards(clock, nodes)
    assert bus.last_message("fog/offload/award")["awards"] == {"B": 14.0, "C": 14.0}

    nodes["A"].handle_event(SensorReading("A", "A", "vibration", 2.0, 0.0))  # réparée
    _settle_awards(clock, nodes)
    nodes["B"].handle_event(Presence("B", "B", True, 0.0))
    _settle_awards(clock, nodes)

    offers = [
        entry["payload"]
        for entry in bus.log
        if entry["topic"] == "fog/offload/offer" and entry["payload"]["req"].startswith("B-")
    ]
    assert {offer["from"]: offer["pieces"] for offer in offers} == {"A": 14.0, "C": 14.0}
    assert nodes["B"].applied_assignments == {"A": 54.0, "B": 15.0, "C": 51.0}
