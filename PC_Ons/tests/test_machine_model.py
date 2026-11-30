from model import MachineModel
from node import FakeClock


def test_defect_drift_temperature_relaxation_and_seeded_energy():
    clock = FakeClock(0.0)
    machine = MachineModel("B", clock, seed=7)
    machine.on_actuator(40.0)
    machine.on_cmd("defaut")

    clock.advance(1.0)
    readings = machine.step()
    expected_clock = FakeClock(0.0)
    expected_machine = MachineModel("B", expected_clock, seed=7)
    expected_machine.on_actuator(40.0)
    expected_clock.advance(1.0)

    assert readings.vibration == 2.05
    assert readings.temperature == 38.81
    assert readings.energy == expected_machine.step().energy
    assert machine.work_rate == 40.0


def test_watchdog_uses_safe_speed_after_five_seconds_without_command():
    clock = FakeClock(0.0)
    machine = MachineModel("A", clock, seed=1)
    machine.on_actuator(54.0)

    clock.advance(4.9)
    assert machine.work_rate == 54.0
    clock.advance(0.1)
    assert machine.work_rate == 15.0

    machine.on_actuator(48.0)
    assert machine.work_rate == 48.0


def test_panne_stops_machine_and_reparer_returns_it_to_work():
    clock = FakeClock(0.0)
    machine = MachineModel("C", clock, seed=3)
    machine.on_actuator(40.0)
    machine.on_cmd("panne")

    readings = machine.step()
    assert machine.work_rate == 0.0
    assert readings.vibration >= 8.0

    machine.on_cmd("reparer")
    machine.on_actuator(40.0)
    assert machine.work_rate == 40.0
    assert machine.step().vibration == 2.0