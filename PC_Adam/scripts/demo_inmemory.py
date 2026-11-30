"""Print deterministic collaboration scenarios using the in-memory Fog bus."""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(__file__))
FOG_NODE = os.path.join(ROOT, "fog-node")
MACHINE_SIM = os.path.join(ROOT, "machine-sim")
for module_path in (MACHINE_SIM, FOG_NODE):
    if module_path not in sys.path:
        sys.path.insert(0, module_path)

from harness import InMemoryLine  # noqa: E402
from plan import baseline_rate  # noqa: E402


def make_line(mode: str) -> InMemoryLine:
    line = InMemoryLine(collaboration=mode == "on")
    if mode == "on":
        line.nodes["A"].tool_wear = 5.0
        line.nodes["C"].tool_wear = 0.0
    return line


def print_row(scenario: str, mode: str, line: InMemoryLine) -> None:
    work = line.work_rates
    rate = line.line_rate
    states = {
        station: line.nodes[station].controllers[station].state
        for station in "ABC"
    }
    saved = max(round(rate - baseline_rate(120.0, states), 1), 0.0)
    work_text = "/".join(f"{work[station]:.1f}" for station in "ABC")
    leader = line.leader() or "none"
    print(
        f"{scenario:<29} | {mode:<5} | {rate:>8.1f} | {work_text:<17} | "
        f"{saved:>18.1f} | {leader:<6}"
    )


def run_line_scenario(name: str, mode: str) -> None:
    line = make_line(mode)
    if name == "operator at B":
        line.presence("B", True)
        line.step(0.4)
    elif name == "B ATTENTION":
        line.command("B", "defaut")
        for _ in range(60):
            line.step()
            if line.nodes["B"].controllers["B"].state == "ATTENTION":
                break
        line.step(0.4)
    elif name == "B PANNE":
        line.command("B", "panne")
        line.step(1)
        line.step(0.4)
    else:
        line.step(0.4)
    print_row(name, mode, line)


def run_killed_node(mode: str) -> None:
    line = make_line(mode)
    print_row("A killed - before", mode, line)
    line.kill_node("A")
    line.step(5)
    print_row("A killed - during 6s window", mode, line)
    line.step(2)
    print_row("A killed - after adoption", mode, line)


def main() -> None:
    print(
        f"{'scenario':<29} | {'collab':<5} | {'line rate':>8} | "
        f"{'work A/B/C':<17} | {'pieces saved per min':>18} | {'leader':<6}"
    )
    print("-" * 105)
    for scenario in ("nominal", "operator at B", "B ATTENTION", "B PANNE"):
        for mode in ("on", "off"):
            run_line_scenario(scenario, mode)
    for mode in ("on", "off"):
        run_killed_node(mode)


if __name__ == "__main__":
    main()
