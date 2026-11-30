"""Pure MQTT topic and JSON codec for Fog runtime messages."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Mapping

from node import PeerHeartbeat, PeerLeft, PeerState, Plan, Presence, SensorReading


@dataclass(frozen=True)
class BusMessage:
    """A validated broker message handled by NodeCore's bus subscriptions."""

    topic: str
    payload: dict[str, Any]


class Codec:
    """Stateless message conversion with a local malformed-message counter."""

    def __init__(self) -> None:
        self.codec_errors_total = 0

    def decode(self, topic: str, raw_payload: bytes | str | Any) -> Any | None:
        try:
            payload = _as_mapping(topic, raw_payload)
            return _decode_payload(topic, payload)
        except Exception:
            self.codec_errors_total += 1
            return None

    def encode(self, topic: str, payload: Mapping[str, Any]) -> bytes:
        return encode_payload(topic, payload)


def encode_event(event: Any) -> BusMessage:
    if isinstance(event, SensorReading):
        return BusMessage(
            f"usine/{event.station}/{event.metric}",
            {"value": event.value, "ts": event.ts},
        )
    if isinstance(event, Presence):
        return BusMessage(
            f"usine/{event.station}/presence",
            {"present": event.present, "ts": event.ts},
        )
    if isinstance(event, PeerHeartbeat):
        return BusMessage(
            f"fog/heartbeat/{event.node}",
            {
                "id": event.node,
                "instance_id": event.instance_id,
                "ts": event.ts,
                "leader": None,
            },
        )
    if isinstance(event, PeerLeft):
        return BusMessage(
            f"fog/heartbeat/{event.node}",
            {"id": event.node, "alive": False},
        )
    if isinstance(event, PeerState):
        return BusMessage(
            f"fog/{event.station}/state",
            {
                "machine": event.station,
                "status": event.status,
                "owner": event.node,
                "ts": event.ts,
            },
        )
    if isinstance(event, Plan):
        return BusMessage(
            "fog/line/plan",
            {
                "rate": sum(event.assignments.values()),
                "work": dict(event.assignments),
                "reason": event.reason,
                "leader": event.leader,
                "ts": event.ts,
            },
        )
    raise TypeError(f"unsupported event type: {type(event).__name__}")


def encode_payload(topic: str, payload: Mapping[str, Any]) -> bytes:
    """Serialize a bus payload using the dossier's public JSON field names."""
    normalized = dict(payload)
    if topic == "fog/line/plan" and "assignments" in normalized:
        normalized["work"] = normalized.pop("assignments")
    if topic.endswith("/actuators") and "target" in normalized:
        actuator = {"rate": normalized["target"], "ts": normalized.get("ts", 0.0)}
        if normalized.get("order") is not None:
            actuator["order"] = normalized["order"]
            actuator["limit"] = normalized.get("limit")
        normalized = actuator
    if topic.endswith("/state"):
        normalized.setdefault("machine", normalized.get("station", topic.split("/")[1]))
        normalized.setdefault("owner", normalized.get("id", ""))
    return json.dumps(normalized, separators=(",", ":"), allow_nan=False).encode("utf-8")


def qos_for_topic(topic: str) -> int:
    parts = topic.split("/")
    if len(parts) == 3 and parts[0] == "usine":
        return 0 if parts[2] in {"vibration", "temperature", "energy"} else 1
    if len(parts) == 3 and parts[:2] == ["fog", "heartbeat"]:
        return 0
    return 1


def is_retained_topic(topic: str) -> bool:
    parts = topic.split("/")
    return (
        topic in {"fog/leader", "fog/line/plan", "fog/line/order", "fog/line/quotas"}
        or len(parts) == 3 and parts[0] == "fog" and parts[2] == "state"
    )


def _as_mapping(topic: str, raw_payload: bytes | str | Any) -> dict[str, Any]:
    if isinstance(raw_payload, bytes):
        raw_payload = raw_payload.decode("utf-8")
    if isinstance(raw_payload, str):
        raw_payload = json.loads(raw_payload)
    if not isinstance(raw_payload, dict):
        parts = topic.split("/")
        if len(parts) == 3 and parts[0] == "usine" and parts[2] in {
            "vibration",
            "temperature",
            "energy",
        }:
            return {"value": raw_payload, "ts": 0.0}
        if len(parts) == 3 and parts[0] == "usine" and parts[2] == "cmd":
            return {"command": raw_payload}
        raise TypeError("MQTT payload must be a JSON object")
    return raw_payload


