from pathlib import Path

import pytest

from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import BuildingSnapshot, CallRequest, ElevatorState

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


def test_building_initializes_fleet_at_resolved_initial_floors() -> None:
    from elevator_sim.core.building import Building

    default_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    bldg = Building(default_cfg)
    assert len(bldg.elevators) == 4
    assert [e.id for e in bldg.elevators] == [0, 1, 2, 3]
    assert [e.nearest_floor() for e in bldg.elevators] == [0, 0, 7, 14]
    assert set(bldg.waiting_by_floor.keys()) == set(range(0, 15))
    assert bldg.active_waiting_count() == 0

    heavy_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    heavy_bldg = Building(heavy_cfg)
    assert len(heavy_bldg.elevators) == 6
    assert [e.nearest_floor() for e in heavy_bldg.elevators] == [0, 0, 0, 0, 0, 0]
    assert set(heavy_bldg.waiting_by_floor.keys()) == set(range(-2, 21))


def test_waiting_floor_validation_and_queue_operations() -> None:
    from elevator_sim.core.building import Building

    heavy_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    bldg = Building(heavy_cfg)

    r1 = CallRequest(id=1, call_time=0.0, src=-2, target=10, passenger_count=2)
    r2 = CallRequest(id=2, call_time=1.0, src=5, target=0)
    bldg.add_waiting_request(r1)
    bldg.add_waiting_request(r1)  # idempotent
    bldg.add_waiting_request(r2)

    assert bldg.active_waiting_count() == 2
    assert bldg.waiting_by_floor[-2] == [r1]
    assert bldg.waiting_by_floor[5] == [r2]

    bldg.remove_waiting_request(r1)
    bldg.remove_waiting_request(r1)  # idempotent if already removed
    assert bldg.active_waiting_count() == 1
    assert bldg.waiting_by_floor[-2] == []

    with pytest.raises(ValueError):
        bldg.add_waiting_request(CallRequest(id=3, call_time=2.0, src=-3, target=0))
    with pytest.raises(ValueError):
        bldg.add_waiting_request(CallRequest(id=4, call_time=2.0, src=0, target=21))


def test_get_elevator_bounds_check() -> None:
    from elevator_sim.core.building import Building

    bldg = Building(SimulationConfig())
    assert bldg.get_elevator(0).id == 0
    assert bldg.get_elevator(3).id == 3

    for bad_id in (-1, 4, True):
        with pytest.raises(IndexError):
            bldg.get_elevator(bad_id)  # type: ignore[arg-type]


def test_to_snapshot_is_frozen_and_caches_config_summary() -> None:
    from elevator_sim.core.building import Building

    bldg = Building(SimulationConfig())
    bldg.add_waiting_request(CallRequest(id=1, call_time=0.0, src=0, target=8))

    snap1 = bldg.to_snapshot(current_time_s=4.5)
    snap2 = bldg.to_snapshot(current_time_s=5.0)

    assert isinstance(snap1, BuildingSnapshot)
    assert snap1.current_time_s == 4.5
    assert snap1.active_waiting_count == 1
    assert len(snap1.elevators) == 4
    assert snap1.config_summary is snap2.config_summary

    with pytest.raises(TypeError):
        snap1.config_summary["building"]["name"] = "Mutated"


def test_building_reset_restores_initial_state() -> None:
    from elevator_sim.core.building import Building

    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    bldg = Building(cfg)

    r1 = CallRequest(id=1, call_time=0.0, src=0, target=12)
    bldg.add_waiting_request(r1)
    e0 = bldg.get_elevator(0)
    e0.assign_call(r1)
    e0.total_distance_m = 42.0
    e0.total_stops = 3
    e0.position_m = 21.0
    e0.state = ElevatorState.CRUISING

    bldg.reset()
    assert bldg.active_waiting_count() == 0
    assert [e.nearest_floor() for e in bldg.elevators] == [0, 0, 7, 14]
    assert bldg.get_elevator(0).state is ElevatorState.IDLE
    assert bldg.get_elevator(0).total_distance_m == 0.0
    assert bldg.get_elevator(0).total_stops == 0
    assert bldg.get_elevator(0).stop_queue == []


def test_validate_request_checks_floor_bounds_and_single_car_capacity() -> None:
    from elevator_sim.core.building import Building

    cfg = SimulationConfig()
    bldg = Building(cfg)

    valid = CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=10, weight_kg=800.0)
    bldg.validate_request(valid)

    too_many_pax = CallRequest(
        id=2, call_time=0.0, src=0, target=5, passenger_count=11, weight_kg=500.0
    )
    with pytest.raises(ValueError, match="capacity_passengers"):
        bldg.validate_request(too_many_pax)
    with pytest.raises(ValueError, match="capacity_passengers"):
        bldg.add_waiting_request(too_many_pax)

    too_heavy = CallRequest(
        id=3, call_time=0.0, src=0, target=5, passenger_count=1, weight_kg=801.0
    )
    with pytest.raises(ValueError, match="capacity_kg"):
        bldg.validate_request(too_heavy)
    with pytest.raises(ValueError, match="capacity_kg"):
        bldg.add_waiting_request(too_heavy)
