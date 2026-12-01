import csv
import json
import random
from dataclasses import FrozenInstanceError

import pytest

from elevator_sim.core.config import (
    BuildingConfig,
    DoorsConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
)
from elevator_sim.core.interfaces import AllocationDecision, InvalidStopQueueOverrideWarning
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequest,
    CallRequestSnapshot,
    CallState,
    ElevatorState,
)


class _RoundRobinStubAllocator:
    name = "RoundRobinStub"
    version = "1.0"

    def __init__(self) -> None:
        self.started_with: SimulationConfig | None = None
        self.tick_snapshots: list[BuildingSnapshot] = []
        self._idx = 0

    def on_simulation_start(self, config: SimulationConfig) -> None:
        self.started_with = config
        self._idx = 0

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> int:
        chosen = self._idx % len(building.elevators)
        self._idx += 1
        return chosen

    def on_tick(self, building: BuildingSnapshot) -> None:
        self.tick_snapshots.append(building)


class _OverrideAllocator:
    name = "OverrideStub"
    version = "1.0"

    def __init__(self, decision_fn) -> None:
        self._decision_fn = decision_fn

    def on_simulation_start(self, config: SimulationConfig) -> None:
        pass

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision | int:
        return self._decision_fn(request, building)

    def on_tick(self, building: BuildingSnapshot) -> None:
        pass


def test_headless_e2e_completes_all_requests_deterministically() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0),
        elevators=ElevatorsConfig(count=3, capacity_passengers=8, capacity_kg=800.0),
    )
    requests = [
        CallRequest(id=1, call_time=0.0, src=0, target=8, passenger_count=2, weight_kg=150.0),
        CallRequest(id=2, call_time=0.5, src=0, target=5, passenger_count=1, weight_kg=75.0),
        CallRequest(id=3, call_time=1.0, src=9, target=0, passenger_count=2, weight_kg=140.0),
        CallRequest(id=4, call_time=1.5, src=4, target=10, passenger_count=1, weight_kg=75.0),
        CallRequest(id=5, call_time=2.0, src=7, target=2, passenger_count=3, weight_kg=210.0),
        CallRequest(id=6, call_time=3.0, src=1, target=6, passenger_count=1, weight_kg=75.0),
    ]

    allocator = _RoundRobinStubAllocator()
    engine = SimulationEngine(cfg, allocator, requests)
    res1 = engine.run_headless()
    csv1 = engine.recorder.to_item10_csv_string()

    assert res1.total_requests == 6
    assert res1.completed_requests == 6
    assert res1.unserved_requests == 0
    assert res1.avg_total_time_s > res1.avg_wait_time_s > 0.0
    assert engine.is_finished is True

    rows = list(csv.DictReader(csv1.splitlines()))
    call_rows = [r for r in rows if r["event_type"] == "CALL"]
    stop_rows = [r for r in rows if r["event_type"] == "STOP"]
    assert len(call_rows) == 6
    assert len(stop_rows) >= 6

    # Reset and re-run must produce identical deterministic metrics and CSV
    engine.reset()
    res2 = engine.run_headless()
    csv2 = engine.recorder.to_item10_csv_string()
    assert csv2 == csv1
    assert res2.avg_wait_time_s == pytest.approx(res1.avg_wait_time_s)
    assert res2.avg_total_time_s == pytest.approx(res1.avg_total_time_s)
    assert res2.total_distance_m == pytest.approx(res1.total_distance_m)
    assert res2.total_stops == res1.total_stops


def test_allocator_int_return_wraps_cleanly_and_out_of_range_id_raises() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(elevators=ElevatorsConfig(count=2))
    reqs = [CallRequest(id=1, call_time=0.0, src=0, target=3)]

    good_engine = SimulationEngine(cfg, _OverrideAllocator(lambda req, bldg: 1), reqs)
    res = good_engine.run_headless()
    assert res.completed_requests == 1
    assert good_engine.building.get_elevator(1).total_stops == 2

    bad_engine = SimulationEngine(cfg, _OverrideAllocator(lambda req, bldg: 99), reqs)
    with pytest.raises(ValueError):
        bad_engine.step()