def _decode_payload(topic: str, payload: dict[str, Any]) -> Any:
    parts = topic.split("/")
    if len(parts) == 3 and parts[0] == "usine":
        station, metric = parts[1], parts[2]
        if metric == "presence":
            present = payload["present"]
            if not isinstance(present, bool):
                raise TypeError("presence must be a boolean")
            return Presence(
                station,
                str(payload.get("node", station)),
                present,
                _number(payload.get("ts", 0.0)),
            )
        if metric in {"vibration", "temperature", "energy"}:
            return SensorReading(
                station,
                str(payload.get("node", station)),
                metric,
                _number(payload["value"]),
                _number(payload.get("ts", 0.0)),
            )
        if metric == "cmd":
            action = str(payload.get("action", payload.get("command", "")))
            if action not in {"defaut", "panne", "reparer"}:
                raise ValueError("unknown machine command")
            return BusMessage(topic, {"action": action})
        return BusMessage(topic, payload)

    if len(parts) == 3 and parts[:2] == ["fog", "heartbeat"]:
        node = str(payload.get("id", parts[2]))
        if payload.get("alive") is False:
            return PeerLeft(node, _number(payload.get("ts", 0.0)))
        return PeerHeartbeat(
            node,
            _number(payload["ts"]),
            str(payload["instance_id"]) if payload.get("instance_id") else None,
        )

    if len(parts) == 3 and parts[0] == "fog" and parts[2] == "state":
        station = str(payload.get("machine", payload.get("station", parts[1])))
        owner = str(payload.get("owner", payload.get("id", station)))
        status = str(payload["status"])
        if status not in {"NORMAL", "ATTENTION", "RALENTI", "PANNE", "DEAD"}:
            raise ValueError("unknown machine state")
        return PeerState(owner, station, status, _number(payload["ts"]))

    if len(parts) == 3 and parts[0] == "fog" and parts[2] == "actuators":
        actuator = {"rate": _number(payload.get("rate", payload.get("target")))}
        if payload.get("order") is not None:
            actuator["order"] = str(payload["order"])
            limit = payload.get("limit")
            actuator["limit"] = None if limit is None else int(_number(limit))
        return BusMessage(topic, actuator)

    if topic == "fog/line/plan":
        work = payload.get("work", payload.get("assignments"))
        if not isinstance(work, dict):
            raise TypeError("plan work must be an object")
        return Plan(
            str(payload["leader"]),
            {str(node): _number(rate) for node, rate in work.items()},
            _number(payload["ts"]),
            str(payload.get("reason", "published")),
        )

    if topic == "fog/offload/request":
        return BusMessage(
            topic,
            {
                "id": str(payload["id"]),
                "from": str(payload["from"]),
                "pieces": _number(payload["pieces"]),
                "ts": _number(payload["ts"]),
            },
        )
    if topic == "fog/offload/offer":
        return BusMessage(
            topic,
            {
                "req": str(payload["req"]),
                "from": str(payload["from"]),
                "pieces": _number(payload["pieces"]),
                "cost": _number(payload["cost"]),
            },
        )
    if topic == "fog/offload/award":
        awards = payload["awards"]
        if not isinstance(awards, dict):
            raise TypeError("award map must be an object")
        return BusMessage(
            topic,
            {
                "req": str(payload["req"]),
                "awards": {str(node): _number(rate) for node, rate in awards.items()},
            },
        )

    if topic == "fog/leader":
        leader = str(payload["leader"])
        since = _number(payload["since"])
        if "alive" not in payload:
            raise KeyError("alive")
        return BusMessage(topic, {"leader": leader, "since": since, "alive": payload["alive"]})
    if topic == "fog/maintenance":
        return BusMessage(
            topic,
            {
                "machine": str(payload["machine"]),
                "ttc": _number(payload["ttc"]),
                "message": str(payload["message"]),
            },
        )
    if len(parts) == 3 and parts[0] == "fog" and parts[2] == "alert":
        return BusMessage(
            topic,
            {"type": str(payload["type"]), "from": str(payload["from"])},
        )
    return BusMessage(topic, payload)


def _number(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("numeric MQTT fields must be finite")
    return number
