import json
import os
import queue
import threading
import uuid

import pytest

from bus import BrokerConnected, MqttBus
from node import FakeClock, NodeCore


MQTT_TEST_HOST = os.getenv("MQTT_TEST_HOST")
MQTT_TEST_PORT = int(os.getenv("MQTT_TEST_PORT", "1883"))
pytestmark = pytest.mark.skipif(
    not MQTT_TEST_HOST,
    reason="set MQTT_TEST_HOST to run Mosquitto integration tests",
)


def _connect_subscriber(mqtt, host, topic):
    messages = queue.Queue()
    connected = threading.Event()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"integration-subscriber-{uuid.uuid4().hex}",
    )
    client.on_connect = lambda *_args: connected.set()
    client.on_message = lambda _client, _userdata, message: messages.put(
        (message.topic, bytes(message.payload))
    )
    client.connect(host, MQTT_TEST_PORT, keepalive=5)
    client.loop_start()
    assert connected.wait(5.0)
    client.subscribe(topic, qos=1)
    return client, messages


def test_mqtt_retained_plan_is_delivered_to_late_subscriber():
    mqtt = pytest.importorskip("paho.mqtt.client")
    host = MQTT_TEST_HOST
    topic = "fog/line/plan"
    publisher = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"integration-publisher-{uuid.uuid4().hex}",
    )
    publisher.connect(host, MQTT_TEST_PORT, keepalive=5)
    publisher.loop_start()
    payload = {"leader": "A", "work": {"A": 40, "B": 40, "C": 40}, "ts": 1}
    info = publisher.publish(topic, json.dumps(payload), qos=1, retain=True)
    info.wait_for_publish(timeout=5.0)

    subscriber, messages = _connect_subscriber(mqtt, host, topic)
    received_topic, received_payload = messages.get(timeout=5.0)
    assert received_topic == topic
    assert json.loads(received_payload) == payload

    clear = publisher.publish(topic, b"", qos=1, retain=True)
    clear.wait_for_publish(timeout=5.0)
    subscriber.disconnect()
    subscriber.loop_stop()
    publisher.disconnect()
    publisher.loop_stop()


def test_mqtt_will_on_crash_and_node_restart():
    mqtt = pytest.importorskip("paho.mqtt.client")
    node_id = f"it-{uuid.uuid4().hex[:10]}"
    host = MQTT_TEST_HOST
    heartbeat_topic = f"fog/heartbeat/{node_id}"
    monitor, messages = _connect_subscriber(mqtt, host, heartbeat_topic)

    incoming = queue.Queue()
    node = MqttBus(node_id, host, MQTT_TEST_PORT, incoming)
    core = NodeCore(node_id, node, FakeClock(1.0), nodes=[node_id])
    core.tick()
    node.start()
    assert isinstance(incoming.get(timeout=5.0), BrokerConnected)
    node.resubscribe()
    node.republish_retained()
    node.client.loop_stop()
    connection = node.client._sock
    node.client._sock = None
    if connection is not None:
        connection.close()

    received_topic, received_payload = messages.get(timeout=10.0)
    assert received_topic == heartbeat_topic
    will = json.loads(received_payload)
    assert will["id"] == node_id
    assert will["alive"] is False
    assert will["instance_id"] == node.instance_id

    restarted_incoming = queue.Queue()
    restarted = MqttBus(node_id, host, MQTT_TEST_PORT, restarted_incoming)
    restarted_core = NodeCore(node_id, restarted, FakeClock(2.0), nodes=[node_id])
    restarted_core.tick()
    restarted.start()
    assert isinstance(restarted_incoming.get(timeout=5.0), BrokerConnected)
    restarted.resubscribe()
    restarted.republish_retained()
    restarted.publish(heartbeat_topic, {"id": node_id, "ts": 2.0, "leader": node_id})
    restarted.publish("fog/line/plan", {}, retain=True)
    restarted.publish(f"fog/{node_id}/state", {}, retain=True)
    restarted.close()
    monitor.disconnect()
    monitor.loop_stop()