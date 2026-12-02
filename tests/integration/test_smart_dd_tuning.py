import pytest

from elevator_sim.allocators import (
    FCFSAllocator,
    NearestElevatorAllocator,
    SCANLookAllocator,
    SmartDestinationDispatchAllocator,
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
from elevator_sim.core.models import CallRequest, CallState
from elevator_sim.generator import RequestGenerator


@pytest.mark.parametrize(
    ("elevator_count", "max_floor", "difficulty"),
    [
        (2, 10, TrafficDifficulty.NORMAL),
        (4, 14, TrafficDifficulty.HEAVY),
        (6, 18, TrafficDifficulty.HEAVY),
        (8, 22, TrafficDifficulty.EXTREME),
    ],
)
def test_smart_dd_dominates_all_baselines_across_2_4_6_8_fleet_sizes(
    elevator_count: int,
    max_floor: int,
    difficulty: TrafficDifficulty,
) -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=max_floor, lobby_floor=0),
        elevators=ElevatorsConfig(
            count=elevator_count,
            capacity_passengers=10,
            capacity_kg=800.0,
        ),
        simulation=SimulationSettings(
            dt_s=0.05,
            random_seed=42,
            drain_timeout_s=900.0,
        ),
        traffic=TrafficConfig(
            profile=TrafficProfile.STRESS_WAVE,
            difficulty=difficulty,
            duration_s=120.0,
            scale_with_elevators=True,
        ),
    )
    reqs = RequestGenerator(cfg).generate()

    smart_res = SimulationEngine(
        cfg, SmartDestinationDispatchAllocator(), reqs
    ).run_headless()
    fcfs_res = SimulationEngine(cfg, FCFSAllocator(), reqs).run_headless()
    near_res = SimulationEngine(cfg, NearestElevatorAllocator(), reqs).run_headless()
    scan_res = SimulationEngine(cfg, SCANLookAllocator(), reqs).run_headless()

    assert smart_res.unserved_requests == 0
    assert smart_res.completed_requests >= fcfs_res.completed_requests
    assert smart_res.completed_requests >= near_res.completed_requests
    assert smart_res.completed_requests >= scan_res.completed_requests
    assert smart_res.max_wait_time_s < cfg.simulation.drain_timeout_s
    assert smart_res.avg_total_time_s < fcfs_res.avg_total_time_s
    assert smart_res.avg_total_time_s < near_res.avg_total_time_s
    assert smart_res.avg_total_time_s < scan_res.avg_total_time_s


def test_smart_dd_grouping_bonus_does_not_starve_lone_interfloor_caller() -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=20, lobby_floor=0),
        elevators=ElevatorsConfig(
            count=3,
            capacity_passengers=10,
            capacity_kg=800.0,
            initial_floors=[0, 0, 2],
        ),
        simulation=SimulationSettings(dt_s=0.05, random_seed=7, drain_timeout_s=300.0),
    )

    requests: list[CallRequest] = []
    # Active lobby burst to 10th floor triggering strong destination grouping at t=0..11s
    for idx in range(1, 25):
        requests.append(
            CallRequest(
                id=idx,
                call_time=float((idx - 1) // 2),
                src=0,
                target=10,
                passenger_count=2,
                weight_kg=150.0,
            )
        )
    lone_call_id = 25
    requests.append(
        CallRequest(
            id=lone_call_id,
            call_time=1.0,
            src=18,
            target=3,
            passenger_count=1,
            weight_kg=75.0,
        )
    )

    engine = SimulationEngine(cfg, SmartDestinationDispatchAllocator(), requests)
    res = engine.run_headless()

    assert res.unserved_requests == 0
    assert res.completed_requests == len(requests)
    lone_done = next(r for r in engine._all_requests if r.id == lone_call_id)
    assert lone_done.state is CallState.COMPLETED
    assert lone_done.pickup_time is not None
    assert lone_done.dropoff_time is not None
    wait_s = lone_done.pickup_time - lone_done.call_time
    assert 0.0 <= wait_s < 120.0
    assert lone_done.dropoff_time < cfg.simulation.drain_timeout_s
