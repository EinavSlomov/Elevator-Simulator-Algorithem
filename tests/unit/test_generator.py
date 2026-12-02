import random
from pathlib import Path

import pytest

from elevator_sim.core.building import Building
from elevator_sim.core.config import (
    BuildingConfig,
    ElevatorsConfig,
    SimulationConfig,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.generator.request_generator import RequestGenerator

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


def test_generator_deterministic_and_isolated_from_global_rng() -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    gen = RequestGenerator(cfg)

    random.seed(12345)
    expected_global_draws = [random.random() for _ in range(5)]

    random.seed(12345)
    reqs_a = gen.generate()
    global_after_a = [random.random() for _ in range(5)]
    assert global_after_a == expected_global_draws

    reqs_b = gen.generate()
    assert reqs_a == reqs_b
    assert len(reqs_a) > 0

    reqs_override = gen.generate(seed=999)
    assert reqs_override != reqs_a
    assert reqs_override == gen.generate(seed=999)

    summary = gen.summary()
    assert summary["seed"] == cfg.simulation.random_seed
    assert summary["profile"] == cfg.traffic.profile.value
    assert summary["duration_s"] == cfg.traffic.duration_s
    assert summary["scaling_metrics"]["effective_elevators"] == 4


def test_scaling_monotonicity_across_elevator_counts() -> None:
    base_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    totals_by_count: dict[int, int] = {}

    for count in (2, 4, 8):
        cfg = base_cfg.model_copy(
            update={
                "elevators": base_cfg.elevators.model_copy(
                    update={"count": count, "initial_floors": None}
                ),
                "traffic": base_cfg.traffic.model_copy(
                    update={
                        "profile": TrafficProfile.INTERFLOOR_RANDOM,
                        "difficulty": TrafficDifficulty.NORMAL,
                        "duration_s": 300.0,
                        "scale_with_elevators": True,
                    }
                ),
            }
        )
        gen = RequestGenerator(cfg)
        totals_by_count[count] = sum(
            sum(r.passenger_count for r in gen.generate(seed=s)) for s in (1, 2, 3)
        )

    assert totals_by_count[2] < totals_by_count[4] < totals_by_count[8]

    unscaled_totals: dict[int, list[int]] = {}
    for count in (2, 8):
        cfg = base_cfg.model_copy(
            update={
                "elevators": base_cfg.elevators.model_copy(
                    update={"count": count, "initial_floors": None}
                ),
                "traffic": base_cfg.traffic.model_copy(
                    update={"scale_with_elevators": False}
                ),
            }
        )
        reqs = RequestGenerator(cfg).generate(seed=77)
        unscaled_totals[count] = [r.passenger_count for r in reqs]

    assert unscaled_totals[2] == unscaled_totals[8]


def test_all_five_profiles_statistical_characteristics() -> None:
    base_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    lobby = base_cfg.building.lobby_floor
    duration = 900.0

    def run_profile(profile: TrafficProfile) -> list:
        cfg = base_cfg.model_copy(
            update={
                "traffic": base_cfg.traffic.model_copy(
                    update={
                        "profile": profile,
                        "difficulty": TrafficDifficulty.NORMAL,
                        "duration_s": duration,
                    }
                )
            }
        )
        return RequestGenerator(cfg).generate(seed=42)

    morning = run_profile(TrafficProfile.MORNING_UP_PEAK)
    assert sum(1 for r in morning if r.src == lobby) / len(morning) >= 0.75

    evening = run_profile(TrafficProfile.EVENING_DOWN_PEAK)
    assert sum(1 for r in evening if r.target == lobby) / len(evening) >= 0.75

    lunch = run_profile(TrafficProfile.LUNCH_TWO_WAY)
    assert sum(1 for r in lunch if r.src == lobby) / len(lunch) >= 0.25
    assert sum(1 for r in lunch if r.target == lobby) / len(lunch) >= 0.25

    interfloor = run_profile(TrafficProfile.INTERFLOOR_RANDOM)
    assert len({r.src for r in interfloor}) >= 5
    assert len({r.target for r in interfloor}) >= 5

    wave = run_profile(TrafficProfile.STRESS_WAVE)
    early = [r for r in wave if r.call_time < 0.35 * duration]
    late = [r for r in wave if r.call_time >= 0.70 * duration]
    assert sum(1 for r in early if r.src == lobby) > sum(
        1 for r in early if r.target == lobby
    )
    assert sum(1 for r in late if r.target == lobby) > sum(
        1 for r in late if r.src == lobby
    )


def test_two_floor_and_basement_buildings_preserve_all_invariants() -> None:
    two_floor_base = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=1, floor_height_m=3.5, lobby_floor=0),
        elevators=ElevatorsConfig(count=2, capacity_passengers=8, capacity_kg=640.0),
        traffic=TrafficConfig(duration_s=180.0, difficulty=TrafficDifficulty.HEAVY),
    )
    for profile in TrafficProfile:
        cfg = two_floor_base.model_copy(
            update={"traffic": two_floor_base.traffic.model_copy(update={"profile": profile})}
        )
        bldg = Building(cfg)
        reqs = RequestGenerator(cfg).generate(seed=17)
        assert len(reqs) > 0
        for idx, req in enumerate(reqs, start=1):
            assert req.id == idx
            assert req.src in {0, 1}
            assert req.target in {0, 1}
            assert req.src != req.target
            assert 0.0 <= req.call_time < cfg.traffic.duration_s
            bldg.validate_request(req)

    basement_cfg = SimulationConfig(
        building=BuildingConfig(min_floor=-2, max_floor=10, floor_height_m=3.5, lobby_floor=0),
        elevators=ElevatorsConfig(count=4, capacity_passengers=10, capacity_kg=800.0),
        traffic=TrafficConfig(
            profile=TrafficProfile.STRESS_WAVE,
            difficulty=TrafficDifficulty.HEAVY,
            duration_s=360.0,
        ),
    )
    basement_bldg = Building(basement_cfg)
    basement_reqs = RequestGenerator(basement_cfg).generate(seed=2026)
    seen_floors = {r.src for r in basement_reqs} | {r.target for r in basement_reqs}
    assert -2 in seen_floors
    assert -1 in seen_floors

    prev_time = -1.0
    for idx, req in enumerate(basement_reqs, start=1):
        assert req.id == idx
        assert req.call_time >= prev_time
        prev_time = req.call_time
        basement_bldg.validate_request(req)


