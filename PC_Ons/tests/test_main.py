import importlib.util
import os


FOG_MAIN = os.path.join(os.path.dirname(__file__), "..", "fog-node", "main.py")
SPEC = importlib.util.spec_from_file_location("fog_main", FOG_MAIN)
FOG_MAIN_MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FOG_MAIN_MODULE)


def test_environment_reads_runtime_values_and_keeps_station_order(monkeypatch):
    monkeypatch.setenv("NODE_ID", "B")
    monkeypatch.setenv("PEERS", "C,A")
    monkeypatch.setenv("MQTT_HOST", "broker")
    monkeypatch.setenv("MQTT_PORT", "1884")
    monkeypatch.setenv("LINE_TARGET", "150")
    monkeypatch.setenv("COLLABORATION", "off")
    monkeypatch.setenv("TOOL_WEAR", "2.5")
    monkeypatch.setenv("MQTT_KEEPALIVE", "7")
    monkeypatch.setenv("ORDER_PER_MACHINE", "40")

    settings = FOG_MAIN_MODULE._environment()

    assert settings == {
        "node_id": "B",
        "nodes": ["A", "B", "C"],
        "host": "broker",
        "port": 1884,
        "line_target": 150.0,
        "collaboration": "off",
        "tool_wear": 2.5,
        "keepalive": 7,
        "order_per_machine": 40,
    }


def test_environment_accepts_host_and_port_options(monkeypatch):
    settings = FOG_MAIN_MODULE._environment(["--host", "10.0.0.8", "--port", "1884"])

    assert settings["host"] == "10.0.0.8"
    assert settings["port"] == 1884