def test_valid_stop_queue_override_is_honored() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=1),
    )
    reqs = [
        CallRequest(id=1, call_time=0.0, src=5, target=2),
        CallRequest(id=2, call_time=0.0, src=2, target=7),
    ]

    def decide(req: CallRequestSnapshot, bldg: BuildingSnapshot) -> AllocationDecision | int:
        if req.id == 2:
            return AllocationDecision(elevator_id=0, stop_queue_override=[5, 2, 7])
        return 0

    engine = SimulationEngine(cfg, _OverrideAllocator(decide), reqs)
    engine.step()
    assert engine.building.get_elevator(0).stop_queue == [5, 2, 7]

    res = engine.run_headless()
    assert res.completed_requests == 2
    assert res.warnings_count == 0


def test_invalid_stop_queue_overrides_warn_and_fallback() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=1, max_speed_mps=2.5, acceleration_mps2=1.0),
    )

    invalid_overrides: list[list[int]] = [
        [2, 8],          # drops onboard target 9
        [8, 3],          # target 8 placed before src 3
        [3, 99],         # out-of-bounds floor 99
        [3, 3, 8],       # consecutive duplicate 3, 3
    ]

    for bad_override in invalid_overrides:
        reqs = [CallRequest(id=1, call_time=0.0, src=3, target=8)]
        engine = SimulationEngine(
            cfg,
            _OverrideAllocator(lambda req, bldg, ov=bad_override: AllocationDecision(0, ov)),
            reqs,
        )
        # Seed an onboard passenger targeting floor 9 so case 0 fails missing onboard target
        if bad_override == [2, 8]:
            onboard_req = CallRequest(
                id=99, call_time=0.0, src=0, target=9, state=CallState.ONBOARD
            )
            engine.building.get_elevator(0).onboard.append(onboard_req)

        with pytest.warns(InvalidStopQueueOverrideWarning):
            engine.step()
        assert len(engine.recorder.warnings) == 1
        res = engine.run_headless()
        assert res.unserved_requests == 0

    # Braking-commit violation test: car cruising at 2.5 m/s at 2.0m cannot stop at floor 1 (3.5m)
    engine_brake = SimulationEngine(
        cfg,
        _OverrideAllocator(lambda req, bldg: AllocationDecision(0, [1, 3, 6])),
        [CallRequest(id=2, call_time=1.0, src=1, target=3)],
    )
    elev = engine_brake.building.get_elevator(0)
    elev.position_m = 2.0
    elev.velocity_mps = 2.5
    elev.state = ElevatorState.CRUISING
    elev.onboard.append(CallRequest(id=1, call_time=0.0, src=0, target=6, state=CallState.ONBOARD))
    elev.set_stop_queue([6])
    engine_brake.current_time_s = 1.0
    engine_brake.tick_count = 20

    with pytest.warns(InvalidStopQueueOverrideWarning):
        engine_brake.step()
    assert len(engine_brake.recorder.warnings) == 1
    assert elev.stop_queue[0] == 6


def test_inject_live_call_assigns_immediately_and_completes() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=2),
    )
    engine = SimulationEngine(cfg, _RoundRobinStubAllocator(), requests=[])
    for _ in range(10):
        engine.step()

    live_req = engine.inject_live_call(src=0, target=8, passenger_count=2)
    assert live_req.assigned_elevator_id is not None
    assert live_req.state is CallState.WAITING
    assert live_req.weight_kg == pytest.approx(2 * cfg.traffic.avg_passenger_weight_kg)

    res = engine.run_headless()
    assert res.total_requests == 1
    assert res.completed_requests == 1
    assert live_req.state is CallState.COMPLETED


def test_on_tick_receives_frozen_snapshot_every_tick() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(elevators=ElevatorsConfig(count=2))
    allocator = _RoundRobinStubAllocator()
    engine = SimulationEngine(cfg, allocator, [CallRequest(id=1, call_time=0.0, src=0, target=2)])
    assert allocator.started_with == cfg

    engine.step()
    engine.step()
    assert len(allocator.tick_snapshots) == 2
    snap = allocator.tick_snapshots[0]
    assert isinstance(snap, BuildingSnapshot)
    with pytest.raises(FrozenInstanceError):
        snap.active_waiting_count = 99  # type: ignore[misc]


