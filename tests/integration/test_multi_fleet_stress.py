import math
import warnings

import pytest

from elevator_sim.allocators import (
    InvalidStopQueueOverrideWarning,
    SmartDestinationDispatchAllocator,
    get_builtin_allocator,
)
from elevator_sim.core.config import (
    BuildingConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.core.engine import SimulationEngine
from elevator_sim.core.models import ElevatorState
from elevator_sim.generator import RequestGenerator


def _make_fleet_config(
    *,
    elevators: int,
    min_floor: int,
    max_floor: int,
    lobby_floor: int,
    profile: TrafficProfile,
    difficulty: TrafficDifficulty,
    duration_s: float,
    seed: int,
    drain_timeout_s: float = 900.0,
) -> SimulationConfig:
    return SimulationConfig(
        building=BuildingConfig(
            min_floor=min_floor,
            max_floor=max_floor,
            lobby_floor=lobby_floor,
        ),
        elevators=ElevatorsConfig(
            count=elevators,
            capacity_passengers=10,
            capacity_kg=800.0,
        ),
        simulation=SimulationSettings(
            dt_s=0.05,
            random_seed=seed,
            drain_timeout_s=drain_timeout_s,
        ),
        traffic=TrafficConfig(
            profile=profile,
            difficulty=difficulty,
            duration_s=duration_s,
            scale_with_elevators=True,
        ),
    )


@pytest.mark.parametrize(
    "difficulty",
    [TrafficDifficulty.HEAVY, TrafficDifficulty.EXTREME],
)
def test_multi_fleet_2_4_6_8_elevators_heavy_and_extreme_zero_stranding(
    difficulty: TrafficDifficulty,
) -> None:
    fleet_floors = {2: 10, 4: 14, 6: 18, 8: 22}
    demands: list[int] = []

    for elevator_count, max_floor in fleet_floors.items():
        cfg = _make_fleet_config(
            elevators=elevator_count,
            min_floor=0,
            max_floor=max_floor,
            lobby_floor=0,
            profile=TrafficProfile.STRESS_WAVE,
            difficulty=difficulty,
            duration_s=120.0,
            seed=42,
            drain_timeout_s=900.0,
        )
        reqs = RequestGenerator(cfg).generate()
        assert len(reqs) > 0
        demands.append(sum(req.passenger_count for req in reqs))

        engine = SimulationEngine(cfg, SmartDestinationDispatchAllocator(), reqs)
        res = engine.run_headless()

        assert res.total_requests == len(reqs)
        assert res.completed_requests == res.total_requests
        assert res.unserved_requests == 0
        assert math.isfinite(res.max_wait_time_s)
        assert 0.0 <= res.max_wait_time_s < cfg.simulation.drain_timeout_s
        assert res.total_door_reopens >= 0

        for elev in engine.building.elevators:
            assert elev.state is ElevatorState.IDLE
            assert elev.door_open_ratio == 0.0
            assert len(elev.stop_queue) == 0
            assert len(elev.onboard) == 0
            assert len(elev.assigned_waiting) == 0

    assert demands == sorted(demands)
    assert len(set(demands)) == len(fleet_floors)


@pytest.mark.parametrize("elevator_count", [4, 8])
@pytest.mark.parametrize("profile", list(TrafficProfile))
@pytest.mark.parametrize("allocator_slug", ["fcfs", "nearest", "scan", "smart_dd"])
def test_multi_fleet_all_profiles_4_and_8_elevators_complete_without_warnings(
    elevator_count: int,
    profile: TrafficProfile,
    allocator_slug: str,
) -> None:
    max_floor = 12 if elevator_count == 4 else 20
    cfg = _make_fleet_config(
        elevators=elevator_count,
        min_floor=-1,
        max_floor=max_floor,
        lobby_floor=0,
        profile=profile,
        difficulty=TrafficDifficulty.HEAVY,
        duration_s=60.0,
        seed=101,
        drain_timeout_s=900.0,
    )
    reqs = RequestGenerator(cfg).generate()
    allocator = get_builtin_allocator(allocator_slug)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        engine = SimulationEngine(cfg, allocator, reqs)
        res = engine.run_headless()

    override_warnings = [
        item for item in caught if issubclass(item.category, InvalidStopQueueOverrideWarning)
    ]
    assert override_warnings == []
    assert res.unserved_requests == 0
    assert res.completed_requests == len(reqs)
    assert res.warnings_count == 0
    for elev in engine.building.elevators:
        assert elev.state is ElevatorState.IDLE
        assert elev.door_open_ratio == 0.0


def test_seeded_multi_fleet_fuzz_invariants() -> None:
    scenarios: list[tuple[int, int, int, int, int, TrafficDifficulty, TrafficProfile]] = [
        (7, -2, 6, 0, 2, TrafficDifficulty.LIGHT, TrafficProfile.MORNING_UP_PEAK),
        (19, 0, 12, 0, 4, TrafficDifficulty.NORMAL, TrafficProfile.EVENING_DOWN_PEAK),
        (42, -1, 16, 0, 6, TrafficDifficulty.HEAVY, TrafficProfile.LUNCH_TWO_WAY),
        (73, 0, 22, 0, 8, TrafficDifficulty.EXTREME, TrafficProfile.STRESS_WAVE),
        (101, -3, 10, 0, 4, TrafficDifficulty.HEAVY, TrafficProfile.INTERFLOOR_RANDOM),
        (256, 0, 14, 0, 6, TrafficDifficulty.NORMAL, TrafficProfile.MORNING_UP_PEAK),
        (512, -1, 8, 0, 2, TrafficDifficulty.EXTREME, TrafficProfile.LUNCH_TWO_WAY),
        (999, -2, 20, 0, 8, TrafficDifficulty.HEAVY, TrafficProfile.STRESS_WAVE),
    ]

    for seed, min_floor, max_floor, lobby_floor, elevators, difficulty, profile in scenarios:
        cfg = _make_fleet_config(
            elevators=elevators,
            min_floor=min_floor,
            max_floor=max_floor,
            lobby_floor=lobby_floor,
            profile=profile,
            difficulty=difficulty,
            duration_s=75.0,
            seed=seed,
            drain_timeout_s=900.0,
        )
        reqs = RequestGenerator(cfg).generate()
        assert len(reqs) > 0

        engine = SimulationEngine(cfg, SmartDestinationDispatchAllocator(), reqs)
        res = engine.run_headless()

        assert res.unserved_requests == 0
        assert res.completed_requests == len(reqs)

        total_pax = sum(req.passenger_count for req in reqs)
        total_boarded = sum(ev.boarded for ev in engine.recorder.stop_events)
        total_alighted = sum(ev.alighted for ev in engine.recorder.stop_events)
        assert total_boarded == total_pax
        assert total_alighted == total_pax

        non_negative_metrics = (
            res.avg_wait_time_s,
            res.p50_wait_time_s,
            res.p95_wait_time_s,
            res.max_wait_time_s,
            res.avg_ride_time_s,
            res.p95_ride_time_s,
            res.max_ride_time_s,
            res.avg_total_time_s,
            res.p95_total_time_s,
            res.max_total_time_s,
            res.throughput_req_per_min,
            res.total_distance_m,
            res.compute_time_ms,
        )
        for metric in non_negative_metrics:
            assert math.isfinite(metric)
            assert metric >= 0.0

        for call_ev in engine.recorder.call_events:
            assert math.isfinite(call_ev.time_s)
            assert call_ev.time_s >= 0.0

        for stop_ev in engine.recorder.stop_events:
            assert math.isfinite(stop_ev.time_s)
            assert stop_ev.time_s >= 0.0
