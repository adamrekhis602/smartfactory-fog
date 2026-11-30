"""In-memory MQTT-like bus used for deterministic node tests.

The bus is intentionally synchronous and simple: there are no threads, no real
network, and no background timers. Publish is immediate and each subscriber gets
its callback in the same call stack.
"""

from __future__ import annotations

import json
import queue
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, DefaultDict, Dict, List, Protocol


class Bus(Protocol):
    def subscribe(self, topic: str, callback: Callable[[str, Any], None]) -> None: ...

    def publish(
        self,
        topic: str,
        payload: Any,
        *,
        retain: bool = False,
        source: str | None = None,
    ) -> None: ...


@dataclass(frozen=True)
class QueuedPacket:
    topic: str
    payload: bytes
    arrived_at: float


@dataclass(frozen=True)
class BrokerConnected:
    reason_code: Any
    arrived_at: float


@dataclass(frozen=True)
class BrokerDisconnected:
    reason_code: Any
    arrived_at: float


@dataclass(frozen=True)
class BrokerConnectFailed:
    reason: str
    arrived_at: float


@dataclass(frozen=True)
class BusPublished:
    topic: str
    payload: Any
    arrived_at: float


class InMemoryBus:
    """Minimal in-memory bus for deterministic runtime tests.

    The bus keeps a log of published messages, supports retained messages per
    topic, and can simulate LWT-style shutdown messages for a node.
    """

    def __init__(self):
        self.subscribers: DefaultDict[str, List[Callable[[str, Any], None]]] = defaultdict(list)
        self.retained: Dict[str, Any] = {}
        self.log: List[Dict[str, Any]] = []
        self.isolated_nodes: set[str] = set()

    def subscribe(self, topic: str, callback: Callable[[str, Any], None]) -> None:
        self.subscribers[topic].append(callback)

    def publish(
        self,
        topic: str,
        payload: Any,
        *,
        retain: bool = False,
        source: str | None = None,
    ) -> None:
        if source in self.isolated_nodes:
            return
        if retain:
            self.retained[topic] = payload
        event = {"topic": topic, "payload": payload, "source": source}
        self.log.append(event)
        for callback in list(self.subscribers.get(topic, [])):
            callback(topic, payload)

    def last_message(self, topic: str):
        for entry in reversed(self.log):
            if entry["topic"] == topic:
                return entry["payload"]
        return None

    def message_count(self, topic: str) -> int:
        return sum(1 for entry in self.log if entry["topic"] == topic)

    def retained_message(self, topic: str):
        return self.retained.get(topic)

    def isolate_node(self, node_id: str, *, isolated: bool = True) -> None:
        if isolated:
            self.isolated_nodes.add(node_id)
        else:
            self.isolated_nodes.discard(node_id)

    def kill(self, node_id: str) -> None:
        self.publish(f"fog/heartbeat/{node_id}", {"id": node_id, "alive": False}, source=node_id)


