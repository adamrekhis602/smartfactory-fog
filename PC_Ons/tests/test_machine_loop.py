import importlib.util
import os
import sys

from harness import InMemoryLine

MACHINE_MAIN_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    "machine-sim",
    "main.py",
)
MACHINE_MAIN_SPEC = importlib.util.spec_from_file_location(
    "machine_sim_main",
    MACHINE_MAIN_PATH,
)
MACHINE_MAIN = importlib.util.module_from_spec(MACHINE_MAIN_SPEC)
sys.modules[MACHINE_MAIN_SPEC.name] = MACHINE_MAIN
MACHINE_MAIN_SPEC.loader.exec_module(MACHINE_MAIN)


def test_defect_reaches_attention_then_panne_without_flapping():
    line = InMemoryLine()
    line.command("B", "defaut")
    transitions = []
    previous = line.nodes["B"].controllers["B"].state
    attention_at = None
    panne_at = None
    work_after_attention = None

    for _ in range(180):
        line.step()
        state = line.nodes["B"].controllers["B"].state
        if state != previous:
            transitions.append(state)
            previous = state
        if state == "ATTENTION" and attention_at is None:
            attention_at = line.clock.now
        if attention_at is not None and work_after_attention is None:
            work_after_attention = line.work_rates["B"]
        if state == "PANNE":
            panne_at = line.clock.now
            break

    assert attention_at is not None and 35.0 <= attention_at <= 45.0
    assert work_after_attention is not None and work_after_attention < 40.0
    assert panne_at is not None and panne_at > 100.0
    assert transitions == ["ATTENTION", "PANNE"]


def test_machine_panne_gives_real_108_rate_and_repair_restores_nominal():
    line = InMemoryLine()
    line.command("B", "panne")
    line.step()
    line.step(0.4)

    assert line.nodes["B"].controllers["B"].state == "PANNE"
    assert line.work_rates == {"A": 54.0, "B": 0.0, "C": 54.0}
    assert line.line_rate == 108.0

    line.command("B", "reparer")
    for _ in range(40):
        line.step()
        if line.nodes["B"].controllers["B"].state == "NORMAL":
            break

    assert line.nodes["B"].controllers["B"].state == "NORMAL"
    assert line.work_rates == {"A": 40.0, "B": 40.0, "C": 40.0}
    assert line.line_rate == 120.0


def test_killed_node_machine_uses_watchdog_then_recovers_after_adoption():
    line = InMemoryLine()
    assert line.work_rates["A"] == 40.0
    line.kill_node("A")

    line.step(5)
    assert line.work_rates == {"A": 15.0, "B": 40.0, "C": 40.0}
    assert line.line_rate == 95.0

    line.step(2)
    assert line.nodes["B"].ownership("A") == "B"
    assert line.work_rates == {"A": 40.0, "B": 40.0, "C": 40.0}
    assert line.line_rate == 120.0
    assert line.clock.now <= 8.0


def test_machine_duplicate_guard_compares_instance_id():
    assert MACHINE_MAIN._is_duplicate_instance(
        {"id": "B", "instance_id": "other", "alive": True},
        "B",
        "mine",
    )
    assert not MACHINE_MAIN._is_duplicate_instance(
        {"id": "B", "instance_id": "mine", "alive": True},
        "B",
        "mine",
    )
    assert not MACHINE_MAIN._is_duplicate_instance(
        {"id": "B", "instance_id": "other", "alive": False},
        "B",
        "mine",
    )


def test_machine_connection_settings_accept_cli_and_environment(monkeypatch):
    monkeypatch.setenv("MQTT_HOST", "broker")
    monkeypatch.setenv("MQTT_PORT", "1884")
    monkeypatch.setenv("MQTT_KEEPALIVE", "9")

    assert MACHINE_MAIN._connection_settings() == {
        "host": "broker",
        "port": 1884,
        "keepalive": 9,
    }
    assert MACHINE_MAIN._connection_settings(
        ["--host", "10.0.0.9", "--port", "1885"]
    ) == {
        "host": "10.0.0.9",
        "port": 1885,
        "keepalive": 9,
    }