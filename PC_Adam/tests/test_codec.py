from codec import (
    BusMessage,
    Codec,
    encode_event,
    is_retained_topic,
    qos_for_topic,
)
from node import PeerHeartbeat, PeerLeft, PeerState, Plan, Presence, SensorReading


def test_event_round_trips():
    events = [
        SensorReading("B", "B", "vibration", 2.3, 12.0),
        SensorReading("C", "C", "temperature", 42.5, 13.0),
        Presence("B", "B", True, 14.0),
        PeerHeartbeat("A", 15.0),
        PeerLeft("C", 16.0),
        PeerState("B", "B", "ATTENTION", 17.0),
        Plan("A", {"A": 48.0, "B": 24.0, "C": 48.0}, 18.0, "state_change"),
    ]
    codec = Codec()

    decoded = [
        codec.decode(message.topic, codec.encode(message.topic, message.payload))
        for message in map(encode_event, events)
    ]

    expected = [
        PeerLeft("C", 0.0) if isinstance(event, PeerLeft) else event
        for event in events
    ]
    assert decoded == expected
    assert codec.codec_errors_total == 0


def test_offload_and_alert_messages_round_trip_as_bus_messages():
    codec = Codec()
    payload = {"id": "B-1", "from": "B", "pieces": 25.0, "ts": 1.0}
    encoded = codec.encode("fog/offload/request", payload)

    assert codec.decode("fog/offload/request", encoded) == BusMessage(
        "fog/offload/request", payload
    )
    assert isinstance(
        codec.decode(
            "fog/B/alert",
            b'{"type":"operator_approaching","from":"A"}',
        ),
        BusMessage,
    )


def test_scalar_temperature_payload_matches_dossier_format():
    codec = Codec()

    assert codec.decode("usine/B/temperature", b"22.5") == SensorReading(
        "B", "B", "temperature", 22.5, 0.0
    )


def test_garbage_payloads_are_ignored_and_counted():
    codec = Codec()

    assert codec.decode("usine/B/vibration", b"{") is None
    assert codec.decode("usine/B/vibration", b'{"value":"bad","ts":1}') is None
    assert codec.decode("usine/B/presence", b'{"present":"yes"}') is None
    assert codec.decode("fog/offload/award", b'{"req":"x","awards":[]}') is None
    assert codec.decode("usine/B/cmd", b'{"action":"explode"}') is None
    assert codec.decode("fog/B/actuators", b'{"rate":"high"}') is None
    assert codec.decode("fog/leader", b'{"leader":"A"}') is None
    assert codec.decode("fog/maintenance", b'{"machine":"B"}') is None
    assert codec.decode("fog/B/alert", b'{"type":"operator_approaching"}') is None
    assert codec.codec_errors_total == 9


def test_qos_and_retention_follow_topics_table():
    assert qos_for_topic("usine/B/vibration") == 0
    assert qos_for_topic("usine/B/presence") == 1
    assert qos_for_topic("fog/heartbeat/A") == 0
    assert qos_for_topic("fog/B/actuators") == 1
    assert qos_for_topic("fog/B/state") == 1
    assert qos_for_topic("fog/leader") == 1
    assert qos_for_topic("fog/line/plan") == 1
    assert qos_for_topic("fog/maintenance") == 1
    assert qos_for_topic("fog/offload/request") == 1
    assert is_retained_topic("fog/B/state") is True
    assert is_retained_topic("fog/leader") is True
    assert is_retained_topic("fog/line/plan") is True
    assert is_retained_topic("fog/heartbeat/A") is False
    assert is_retained_topic("fog/B/actuators") is False
    assert is_retained_topic("fog/offload/award") is False