def test_drain_timeout_marks_remaining_calls_unserved() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=14, lobby_floor=0),
        elevators=ElevatorsConfig(count=1),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=1.0),
    )
    req = CallRequest(id=1, call_time=0.0, src=0, target=14)
    engine = SimulationEngine(cfg, _RoundRobinStubAllocator(), [req])
    res = engine.run_headless()

    assert engine.is_finished is True
    assert res.total_requests == 1
    assert res.completed_requests == 0
    assert res.unserved_requests == 1


def test_get_ui_frame_shape_is_json_serializable() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(elevators=ElevatorsConfig(count=2))
    engine = SimulationEngine(
        cfg,
        _RoundRobinStubAllocator(),
        [CallRequest(id=1, call_time=0.0, src=0, target=5)],
    )
    engine.step()
    frame = engine.get_ui_frame(is_playing=True, speed=2.0)

    expected_keys = {
        "t",
        "is_playing",
        "speed",
        "is_finished",
        "active_allocator",
        "elevators",
        "waiting_requests",
        "recent_events",
        "metrics",
    }
    assert expected_keys.issubset(set(frame.keys()))
    assert frame["is_playing"] is True
    assert frame["speed"] == 2.0
    assert len(frame["elevators"]) == 2
    assert len(frame["waiting_requests"]) == 1

    encoded = json.dumps(frame)
    assert '"RoundRobinStub"' in encoded


def test_final_stop_completes_doors_closing_and_emits_final_stop_event() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig()
    requests = [
        CallRequest(id=1, call_time=0.0, src=0, target=6, passenger_count=2),
        CallRequest(id=2, call_time=0.5, src=3, target=10, passenger_count=1),
        CallRequest(id=3, call_time=1.0, src=12, target=2, passenger_count=1),
        CallRequest(id=4, call_time=1.5, src=8, target=0, passenger_count=3),
        CallRequest(id=5, call_time=2.0, src=1, target=14, passenger_count=1),
    ]
    engine = SimulationEngine(cfg, _RoundRobinStubAllocator(), requests)
    res = engine.run_headless()

    assert res.completed_requests == 5
    assert res.unserved_requests == 0
    assert len(engine.recorder.stop_events) == res.total_stops
    assert sum(s.alighted for s in engine.recorder.stop_events) == sum(
        r.passenger_count for r in requests
    )
    assert all(
        e.state is ElevatorState.IDLE and e.door_open_ratio == 0.0
        for e in engine.building.elevators
    )


