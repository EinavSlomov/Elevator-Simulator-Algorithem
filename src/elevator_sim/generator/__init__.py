"""Scalable benchmark traffic generator and request I/O."""

from __future__ import annotations

from elevator_sim.generator.request_generator import RequestGenerator
from elevator_sim.generator.scaling import (
    DIFFICULTY_PARAMS,
    DifficultyParams,
    FleetScalingMetrics,
    composite_wave_phase,
    compute_fleet_scaling,
    estimate_round_trip_time_s,
    expected_group_size,
    max_profile_intensity_factor,
    profile_intensity_factor,
)

__all__ = [
    "DIFFICULTY_PARAMS",
    "DifficultyParams",
    "FleetScalingMetrics",
    "RequestGenerator",
    "composite_wave_phase",
    "compute_fleet_scaling",
    "estimate_round_trip_time_s",
    "expected_group_size",
    "max_profile_intensity_factor",
    "profile_intensity_factor",
]
