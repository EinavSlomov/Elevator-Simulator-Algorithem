"""Deterministic Lewis-Shedler NHPP elevator request generator."""

from __future__ import annotations

import math
import random
from dataclasses import asdict
from typing import Any

from elevator_sim.core.config import SimulationConfig, TrafficProfile
from elevator_sim.core.models import CallRequest
from elevator_sim.generator.scaling import (
    FleetScalingMetrics,
    composite_wave_phase,
    compute_fleet_scaling,
    estimate_round_trip_time_s,
    profile_intensity_factor,
)

__all__ = [
    "FleetScalingMetrics",
    "RequestGenerator",
    "compute_fleet_scaling",
    "estimate_round_trip_time_s",
]

# (p_from_lobby, p_to_lobby, p_interfloor)
_OD_MIX_WEIGHTS: dict[TrafficProfile, tuple[float, float, float]] = {
    TrafficProfile.MORNING_UP_PEAK: (0.85, 0.05, 0.10),
    TrafficProfile.EVENING_DOWN_PEAK: (0.05, 0.85, 0.10),
    TrafficProfile.LUNCH_TWO_WAY: (0.40, 0.40, 0.20),
}


class RequestGenerator:
    """Deterministic Non-Homogeneous Poisson Process benchmark call generator."""

    def __init__(self, config: SimulationConfig) -> None:
        self.config = config
        self.scaling_metrics: FleetScalingMetrics = compute_fleet_scaling(config)
        self._lobby_floor: int = config.building.lobby_floor
        self._all_floors: tuple[int, ...] = tuple(
            range(config.building.min_floor, config.building.max_floor + 1)
        )
        self._non_lobby_floors: tuple[int, ...] = tuple(
            floor for floor in self._all_floors if floor != self._lobby_floor
        )

    def _resolve_seed(self, seed: int | None) -> int:
        if seed is None:
            return self.config.simulation.random_seed
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError(f"seed must be an int or None, got {seed!r}")
        return seed

    def generate(self, seed: int | None = None) -> list[CallRequest]:
        """Generate chronologically sorted CallRequest instances for this configuration."""
        effective_seed = self._resolve_seed(seed)
        rng = random.Random(effective_seed)
        timestamps = self._sample_arrival_times(rng)
        if not timestamps:
            return []

        traffic = self.config.traffic
        duration_s = traffic.duration_s
        requests: list[CallRequest] = []
        for idx, call_time in enumerate(timestamps, start=1):
            u = min(1.0, max(0.0, call_time / duration_s))
            if traffic.profile is TrafficProfile.STRESS_WAVE:
                active_profile, group_boost = composite_wave_phase(u)
            else:
                active_profile, group_boost = traffic.profile, 1.0

            passenger_count = self._sample_group_size(rng, group_boost)
            weight_kg = self._sample_group_weight_kg(rng, passenger_count)
            src, target = self._sample_od_pair(rng, active_profile)
            requests.append(
                CallRequest(
                    id=idx,
                    call_time=call_time,
                    src=src,
                    target=target,
                    passenger_count=passenger_count,
                    weight_kg=weight_kg,
                )
            )
        return requests

    def summary(self, seed: int | None = None) -> dict[str, Any]:
        """Return seed, scaling metrics, profile, and duration metadata for UI/benchmarks."""
        return {
            "seed": self._resolve_seed(seed),
            "profile": self.config.traffic.profile.value,
            "difficulty": self.config.traffic.difficulty.value,
            "duration_s": self.config.traffic.duration_s,
            "scale_with_elevators": self.config.traffic.scale_with_elevators,
            "scaling_metrics": asdict(self.scaling_metrics),
        }

    def _sample_arrival_times(self, rng: random.Random) -> list[float]:
        """Sample non-decreasing call timestamps via Lewis-Shedler NHPP thinning."""
        duration_s = self.config.traffic.duration_s
        lambda_max = self.scaling_metrics.max_call_rate_cps
        base_rate = self.scaling_metrics.base_call_rate_cps
        if duration_s <= 0.0 or lambda_max <= 0.0:
            return []

        profile = self.config.traffic.profile
        difficulty = self.config.traffic.difficulty
        max_ts = max(0.0, round(duration_s - 1e-4, 4))

        timestamps: list[float] = []
        t = 0.0
        prev_t_q = 0.0
        while True:
            t += -math.log(max(1.0 - rng.random(), 1e-12)) / lambda_max
            if t >= duration_s:
                break
            u = t / duration_s
            instant_rate = base_rate * profile_intensity_factor(profile, u, difficulty)
            if rng.random() <= (instant_rate / lambda_max):
                t_q = min(max(0.0, round(t, 4)), max_ts)
                if t_q < prev_t_q:
                    t_q = prev_t_q
                prev_t_q = t_q
                timestamps.append(t_q)
        return timestamps

    def _sample_group_size(self, rng: random.Random, group_boost: float) -> int:
        traffic = self.config.traffic
        p_group = min(1.0, traffic.group_arrival_probability * group_boost)
        if traffic.max_group_size > 1 and rng.random() < p_group:
            return rng.randint(2, traffic.max_group_size)
        return 1

    def _sample_group_weight_kg(self, rng: random.Random, passenger_count: int) -> float:
        traffic = self.config.traffic
        avg_w = traffic.avg_passenger_weight_kg
        std_w = traffic.weight_std_kg
        min_person_w = min(20.0, avg_w * 0.4)
        if std_w > 0.0:
            raw_w = sum(
                max(min_person_w, rng.gauss(avg_w, std_w))
                for _ in range(passenger_count)
            )
        else:
            raw_w = avg_w * passenger_count
        clamped = min(raw_w, self.config.elevators.capacity_kg)
        rounded = round(clamped, 2)
        if rounded <= 0.0 or rounded > self.config.elevators.capacity_kg:
            return clamped
        return rounded

    def _pick_distinct_pair(
        self, rng: random.Random, floors: tuple[int, ...]
    ) -> tuple[int, int]:
        if len(floors) < 2:
            raise ValueError("At least two distinct floors are required to sample an OD pair")
        src, target = rng.sample(floors, 2)
        return src, target

    def _sample_from_lobby(self, rng: random.Random) -> tuple[int, int]:
        return (self._lobby_floor, rng.choice(self._non_lobby_floors))

    def _sample_to_lobby(self, rng: random.Random) -> tuple[int, int]:
        return (rng.choice(self._non_lobby_floors), self._lobby_floor)

    def _sample_interfloor(self, rng: random.Random) -> tuple[int, int]:
        if len(self._non_lobby_floors) >= 2:
            return self._pick_distinct_pair(rng, self._non_lobby_floors)
        if rng.random() < 0.5:
            return self._sample_from_lobby(rng)
        return self._sample_to_lobby(rng)

    def _sample_od_pair(
        self, rng: random.Random, profile: TrafficProfile
    ) -> tuple[int, int]:
        if profile is TrafficProfile.INTERFLOOR_RANDOM:
            return self._pick_distinct_pair(rng, self._all_floors)

        weights = _OD_MIX_WEIGHTS.get(profile)
        if weights is None:
            raise ValueError(f"Unsupported active OD profile: {profile!r}")

        p_from, p_to, _ = weights
        draw = rng.random()
        if draw < p_from:
            return self._sample_from_lobby(rng)
        if draw < p_from + p_to:
            return self._sample_to_lobby(rng)
        return self._sample_interfloor(rng)
