"""Pure helpers for deterministic offer allocation between Fog nodes."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from plan import CAPACITY


def node_margin(
    state: str,
    temperature: float,
    tool_wear: float,
    share: float = 40.0,
    temperature_limit: float = 80.0,
    temperature_threshold: float = 55.0,
) -> tuple[float, float]:
    """Return safe spare capacity and its private per-piece cost."""
    capacity_headroom = max(CAPACITY.get(state, 0.0) - share, 0.0)
    if temperature <= temperature_threshold:
        spare = capacity_headroom
    else:
        temperature_headroom = max(
            (temperature_limit - temperature)
            / (temperature_limit - temperature_threshold)
            * capacity_headroom,
            0.0,
        )
        spare = min(capacity_headroom, temperature_headroom)
    spare = round(spare, 1)
    cost = round(1.0 + max(temperature, 0.0) / 80.0 + max(tool_wear, 0.0) * 2.0, 4)
    return spare, cost


def allocate_offers(
    requests: Iterable[Mapping[str, Any]],
    offers: Iterable[Mapping[str, Any]],
) -> dict[str, dict[str, float]]:
    """Allocate each supplier's advertised margin once, oldest request first."""
    ordered_requests = sorted(
        requests,
        key=lambda request: (
            float(request.get("arrived_at", request["ts"])),
            str(request["id"]),
        ),
    )
    offers_by_request: dict[str, dict[str, dict[str, float]]] = {}
    remaining_capacity: dict[str, float] = {}

    for offer in offers:
        request_id = str(offer["req"])
        supplier = str(offer["from"])
        pieces = max(float(offer["pieces"]), 0.0)
        cost = max(float(offer["cost"]), 0.0)
        options = offers_by_request.setdefault(request_id, {})
        previous = options.get(supplier)
        if previous is None or cost < previous["cost"]:
            options[supplier] = {"pieces": pieces, "cost": cost}
        else:
            previous["pieces"] = max(previous["pieces"], pieces)
        remaining_capacity[supplier] = max(remaining_capacity.get(supplier, 0.0), pieces)

    awards: dict[str, dict[str, float]] = {}
    for request in ordered_requests:
        request_id = str(request["id"])
        remaining_demand = max(float(request["pieces"]), 0.0)
        request_awards: dict[str, float] = {}
        options = offers_by_request.get(request_id, {})
        for supplier, offer in sorted(
            options.items(), key=lambda item: (item[1]["cost"], item[0])
        ):
            allocation = min(
                remaining_demand,
                offer["pieces"],
                remaining_capacity.get(supplier, 0.0),
            )
            if allocation <= 0.0:
                continue
            request_awards[supplier] = round(allocation, 1)
            remaining_demand = round(remaining_demand - allocation, 1)
            remaining_capacity[supplier] = round(
                remaining_capacity[supplier] - allocation,
                1,
            )
            if remaining_demand <= 0.0:
                break
        awards[request_id] = request_awards

    return awards
