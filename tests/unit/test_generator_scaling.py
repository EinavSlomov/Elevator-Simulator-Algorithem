import math
from pathlib import Path

import pytest

from elevator_sim.core.config import (
    BuildingConfig,
    DoorsConfig,
    ElevatorsConfig,
    SimulationConfig,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.generator.scaling import (
    DIFFICULTY_PARAMS,
    composite_wave_phase,
    compute_fleet_scaling,
    estimate_round_trip_time_s,
    expected_group_size,
    max_profile_intensity_factor,
    profile_intensity_factor,
)

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


def test_rtt_est_matches_trapezoidal_and_short_triangular_buildings() -> None:
    default_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    default_rtt = estimate_round_trip_time_s(
        default_cfg.building, default_cfg.elevators, default_cfg.doors
    )
    assert default_rtt == pytest.approx(70.4, rel=1e-6)

    short_building = BuildingConfig(min_floor=0, max_floor=1, floor_height_m=3.5, lobby_floor=0)
    short_elevators = ElevatorsConfig(
        count=1,
        capacity_passengers=8,
        capacity_kg=640.0,
        max_speed_mps=2.5,
        acceleration_mps2=1.0,
    )
    doors = DoorsConfig()
    short_rtt = estimate_round_trip_time_s(short_building, short_elevators, doors)
    expected_short_t_leg = 2.0 * math.sqrt(3.5 / 1.0)
    expected_t_stop = doors.open_time_s + doors.min_dwell_s + doors.close_time_s
    assert short_rtt == pytest.approx(2.0 * (expected_short_t_leg + expected_t_stop), rel=1e-6)


def test_fleet_capacity_scales_linearly_with_elevators_and_respects_flag() -> None:
    base_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")

    metrics_by_count = {}
    for count in (2, 4, 8):
        cfg = base_cfg.model_copy(
            update={
                "elevators": base_cfg.elevators.model_copy(
                    update={"count": count, "initial_floors": None}
                )
            }
        )
        metrics_by_count[count] = compute_fleet_scaling(cfg)

    assert metrics_by_count[2].effective_elevators == 2
    assert metrics_by_count[4].effective_elevators == 4
    assert metrics_by_count[8].effective_elevators == 8

    assert metrics_by_count[4].fleet_capacity_pps == pytest.approx(
        2.0 * metrics_by_count[2].fleet_capacity_pps, rel=1e-9
    )
    assert metrics_by_count[8].fleet_capacity_pps == pytest.approx(
        2.0 * metrics_by_count[4].fleet_capacity_pps, rel=1e-9
    )
    assert metrics_by_count[4].base_call_rate_cps == pytest.approx(
        2.0 * metrics_by_count[2].base_call_rate_cps, rel=1e-9
    )
    assert metrics_by_count[8].base_call_rate_cps == pytest.approx(
        2.0 * metrics_by_count[4].base_call_rate_cps, rel=1e-9
    )

    unscaled_cfg = base_cfg.model_copy(
        update={
            "elevators": base_cfg.elevators.model_copy(update={"count": 6, "initial_floors": None}),
            "traffic": base_cfg.traffic.model_copy(update={"scale_with_elevators": False}),
        }
    )
    unscaled = compute_fleet_scaling(unscaled_cfg)
    assert unscaled.effective_elevators == 1
    assert unscaled.fleet_capacity_pps == pytest.approx(
        metrics_by_count[2].fleet_capacity_pps / 2.0, rel=1e-9
    )


def test_difficulty_ordering_and_expected_group_calibration() -> None:
    base_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")

    pax_rates = {}
    for diff in (
        TrafficDifficulty.LIGHT,
        TrafficDifficulty.NORMAL,
        TrafficDifficulty.HEAVY,
        TrafficDifficulty.EXTREME,
    ):
        cfg = base_cfg.model_copy(
            update={"traffic": base_cfg.traffic.model_copy(update={"difficulty": diff})}
        )
        m = compute_fleet_scaling(cfg)
        pax_rates[diff] = m.base_passenger_rate_pps
        assert m.difficulty_load_factor == DIFFICULTY_PARAMS[diff].load_factor

    assert (
        pax_rates[TrafficDifficulty.LIGHT]
        < pax_rates[TrafficDifficulty.NORMAL]
        < pax_rates[TrafficDifficulty.HEAVY]
        < pax_rates[TrafficDifficulty.EXTREME]
    )

    for max_group in (1, 4):
        for group_prob in (0.0, 0.25, 1.0):
            traffic = TrafficConfig(
                max_group_size=max_group,
                group_arrival_probability=group_prob,
            )
            cfg = base_cfg.model_copy(update={"traffic": traffic})
            m = compute_fleet_scaling(cfg)
            exp_g = expected_group_size(traffic)
            assert m.expected_group_size == pytest.approx(exp_g, rel=1e-9)
            assert m.base_call_rate_cps * exp_g == pytest.approx(
                m.base_passenger_rate_pps, rel=1e-9
            )


def test_intensity_curves_bounded_by_analytical_upper_bound() -> None:
    grid = [i / 1000.0 for i in range(1001)]
    for profile in TrafficProfile:
        for diff in TrafficDifficulty:
            upper = max_profile_intensity_factor(profile, diff)
            values = [profile_intensity_factor(profile, u, diff) for u in grid]
            assert all(0.0 < val <= upper + 1e-12 for val in values)
            assert max(values) == pytest.approx(upper, rel=1e-4)

    morning_vals = [
        profile_intensity_factor(TrafficProfile.MORNING_UP_PEAK, u, TrafficDifficulty.NORMAL)
        for u in grid
    ]
    peak_u = grid[morning_vals.index(max(morning_vals))]
    assert 0.33 <= peak_u <= 0.67

    assert composite_wave_phase(0.10)[0] is TrafficProfile.MORNING_UP_PEAK
    assert composite_wave_phase(0.50)[0] is TrafficProfile.LUNCH_TWO_WAY
    assert composite_wave_phase(0.85)[0] is TrafficProfile.EVENING_DOWN_PEAK
    assert composite_wave_phase(0.50)[1] > composite_wave_phase(0.10)[1]

    with pytest.raises(ValueError):
        profile_intensity_factor(TrafficProfile.STRESS_WAVE, -0.01, TrafficDifficulty.NORMAL)
    with pytest.raises(ValueError):
        profile_intensity_factor(TrafficProfile.STRESS_WAVE, True, TrafficDifficulty.NORMAL)
    with pytest.raises(ValueError):
        composite_wave_phase(1.01)
    with pytest.raises(ValueError):
        composite_wave_phase(False)
