import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from elevator_sim.core.config import (
    BuildingConfig,
    DoorsConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)


def test_default_config_matches_spec_values() -> None:
    cfg = SimulationConfig()

    assert cfg.schema_version == "1.0"
    assert cfg.building.name == "Ariel Smart Tower"
    assert cfg.building.min_floor == 0
    assert cfg.building.max_floor == 14
    assert cfg.building.floor_height_m == 3.5
    assert cfg.building.lobby_floor == 0
    assert cfg.building.num_floors == 15

    assert cfg.elevators.count == 4
    assert cfg.elevators.capacity_passengers == 10
    assert cfg.elevators.capacity_kg == 800.0
    assert cfg.elevators.max_speed_mps == 2.5
    assert cfg.elevators.acceleration_mps2 == 1.0
    assert cfg.elevators.initial_floors is None
    assert cfg.resolved_initial_floors() == (0, 0, 0, 0)

    assert cfg.doors.open_time_s == 1.5
    assert cfg.doors.close_time_s == 1.8
    assert cfg.doors.min_dwell_s == 2.0
    assert cfg.doors.boarding_time_per_person_s == 0.8
    assert cfg.doors.alighting_time_per_person_s == 0.6
    assert cfg.doors.close_extra_per_person_s == 0.25
    assert cfg.doors.max_door_reopens == 5

    assert cfg.simulation.dt_s == 0.05
    assert cfg.simulation.random_seed == 42
    assert cfg.simulation.drain_timeout_s == 600.0
    assert cfg.simulation.allocator_timeout_ms == 50.0

    assert cfg.traffic.profile == TrafficProfile.STRESS_WAVE
    assert cfg.traffic.difficulty == TrafficDifficulty.HEAVY
    assert cfg.traffic.duration_s == 300.0
    assert cfg.traffic.avg_passenger_weight_kg == 75.0
    assert cfg.traffic.weight_std_kg == 12.0
    assert cfg.traffic.group_arrival_probability == 0.25
    assert cfg.traffic.max_group_size == 4
    assert cfg.traffic.scale_with_elevators is True

    summary = cfg.summary_dict()
    assert summary["schema_version"] == "1.0"
    assert summary["config_hash"] == cfg.config_hash()
    assert summary["building"]["num_floors"] == 15
    assert summary["elevators"]["count"] == 4
    assert summary["elevators"]["initial_floors"] == [0, 0, 0, 0]


def test_negative_basement_floors_and_floor_to_meters() -> None:
    bldg = BuildingConfig(min_floor=-2, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    assert bldg.num_floors == 13
    assert bldg.floor_to_meters(-2) == -7.0
    assert bldg.floor_to_meters(0) == 0.0
    assert bldg.floor_to_meters(10) == 35.0

    with pytest.raises(ValueError):
        bldg.floor_to_meters(-3)
    with pytest.raises(ValueError):
        bldg.floor_to_meters(11)
    with pytest.raises(TypeError):
        bldg.floor_to_meters(1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        bldg.floor_to_meters(True)  # type: ignore[arg-type]


def test_unknown_or_misspelled_keys_rejected() -> None:
    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"unknown_top_level": 123})

    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"building": {"floors_count": 15}})

    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"elevators": {"max_speed": 2.5}})

    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"doors": {"open_time": 1.5}})

    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"simulation": {"dt": 0.05}})

    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"traffic": {"rate": 1.0}})


