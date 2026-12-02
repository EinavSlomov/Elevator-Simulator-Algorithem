"""Scalable benchmark traffic generator and request I/O."""

from __future__ import annotations

from elevator_sim.generator.io import (
    REQUEST_CSV_HEADER,
    load_requests,
    load_requests_csv,
    load_requests_json,
    requests_to_csv_string,
    requests_to_json_dict,
    save_requests,
    save_requests_csv,
    save_requests_json,
)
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
    "REQUEST_CSV_HEADER",
    "RequestGenerator",
    "composite_wave_phase",
    "compute_fleet_scaling",
    "estimate_round_trip_time_s",
    "expected_group_size",
    "load_requests",
    "load_requests_csv",
    "load_requests_json",
    "max_profile_intensity_factor",
    "profile_intensity_factor",
    "requests_to_csv_string",
    "requests_to_json_dict",
    "save_requests",
    "save_requests_csv",
    "save_requests_json",
]
