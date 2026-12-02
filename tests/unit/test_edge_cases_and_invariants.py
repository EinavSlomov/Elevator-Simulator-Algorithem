import math

import pytest

from elevator_sim.allocators import SmartDestinationDispatchAllocator, get_builtin_allocator
from elevator_sim.core.config import (
    BuildingConfig,
    DoorsConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
    TrafficConfig,
)
from elevator_sim.core.engine import SimulationEngine
from elevator_sim.core.models import CallRequest, CallState, ElevatorState


@pytest.mark.parametrize("allocator_slug", ["fcfs", "nearest", "scan", "smart_dd"])
@pytest.mark.parametrize(
    ("min_floor", "max_floor", "lobby_floor", "requests"),
    [
        (
            0,
            1,
            0,
            [
                CallRequest(id=1, call_time=0.0, src=0, target=1, passenger_count=2),
                CallRequest(id=2, call_time=1.0, src=1, target=0, passenger_count=1),
                CallRequest(id=3, call_time=2.5, src=0, target=1, passenger_count=3),
            ],
        ),
        (
            -3,
            -1,
            -1,
            [
                CallRequest(id=1, call_time=0.0, src=-3, target=-1, passenger_count=1),
                CallRequest(id=2, call_time=0.5, src=-1, target=-3, passenger_count=2),
                CallRequest(id=3, call_time=1.5, src=-2, target=-1, passenger_count=1),
            ],
        ),
    ],
)
def test_minimal_two_floor_and_negative_only_shafts_serve_all_calls(
    allocator_slug: str,
    min_floor: int,
    max_floor: int,
    lobby_floor: int,
    requests: list[CallRequest],
) -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(
            min_floor=min_floor,
            max_floor=max_floor,
            lobby_floor=lobby_floor,
        ),
        elevators=ElevatorsConfig(
            count=2,
            capacity_passengers=6,
            capacity_kg=600.0,
            initial_floors=[lobby_floor, min_floor],
        ),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=180.0),
    )
    engine = SimulationEngine(cfg, get_builtin_allocator(allocator_slug), requests)
    res = engine.run_headless()

    assert res.unserved_requests == 0
    assert res.completed_requests == len(requests)
    for elev in engine.building.elevators:
        assert elev.state is ElevatorState.IDLE
        assert elev.door_open_ratio == 0.0
        assert min_floor <= elev.nearest_floor() <= max_floor


def test_weight_capacity_cap_triggers_overflow_before_passenger_count_cap() -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=8, lobby_floor=0),
        elevators=ElevatorsConfig(
            count=1,
            capacity_passengers=10,
            capacity_kg=180.0,
            initial_floors=[0],
        ),
        doors=DoorsConfig(
            open_time_s=0.5,
            close_time_s=0.5,
            min_dwell_s=0.5,
            boarding_time_per_person_s=0.2,
            alighting_time_per_person_s=0.2,
            close_extra_per_person_s=0.0,
        ),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=180.0),
        traffic=TrafficConfig(max_group_size=2, avg_passenger_weight_kg=80.0),
    )
    requests = [
        CallRequest(id=1, call_time=0.0, src=0, target=6, passenger_count=1, weight_kg=80.0),
        CallRequest(id=2, call_time=0.0, src=0, target=6, passenger_count=1, weight_kg=80.0),
        CallRequest(id=3, call_time=0.0, src=0, target=6, passenger_count=1, weight_kg=80.0),
    ]
    engine = SimulationEngine(cfg, get_builtin_allocator("smart_dd"), requests)
    res = engine.run_headless()

    assert res.unserved_requests == 0
    assert res.completed_requests == 3
    assert res.capacity_overflow_count >= 1
    assert engine.building.elevators[0].total_stops >= 4