def test_cross_field_constraints_rejected() -> None:
    # max_group_size > capacity_passengers
    with pytest.raises(ValidationError):
        SimulationConfig(
            elevators=ElevatorsConfig(capacity_passengers=3),
            traffic=TrafficConfig(max_group_size=4),
        )

    # max_group_size * avg_passenger_weight_kg > capacity_kg (I3)
    with pytest.raises(ValidationError):
        SimulationConfig(
            elevators=ElevatorsConfig(capacity_passengers=10, capacity_kg=200.0),
            traffic=TrafficConfig(max_group_size=4, avg_passenger_weight_kg=75.0),
        )

    # initial_floors wrong length
    with pytest.raises(ValidationError):
        SimulationConfig(
            elevators=ElevatorsConfig(count=4, initial_floors=(0, 1)),
        )

    # initial_floors out of building bounds
    with pytest.raises(ValidationError):
        SimulationConfig(
            building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
            elevators=ElevatorsConfig(count=2, initial_floors=(0, 99)),
        )

    # max_floor <= min_floor
    with pytest.raises(ValidationError):
        BuildingConfig(min_floor=5, max_floor=5, lobby_floor=5)

    # lobby_floor outside [min_floor, max_floor]
    with pytest.raises(ValidationError):
        BuildingConfig(min_floor=0, max_floor=10, lobby_floor=-1)

    # unsupported schema_version
    with pytest.raises(ValidationError):
        SimulationConfig.model_validate({"schema_version": "2.0"})


def test_non_finite_floats_and_invalid_ranges_rejected() -> None:
    with pytest.raises(ValidationError):
        ElevatorsConfig(max_speed_mps=float("nan"))

    with pytest.raises(ValidationError):
        ElevatorsConfig(acceleration_mps2=float("inf"))

    with pytest.raises(ValidationError):
        DoorsConfig(close_extra_per_person_s=float("-inf"))

    with pytest.raises(ValidationError):
        SimulationSettings(dt_s=0.005)

    with pytest.raises(ValidationError):
        SimulationSettings(dt_s=0.5)

    with pytest.raises(ValidationError):
        DoorsConfig(open_time_s=0.0)

    with pytest.raises(ValidationError):
        DoorsConfig(min_dwell_s=-0.1)

    with pytest.raises(ValidationError):
        TrafficConfig(avg_passenger_weight_kg=0.0)

    with pytest.raises(ValidationError):
        TrafficConfig(group_arrival_probability=1.5)


def test_config_is_frozen() -> None:
    cfg = SimulationConfig()
    with pytest.raises(ValidationError):
        cfg.schema_version = "1.0"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        cfg.elevators.count = 8  # type: ignore[misc]


def test_config_hash_key_order_invariant_and_utf8_round_trip(tmp_path: Path) -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(name="מגדל אריאל", min_floor=-1, max_floor=12, lobby_floor=0),
        elevators=ElevatorsConfig(count=3, initial_floors=(-1, 0, 12)),
    )

    out_path = tmp_path / "עברית_config.json"
    cfg.to_json_file(out_path)
    loaded = SimulationConfig.from_json_file(out_path)
    assert loaded == cfg

    # Reorder top-level and nested keys and add extra whitespace
    raw = json.loads(out_path.read_text(encoding="utf-8"))
    reordered = {key: raw[key] for key in reversed(list(raw.keys()))}
    reordered["building"] = {
        key: raw["building"][key] for key in reversed(list(raw["building"].keys()))
    }
    reordered_path = tmp_path / "reordered.json"
    reordered_path.write_text(json.dumps(reordered, indent=4, ensure_ascii=False), encoding="utf-8")

    reloaded = SimulationConfig.from_json_file(reordered_path)
    assert reloaded == cfg
    assert len(cfg.config_hash()) == 64
    assert reloaded.config_hash() == cfg.config_hash()


def test_strict_int_and_whitespace_validation() -> None:
    assert BuildingConfig(name="  Ariel Tower  ").name == "Ariel Tower"

    with pytest.raises(ValidationError):
        BuildingConfig(name="   ")

    with pytest.raises(ValidationError):
        ElevatorsConfig(count=True)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        ElevatorsConfig(count=4.0)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        ElevatorsConfig(count=4, initial_floors=(True, 0, 0, 0))  # type: ignore[arg-type]


def test_config_hash_normalizes_null_vs_explicit_lobby_floors() -> None:
    implicit = SimulationConfig()
    explicit = SimulationConfig(elevators=ElevatorsConfig(initial_floors=(0, 0, 0, 0)))

    assert implicit.resolved_initial_floors() == explicit.resolved_initial_floors()
    assert implicit.config_hash() == explicit.config_hash()