def test_override_validator_and_runtime_overflow_safety() -> None:
    from elevator_sim.core.engine import SimulationEngine

    # 1. Override violating directional departure [2, 5, 8, 1] for r1=(2->8), r2=(5->1)
    # must warn, fall back to LOOK, and serve both riders cleanly.
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=1, capacity_passengers=10),
    )

    class _DirectionalBadOverrideAllocator:
        name = "DirectionalBadOverride"
        version = "1.0"

        def on_simulation_start(self, config: SimulationConfig) -> None:
            return None

        def allocate(
            self, req: CallRequestSnapshot, building: BuildingSnapshot
        ) -> AllocationDecision:
            if req.id == 2:
                return AllocationDecision(elevator_id=0, stop_queue_override=[2, 5, 8, 1])
            return AllocationDecision(elevator_id=0)

        def on_tick(self, building: BuildingSnapshot) -> None:
            return None

    r1 = CallRequest(id=1, call_time=0.0, src=2, target=8)
    r2 = CallRequest(id=2, call_time=0.0, src=5, target=1)
    engine = SimulationEngine(cfg, _DirectionalBadOverrideAllocator(), [r1, r2])
    with pytest.warns(InvalidStopQueueOverrideWarning):
        res = engine.run_headless()
    assert res.completed_requests == 2
    assert res.unserved_requests == 0
    assert len(engine.recorder.warnings) >= 1

    # 2. Non-int element [0.0, 5] falls back via InvalidStopQueueOverrideWarning (M3)
    class _FloatElemOverrideAllocator:
        name = "FloatElem"
        version = "1.0"

        def on_simulation_start(self, config: SimulationConfig) -> None:
            return None

        def allocate(
            self, req: CallRequestSnapshot, building: BuildingSnapshot
        ) -> AllocationDecision:
            return AllocationDecision(
                elevator_id=0, stop_queue_override=[0.0, 5]  # type: ignore[list-item]
            )

        def on_tick(self, building: BuildingSnapshot) -> None:
            return None

    engine_float = SimulationEngine(
        cfg,
        _FloatElemOverrideAllocator(),
        [CallRequest(id=1, call_time=0.0, src=0, target=5)],
    )
    with pytest.warns(InvalidStopQueueOverrideWarning):
        res_float = engine_float.run_headless()
    assert res_float.completed_requests == 1

    # 3. Valid override [0, 5] with runtime capacity overflow recovers instead of stranding
    class _ValidOverrideOverflowAllocator:
        name = "ValidOverrideOverflow"
        version = "1.0"

        def on_simulation_start(self, config: SimulationConfig) -> None:
            return None

        def allocate(
            self, req: CallRequestSnapshot, building: BuildingSnapshot
        ) -> AllocationDecision:
            return AllocationDecision(elevator_id=0, stop_queue_override=[0, 5])

        def on_tick(self, building: BuildingSnapshot) -> None:
            return None

    cfg_small = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=1, capacity_passengers=4, capacity_kg=800.0),
    )
    g1 = CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=3, weight_kg=200.0)
    g2 = CallRequest(id=2, call_time=0.0, src=0, target=5, passenger_count=3, weight_kg=200.0)
    engine_ovf = SimulationEngine(cfg_small, _ValidOverrideOverflowAllocator(), [g1, g2])
    res_ovf = engine_ovf.run_headless()
    assert res_ovf.completed_requests == 2
    assert res_ovf.unserved_requests == 0
    assert res_ovf.capacity_overflow_count >= 1

    # 4. Open-door DOORS_OPENING alighting at cur_floor: alighting rider (1->3) frees cap & target
    class _OpenDoorOverrideCheckAllocator:
        name = "OpenDoorCheck"
        version = "1.0"

        def __init__(self) -> None:
            self.overrides: list[list[int]] = [[6]]

        def on_simulation_start(self, config: SimulationConfig) -> None:
            return None

        def allocate(
            self, req: CallRequestSnapshot, building: BuildingSnapshot
        ) -> AllocationDecision:
            return AllocationDecision(elevator_id=0, stop_queue_override=self.overrides.pop(0))

        def on_tick(self, building: BuildingSnapshot) -> None:
            return None

    cfg_open = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=1, capacity_passengers=4, capacity_kg=800.0),
    )
    alloc_open = _OpenDoorOverrideCheckAllocator()
    eng_open = SimulationEngine(cfg_open, alloc_open, requests=[])
    elev_open = eng_open.building.get_elevator(0)
    elev_open.position_m = 3 * 3.5
    elev_open.state = ElevatorState.DOORS_OPENING
    elev_open.door_timer_s = 0.5
    elev_open.onboard.append(
        CallRequest(
            id=1,
            call_time=0.0,
            src=1,
            target=3,
            passenger_count=3,
            weight_kg=200.0,
            state=CallState.ONBOARD,
        )
    )
    elev_open.set_stop_queue([3])
    # Waiting rider (3->6, 3 pax) needs 3 pax freed by the alighting rider (3 pax): [6] is VALID!
    live_ok = eng_open.inject_live_call(src=3, target=6, passenger_count=3)
    assert eng_open.recorder.warnings == []
    assert live_ok.assigned_elevator_id == 0
    # Second waiting rider (3->8, 3 pax) won't fit alongside live_ok (3+3=6 > 4): [6, 8] is INVALID!
    alloc_open.overrides.append([6, 8])
    with pytest.warns(InvalidStopQueueOverrideWarning):
        eng_open.inject_live_call(src=3, target=8, passenger_count=3)