def test_simultaneous_t0_wave_and_reverse_turnaround_integrity() -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=-1, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(
            count=2,
            capacity_passengers=4,
            capacity_kg=360.0,
            initial_floors=[0, 10],
        ),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=240.0),
    )
    requests = [
        CallRequest(id=1, call_time=0.0, src=0, target=9, passenger_count=2),
        CallRequest(id=2, call_time=0.0, src=0, target=7, passenger_count=2),
        CallRequest(id=3, call_time=0.0, src=0, target=5, passenger_count=2),
        CallRequest(id=4, call_time=0.0, src=10, target=-1, passenger_count=2),
        CallRequest(id=5, call_time=0.0, src=8, target=0, passenger_count=2),
        CallRequest(id=6, call_time=0.0, src=-1, target=6, passenger_count=1),
        CallRequest(id=7, call_time=0.0, src=4, target=1, passenger_count=2),
        CallRequest(id=8, call_time=0.0, src=2, target=9, passenger_count=1),
    ]
    engine = SimulationEngine(cfg, SmartDestinationDispatchAllocator(), requests)
    res = engine.run_headless()

    assert res.unserved_requests == 0
    assert res.completed_requests == len(requests)
    for req in engine._all_requests:
        assert req.state is CallState.COMPLETED
        assert req.wait_time is not None and req.wait_time >= 0.0
        assert req.ride_time is not None and req.ride_time > 0.0
        assert req.total_time == pytest.approx(req.wait_time + req.ride_time, abs=1e-9)


def test_smart_dd_estimator_prefers_faster_car_matching_actual_engine_dropoff() -> None:
    from elevator_sim.allocators import Allocator

    class _ForcedThirdCallAllocator(Allocator):
        def __init__(self, third_car: int) -> None:
            self._third = third_car

        def allocate(self, request, building):
            if request.id == 1:
                return 0
            if request.id == 2:
                return 1
            return self._third

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=12, lobby_floor=0),
        elevators=ElevatorsConfig(count=2, initial_floors=[0, 10]),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=180.0),
    )
    smart = SmartDestinationDispatchAllocator()
    smart.on_simulation_start(cfg)

    def _probe_reqs() -> list[CallRequest]:
        return [
            CallRequest(id=1, call_time=0.0, src=0, target=12, passenger_count=2),
            CallRequest(id=2, call_time=0.0, src=10, target=2, passenger_count=2),
            CallRequest(id=3, call_time=0.5, src=1, target=10, passenger_count=1),
        ]

    probe_engine = SimulationEngine(
        cfg, _ForcedThirdCallAllocator(0), _probe_reqs()[:2]
    )
    while probe_engine.current_time_s < 0.5 - 1e-9:
        probe_engine.step()
    req3 = _probe_reqs()[2]
    scores = smart.score_elevators(
        req3.to_snapshot(),
        probe_engine.building.to_snapshot(probe_engine.current_time_s),
    )
    preferred_id = min(scores, key=lambda k: (scores[k], k))
    other_id = 1 - preferred_id
    assert math.isfinite(scores[preferred_id])
    assert scores[preferred_id] < scores[other_id]

    res_pref = SimulationEngine(
        cfg, _ForcedThirdCallAllocator(preferred_id), _probe_reqs()
    ).run_headless()
    res_other = SimulationEngine(
        cfg, _ForcedThirdCallAllocator(other_id), _probe_reqs()
    ).run_headless()
    assert res_pref.avg_total_time_s <= res_other.avg_total_time_s + 1e-6


def test_empty_request_stream_produces_zero_metrics_and_clean_idle_fleet() -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=6, lobby_floor=0),
        elevators=ElevatorsConfig(count=2, initial_floors=[0, 6]),
    )
    engine = SimulationEngine(cfg, SmartDestinationDispatchAllocator(), [])
    res = engine.run_headless()

    assert res.total_requests == 0
    assert res.completed_requests == 0
    assert res.unserved_requests == 0
    assert res.total_stops == 0
    assert res.avg_total_time_s == 0.0
    csv_lines = engine.recorder.to_item10_csv_string().splitlines()
    assert len(csv_lines) == 1
    assert csv_lines[0].startswith("event_type,time_s,")
