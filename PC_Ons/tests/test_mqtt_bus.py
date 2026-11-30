import queue
import json
import time
from types import SimpleNamespace

from bus import BrokerConnected, BrokerConnectFailed, MqttBus, QueuedPacket


def test_paho_callbacks_only_enqueue_arrival_events():
    incoming = queue.Queue()
    bus = MqttBus("A", "localhost", 1883, incoming)
    started = time.monotonic()

    bus._on_message(None, None, SimpleNamespace(topic="usine/B/presence", payload=b"{}"))
    bus._on_connect(None, None, None, 0, None)
    bus._on_connect_fail(None, None)

    packet = incoming.get_nowait()
    connected = incoming.get_nowait()
    failed = incoming.get_nowait()
    assert isinstance(packet, QueuedPacket)
    assert packet.topic == "usine/B/presence"
    assert packet.payload == b"{}"
    assert started <= packet.arrived_at <= time.monotonic()
    assert isinstance(connected, BrokerConnected)
    assert isinstance(failed, BrokerConnectFailed)
    assert "automatic reconnect" in failed.reason


def test_latest_actuator_command_replays_without_retaining():
    bus = MqttBus("A", "localhost", 1883, queue.Queue())
    published = []
    bus.publish("fog/B/actuators", {"target": 15.0, "ts": 1.0})
    bus.client.publish = lambda *args, **kwargs: published.append((args, kwargs))

    bus.republish_retained()

    assert published == [
        (
            ("fog/B/actuators", b'{"rate":15.0,"ts":1.0}'),
            {"qos": 1, "retain": False},
        )
    ]


def test_mqtt_bus_uses_unique_instance_ids_and_five_second_keepalive():
    first = MqttBus(
        "A",
        "broker",
        1883,
        queue.Queue(),
        instance_id="instance-one",
    )
    second = MqttBus(
        "A",
        "broker",
        1883,
        queue.Queue(),
        instance_id="instance-two",
    )

    assert first.client._client_id != second.client._client_id
    assert first.keepalive == second.keepalive == 5
    will = json.loads(first.client._will_payload)
    assert first.client._will_topic == b"fog/heartbeat/A"
    assert will == {
        "id": "A",
        "instance_id": "instance-one",
        "alive": False,
    }


def test_reconnect_does_not_republish_cached_line_plan():
    bus = MqttBus("A", "broker", 1883, queue.Queue())
    bus.publish("fog/line/plan", {"leader": "A", "assignments": {}}, retain=True)
    published = []
    bus.client.publish = lambda *args, **kwargs: published.append((args, kwargs))

    bus.republish_retained()

    assert published == []