def test_dispatch_validation_and_clean_rollback_on_allocator_error() -> None:
    from elevator_sim.core.engine import SimulationEngine

    cfg = SimulationConfig(
        elevators=ElevatorsConfig(count=1, capacity_passengers=4, capacity_kg=300.0)
    )

    # Duplicate ID in initial requests
    dup_reqs = [
        CallRequest(id=1, call_time=0.0, src=0, target=4),
        CallRequest(id=1, call_time=1.0, src=2, target=6),
    ]
    with pytest.raises(ValueError, match="Duplicate"):
        SimulationEngine(cfg, _RoundRobinStubAllocator(), dup_reqs)

    # Oversized initial request
    with pytest.raises(ValueError, match="capacity_passengers"):
        SimulationEngine(
            cfg,
            _RoundRobinStubAllocator(),
            [CallRequest(id=1, call_time=0.0, src=0, target=4, passenger_count=5)],
        )

    # Raising allocator must NOT dirty waiting_by_floor or active_waiting_count
    class _InspectionFailingAllocator:
        name = "FailInspect"
        version = "1.0"
        observed_waiting_before_assign: int | None = None

        def on_simulation_start(self, config: SimulationConfig) -> None:
            return None

        def allocate(
            self, req: CallRequestSnapshot, building: BuildingSnapshot
        ) -> AllocationDecision:
            self.observed_waiting_before_assign = building.active_waiting_count
            raise RuntimeError("boom")

        def on_tick(self, building: BuildingSnapshot) -> None:
            return None

    alloc = _InspectionFailingAllocator()
    engine = SimulationEngine(cfg, alloc, requests=[])
    with pytest.raises(RuntimeError, match="boom"):
        engine.inject_live_call(src=0, target=5)

    assert alloc.observed_waiting_before_assign == 0
    assert engine.building.active_waiting_count() == 0
    assert engine.recorder.call_events == []

    # Oversized live call also rejected cleanly
    with pytest.raises(ValueError, match="capacity_passengers"):
        engine.inject_live_call(src=0, target=5, passenger_count=5)


def test_multi_seed_fuzz_invariants() -> None:
    from elevator_sim.core.engine import SimulationEngine

    for seed in range(30):
        rng = random.Random(seed)
        reopens = seed % 3
        cfg = SimulationConfig(
            building=BuildingConfig(min_floor=-2, max_floor=8, floor_height_m=3.5, lobby_floor=0),
            elevators=ElevatorsConfig(count=2, capacity_passengers=4, capacity_kg=800.0),
            doors=DoorsConfig(
                open_time_s=0.4,
                close_time_s=0.4,
                min_dwell_s=0.4,
                max_door_reopens=reopens,
            ),
            simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=180.0, random_seed=seed),
        )
        floors = list(range(-2, 9))
        reqs: list[CallRequest] = []
        for idx in range(1, 16):
            src, target = rng.sample(floors, 2)
            reqs.append(
                CallRequest(
                    id=idx,
                    call_time=round(rng.uniform(0.0, 12.0), 2),
                    src=src,
                    target=target,
                    passenger_count=rng.randint(1, 3),
                    weight_kg=75.0,
                )
            )
        engine = SimulationEngine(cfg, _RoundRobinStubAllocator(), reqs)
        res = engine.run_headless()

        assert res.unserved_requests == 0, f"seed={seed} had unserved={res.unserved_requests}"
        assert res.completed_requests == len(reqs)
        assert all(
            e.state is ElevatorState.IDLE and e.door_open_ratio == 0.0
            for e in engine.building.elevators
        )
        assert len(engine.recorder.stop_events) == res.total_stops
        total_pax = sum(r.passenger_count for r in reqs)
        assert sum(s.boarded for s in engine.recorder.stop_events) == total_pax
        assert sum(s.alighted for s in engine.recorder.stop_events) == total_pax