def test_tight_weight_cap_and_short_zero_std_configs() -> None:
    tight_cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=4, capacity_passengers=4, capacity_kg=300.0),
        traffic=TrafficConfig(
            profile=TrafficProfile.STRESS_WAVE,
            difficulty=TrafficDifficulty.EXTREME,
            duration_s=600.0,
            avg_passenger_weight_kg=75.0,
            weight_std_kg=25.0,
            group_arrival_probability=1.0,
            max_group_size=4,
        ),
    )
    tight_bldg = Building(tight_cfg)
    tight_reqs = RequestGenerator(tight_cfg).generate(seed=88)
    assert len(tight_reqs) > 0
    for req in tight_reqs:
        assert 0.0 < req.weight_kg <= tight_cfg.elevators.capacity_kg
        tight_bldg.validate_request(req)

    short_zero_std_cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=5, lobby_floor=0),
        elevators=ElevatorsConfig(count=2, capacity_passengers=8, capacity_kg=640.0),
        traffic=TrafficConfig(
            profile=TrafficProfile.INTERFLOOR_RANDOM,
            difficulty=TrafficDifficulty.NORMAL,
            duration_s=1.0,
            avg_passenger_weight_kg=70.0,
            weight_std_kg=0.0,
            group_arrival_probability=0.0,
            max_group_size=1,
        ),
    )
    short_bldg = Building(short_zero_std_cfg)
    short_reqs = RequestGenerator(short_zero_std_cfg).generate(seed=3)
    for req in short_reqs:
        assert req.passenger_count == 1
        assert req.weight_kg == 70.0
        assert 0.0 <= req.call_time < 1.0
        short_bldg.validate_request(req)


def test_weight_rounding_never_exceeds_fractional_capacity_kg_or_rounds_to_zero() -> None:
    fractional_cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=5, lobby_floor=0),
        elevators=ElevatorsConfig(count=2, capacity_passengers=4, capacity_kg=299.996),
        traffic=TrafficConfig(
            difficulty=TrafficDifficulty.EXTREME,
            duration_s=120.0,
            avg_passenger_weight_kg=74.99,
            weight_std_kg=25.0,
            group_arrival_probability=1.0,
            max_group_size=4,
        ),
    )
    fractional_bldg = Building(fractional_cfg)
    fractional_reqs = RequestGenerator(fractional_cfg).generate(seed=1)
    assert len(fractional_reqs) > 0
    for req in fractional_reqs:
        assert 0.0 < req.weight_kg <= 299.996
        fractional_bldg.validate_request(req)

    tiny_cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=3, lobby_floor=0),
        elevators=ElevatorsConfig(count=1, capacity_passengers=2, capacity_kg=0.004),
        traffic=TrafficConfig(
            duration_s=120.0,
            avg_passenger_weight_kg=0.001,
            weight_std_kg=0.0,
            group_arrival_probability=0.0,
            max_group_size=1,
        ),
    )
    tiny_bldg = Building(tiny_cfg)
    tiny_reqs = RequestGenerator(tiny_cfg).generate(seed=2)
    assert len(tiny_reqs) > 0
    for req in tiny_reqs:
        assert 0.0 < req.weight_kg <= 0.004
        tiny_bldg.validate_request(req)


def test_seed_validation_rejects_bool_and_summary_supports_seed_override() -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    gen = RequestGenerator(cfg)

    with pytest.raises(ValueError):
        gen.generate(seed=True)
    with pytest.raises(ValueError):
        gen.generate(seed="42")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        gen.summary(seed=False)

    assert gen.summary()["seed"] == cfg.simulation.random_seed
    assert gen.summary(seed=999)["seed"] == 999


def test_empirical_passenger_rate_calibrates_with_group_size() -> None:
    cal_cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=4, capacity_passengers=10, capacity_kg=800.0),
        traffic=TrafficConfig(
            profile=TrafficProfile.INTERFLOOR_RANDOM,
            difficulty=TrafficDifficulty.NORMAL,
            duration_s=1000.0,
            group_arrival_probability=1.0,
            max_group_size=4,
        ),
    )
    gen = RequestGenerator(cal_cfg)
    tot_pax = sum(
        sum(r.passenger_count for r in gen.generate(seed=seed))
        for seed in range(1, 6)
    )
    emp_pps = tot_pax / 5000.0
    ratio = emp_pps / gen.scaling_metrics.base_passenger_rate_pps
    assert 0.85 <= ratio <= 1.15
