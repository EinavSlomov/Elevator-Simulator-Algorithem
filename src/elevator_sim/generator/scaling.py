"""Analytical fleet-throughput scaling and NHPP intensity curves."""

from __future__ import annotations

import math
from dataclasses import dataclass

from elevator_sim.core.config import (
    BuildingConfig,
    DoorsConfig,
    ElevatorsConfig,
    SimulationConfig,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)


@dataclass(frozen=True, slots=True)
class DifficultyParams:
    """Load factor and peak burst multiplier for a traffic difficulty tier."""

    load_factor: float
    peak_burst_factor: float


DIFFICULTY_PARAMS: dict[TrafficDifficulty, DifficultyParams] = {
    TrafficDifficulty.LIGHT: DifficultyParams(load_factor=0.40, peak_burst_factor=1.00),
    TrafficDifficulty.NORMAL: DifficultyParams(load_factor=0.65, peak_burst_factor=1.00),
    TrafficDifficulty.HEAVY: DifficultyParams(load_factor=0.85, peak_burst_factor=1.00),
    TrafficDifficulty.EXTREME: DifficultyParams(load_factor=1.10, peak_burst_factor=1.40 / 1.10),
}


@dataclass(frozen=True, slots=True)
class FleetScalingMetrics:
    """Analytical fleet capacity and calibrated arrival-rate parameters."""

    effective_elevators: int
    nominal_stops: int
    rtt_est_s: float
    fleet_capacity_pps: float
    difficulty_load_factor: float
    base_passenger_rate_pps: float
    expected_group_size: float
    base_call_rate_cps: float
    peak_multiplier: float
    max_call_rate_cps: float


def _validate_unit_interval(u: float) -> float:
    if (
        isinstance(u, bool)
        or not isinstance(u, (int, float))
        or not math.isfinite(u)
        or not (0.0 <= u <= 1.0)
    ):
        raise ValueError(f"Normalized time u must lie in [0.0, 1.0], got {u!r}")
    return float(u)


def estimate_round_trip_time_s(
    building: BuildingConfig,
    elevators: ElevatorsConfig,
    doors: DoorsConfig,
) -> float:
    """Estimate nominal elevator round-trip time (s) using trapezoidal/triangular kinematics."""
    floor_span = building.max_floor - building.min_floor
    shaft_height = floor_span * building.floor_height_m
    nominal_stops = min(floor_span, 4)
    n_legs = max(2, nominal_stops)
    d_leg = (2.0 * shaft_height) / n_legs

    v_max = elevators.max_speed_mps
    a_max = elevators.acceleration_mps2
    d_tri = (v_max * v_max) / a_max
    if d_leg >= d_tri:
        t_leg = (d_leg / v_max) + (v_max / a_max)
    else:
        t_leg = 2.0 * math.sqrt(d_leg / a_max)

    t_stop_avg = doors.open_time_s + doors.min_dwell_s + doors.close_time_s
    return n_legs * (t_leg + t_stop_avg)


def expected_group_size(traffic: TrafficConfig) -> float:
    """Return expected passengers per call E[G] for group-size rate calibration."""
    if traffic.max_group_size <= 1:
        return 1.0
    p_group = traffic.group_arrival_probability
    mean_multi_group = (2.0 + traffic.max_group_size) / 2.0
    return (1.0 - p_group) * 1.0 + p_group * mean_multi_group


def composite_wave_phase(u: float) -> tuple[TrafficProfile, float]:
    """Return active sub-profile and group-probability boost for STRESS_WAVE at u in [0, 1]."""
    _validate_unit_interval(u)
    if u < 0.35:
        return (TrafficProfile.MORNING_UP_PEAK, 1.0)
    if u < 0.70:
        return (TrafficProfile.LUNCH_TWO_WAY, 1.35)
    return (TrafficProfile.EVENING_DOWN_PEAK, 1.0)


def _base_intensity_factor(profile: TrafficProfile, u: float) -> float:
    if profile in (TrafficProfile.MORNING_UP_PEAK, TrafficProfile.EVENING_DOWN_PEAK):
        return 0.50 + math.exp(-(((u - 0.50) / 0.22) ** 2))
    if profile is TrafficProfile.LUNCH_TWO_WAY:
        return 0.70 + 0.60 * math.sin(math.pi * u)
    if profile is TrafficProfile.INTERFLOOR_RANDOM:
        return 1.00
    if profile is TrafficProfile.STRESS_WAVE:
        if u < 0.35:
            return 0.75 + 0.65 * math.sin(math.pi * u / 0.35)
        if u < 0.70:
            return 0.85 + 0.55 * math.sin(math.pi * (u - 0.35) / 0.35)
        return 0.85 + 0.75 * math.sin(math.pi * (u - 0.70) / 0.30)
    raise ValueError(f"Unsupported traffic profile: {profile!r}")


_BASE_PEAK_MULTIPLIERS: dict[TrafficProfile, float] = {
    TrafficProfile.MORNING_UP_PEAK: 1.50,
    TrafficProfile.EVENING_DOWN_PEAK: 1.50,
    TrafficProfile.LUNCH_TWO_WAY: 1.30,
    TrafficProfile.INTERFLOOR_RANDOM: 1.00,
    TrafficProfile.STRESS_WAVE: 1.60,
}


def profile_intensity_factor(
    profile: TrafficProfile,
    u: float,
    difficulty: TrafficDifficulty,
) -> float:
    """Evaluate NHPP call-rate multiplier m(u) at normalized time u in [0, 1]."""
    _validate_unit_interval(u)
    burst = DIFFICULTY_PARAMS[difficulty].peak_burst_factor
    return _base_intensity_factor(profile, u) * burst


def max_profile_intensity_factor(
    profile: TrafficProfile,
    difficulty: TrafficDifficulty,
) -> float:
    """Return exact analytical supremum of m(u) over u in [0, 1] for Lewis-Shedler thinning."""
    return _BASE_PEAK_MULTIPLIERS[profile] * DIFFICULTY_PARAMS[difficulty].peak_burst_factor


def compute_fleet_scaling(config: SimulationConfig) -> FleetScalingMetrics:
    """Compute fleet-scaled throughput and arrival-rate metrics for a SimulationConfig."""
    floor_span = config.building.max_floor - config.building.min_floor
    nominal_stops = min(floor_span, 4)
    rtt_est_s = estimate_round_trip_time_s(
        config.building,
        config.elevators,
        config.doors,
    )

    effective_elevators = (
        config.elevators.count if config.traffic.scale_with_elevators else 1
    )
    fleet_capacity_pps = (
        effective_elevators * config.elevators.capacity_passengers
    ) / rtt_est_s

    diff_params = DIFFICULTY_PARAMS[config.traffic.difficulty]
    base_passenger_rate_pps = diff_params.load_factor * fleet_capacity_pps
    exp_group = expected_group_size(config.traffic)
    base_call_rate_cps = base_passenger_rate_pps / exp_group
    peak_multiplier = max_profile_intensity_factor(
        config.traffic.profile,
        config.traffic.difficulty,
    )
    max_call_rate_cps = base_call_rate_cps * peak_multiplier

    return FleetScalingMetrics(
        effective_elevators=effective_elevators,
        nominal_stops=nominal_stops,
        rtt_est_s=rtt_est_s,
        fleet_capacity_pps=fleet_capacity_pps,
        difficulty_load_factor=diff_params.load_factor,
        base_passenger_rate_pps=base_passenger_rate_pps,
        expected_group_size=exp_group,
        base_call_rate_cps=base_call_rate_cps,
        peak_multiplier=peak_multiplier,
        max_call_rate_cps=max_call_rate_cps,
    )