class MqttBus:
    """Paho transport; inbound packets are queued for control-thread dispatch."""

    def __init__(
        self,
        node_id: str,
        host: str,
        port: int,
        incoming: queue.Queue[Any],
        keepalive: int = 5,
        instance_id: str | None = None,
    ) -> None:
        import paho.mqtt.client as mqtt

        from codec import is_retained_topic, qos_for_topic

        self.node_id = node_id
        self.host = host
        self.port = port
        self.keepalive = int(keepalive)
        self.instance_id = instance_id or uuid.uuid4().hex
        self.incoming = incoming
        self._callbacks: DefaultDict[str, List[Callable[[str, Any], None]]] = defaultdict(list)
        self._subscriptions: set[str] = set()
        self._retained_cache: Dict[str, tuple[bytes, int]] = {}
        self._actuator_cache: Dict[str, tuple[bytes, int]] = {}
        self._last_publish_info = None
        self._started = False
        self._mqtt = mqtt
        self._qos_for_topic = qos_for_topic
        self._is_retained_topic = is_retained_topic
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"fog-{node_id}-{self.instance_id}",
        )
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.will_set(
            f"fog/heartbeat/{node_id}",
            json.dumps(
                {
                    "id": node_id,
                    "instance_id": self.instance_id,
                    "alive": False,
                }
            ),
            qos=0,
            retain=False,
        )
        self.client.on_connect = self._on_connect
        self.client.on_connect_fail = self._on_connect_fail
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def subscribe(self, topic: str, callback: Callable[[str, Any], None]) -> None:
        self._callbacks[topic].append(callback)
        self._subscriptions.add(topic)

    def publish(
        self,
        topic: str,
        payload: Any,
        *,
        retain: bool = False,
        source: str | None = None,
    ) -> None:
        del source
        from codec import encode_payload

        encoded = encode_payload(topic, payload)
        qos = self._qos_for_topic(topic)
        retained = bool(retain and self._is_retained_topic(topic))
        if retained:
            self._retained_cache[topic] = (encoded, qos)
        if topic.startswith("fog/") and topic.endswith("/actuators"):
            self._actuator_cache[topic] = (encoded, qos)
        if topic in {"fog/offload/request", "fog/offload/offer", "fog/offload/award"}:
            self.incoming.put(BusPublished(topic, dict(payload), time.monotonic()))
        if self._started:
            self._last_publish_info = self.client.publish(
                topic,
                encoded,
                qos=qos,
                retain=retained,
            )

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.client.connect_async(self.host, self.port, keepalive=self.keepalive)
        self.client.loop_start()

    def resubscribe(self) -> None:
        for topic in sorted(self._subscriptions):
            self.client.subscribe(topic, qos=self._qos_for_topic(topic))

    def republish_retained(self) -> None:
        for topic, (payload, qos) in self._retained_cache.items():
            if topic in {"fog/line/plan", "fog/line/order", "fog/line/quotas"}:
                # Ne jamais republier une vieille version : la plus récente est sur le broker.
                continue
            self.client.publish(topic, payload, qos=qos, retain=True)
        for topic, (payload, qos) in self._actuator_cache.items():
            self.client.publish(topic, payload, qos=qos, retain=False)

    def dispatch(self, topic: str, payload: Any) -> None:
        for topic_filter, callbacks in tuple(self._callbacks.items()):
            if _topic_matches(topic_filter, topic):
                for callback in tuple(callbacks):
                    callback(topic, payload)

    def close(self) -> None:
        if not self._started:
            return
        if self._last_publish_info is not None:
            try:
                self._last_publish_info.wait_for_publish(timeout=1.0)
            except (RuntimeError, ValueError):
                pass
        self.client.disconnect()
        self.client.loop_stop()
        self._started = False

    def _on_connect(self, _client, _userdata, _flags, reason_code, _properties) -> None:
        self.incoming.put(BrokerConnected(reason_code, time.monotonic()))

    def _on_disconnect(
        self,
        _client,
        _userdata,
        _disconnect_flags,
        reason_code,
        _properties,
    ) -> None:
        self.incoming.put(BrokerDisconnected(reason_code, time.monotonic()))

    def _on_connect_fail(self, _client, _userdata) -> None:
        self.incoming.put(
            BrokerConnectFailed(
                "connection attempt failed; automatic reconnect enabled",
                time.monotonic(),
            )
        )

    def _on_message(self, _client, _userdata, message) -> None:
        self.incoming.put(
            QueuedPacket(message.topic, bytes(message.payload), time.monotonic())
        )


def _topic_matches(topic_filter: str, topic: str) -> bool:
    filter_parts = topic_filter.split("/")
    topic_parts = topic.split("/")
    for index, filter_part in enumerate(filter_parts):
        if filter_part == "#":
            return index == len(filter_parts) - 1
        if index >= len(topic_parts):
            return False
        if filter_part != "+" and filter_part != topic_parts[index]:
            return False
    return len(filter_parts) == len(topic_parts)
