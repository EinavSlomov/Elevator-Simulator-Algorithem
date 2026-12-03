"""Targeted unit tests covering edge cases in core physics, engine, models, and allocators."""

from __future__ import annotations

import pytest

from elevator_sim.allocators import (
    AllocationDecision,
    Allocator,
    FCFSAllocator,
    NearestElevatorAllocator,
    OptimalDDAllocator,
    SCANLookAllocator,
    SmartDestinationDispatchAllocator,
    normalize_allocation_decision,
)
from elevator_sim.allocators.base import AlgorithmExecutionError
from elevator_sim.core import (
    BuildingConfig,
    BuildingSnapshot,
    CallEvent,
    CallEventType,
    CallRequest,
    CallRequestSnapshot,
    CallState,
    Direction,
    DoorsConfig,
    Elevator,
    ElevatorsConfig,
    ElevatorSnapshot,
    ElevatorState,
    SimulationConfig,
    SimulationEngine,
    SimulationSettings,
    validate_stop_queue_override,
)


def _req_snap(
    rid: int,
    src: int,
    target: int,
    *,
    call_time: float = 0.0,
    pax: int = 1,
    weight_kg: float = 75.0,
    state: CallState = CallState.PENDING,
) -> CallRequestSnapshot:
    return CallRequestSnapshot(
        id=rid,
        call_time=call_time,
        src=src,
        target=target,
        direction=Direction.UP if target > src else Direction.DOWN,
        passenger_count=pax,
        weight_kg=weight_kg,
        assigned_elevator_id=None,
        state=state,
    )


def _elev_snap(
    eid: int,
    *,
    floor: int = 0,
    position_m: float | None = None,
    velocity_mps: float = 0.0,
    direction: Direction = Direction.IDLE,
    state: ElevatorState = ElevatorState.IDLE,
    stop_queue: tuple[int, ...] = (),
    onboard: tuple[CallRequestSnapshot, ...] = (),
    waiting: tuple[CallRequestSnapshot, ...] = (),
    pax: int = 0,
    kg: float = 0.0,
) -> ElevatorSnapshot:
    return ElevatorSnapshot(
        id=eid,
        position_m=floor * 3.5 if position_m is None else position_m,
        current_floor=floor,
        velocity_mps=velocity_mps,
        direction=direction,
        state=state,
        door_open_ratio=0.0,
        door_timer_s=0.0,
        stop_queue=stop_queue,
        onboard_requests=onboard,
        assigned_waiting_requests=waiting,
        passenger_count=pax,
        current_weight_kg=kg,
        capacity_passengers=10,
        capacity_kg=800.0,
    )


def _bldg_snap(
    elevators: tuple[ElevatorSnapshot, ...],
    *,
    current_time_s: float = 10.0,
    min_floor: int = 0,
    max_floor: int = 14,
    lobby_floor: int = 0,
) -> BuildingSnapshot:
    return BuildingSnapshot(
        current_time_s=current_time_s,
        min_floor=min_floor,
        max_floor=max_floor,
        lobby_floor=lobby_floor,
        floor_height_m=3.5,
        elevators=elevators,
        active_waiting_count=sum(len(e.assigned_waiting_requests) for e in elevators),
        config_summary={},
    )


def test_allocator_base_default_parking_and_out_of_range_decision() -> None:
    class _Stub(Allocator):
        def allocate(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> int:
            return 0

    stub = _Stub()
    bldg = _bldg_snap((_elev_snap(0),))
    assert stub.get_idle_parking_targets(bldg) is None

    with pytest.raises(AlgorithmExecutionError, match="out-of-range elevator_id=5"):
        normalize_allocation_decision(
            AllocationDecision(elevator_id=5),
            elevator_count=2,
            allocator_name="Stub",
        )


@pytest.mark.parametrize(
    "allocator_cls",
    [
        FCFSAllocator,
        NearestElevatorAllocator,
        SCANLookAllocator,
        SmartDestinationDispatchAllocator,
        OptimalDDAllocator,
    ],
)
def test_all_allocators_reject_zero_elevators(allocator_cls: type[Allocator]) -> None:
    alloc = allocator_cls()
    empty_bldg = _bldg_snap(())
    req = _req_snap(1, 0, 5)
    with pytest.raises(AlgorithmExecutionError, match="zero elevators"):
        alloc.allocate(req, empty_bldg)


def test_smart_dd_negative_weights_and_idle_boarding_branch() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        SmartDestinationDispatchAllocator(alpha=-0.1)
    with pytest.raises(ValueError, match="non-negative"):
        SmartDestinationDispatchAllocator(grouping_bonus_s=-1.0)
    with pytest.raises(ValueError, match="non-negative"):
        SmartDestinationDispatchAllocator(overload_penalty_s=-1.0)

    alloc = SmartDestinationDispatchAllocator()
    elev = _elev_snap(0, floor=2, state=ElevatorState.IDLE, direction=Direction.IDLE)
    bldg = _bldg_snap((elev,))
    req = _req_snap(1, 2, 7)
    score = alloc.score_elevators(req, bldg)[0]
    assert score > 0.0


def test_optimal_dd_sector_turnaround_and_parking_branches() -> None:
    alloc = OptimalDDAllocator(
        park_in_balanced=True,
        idle_park_delay_s=5.0,
        park_cooldown_s=20.0,
        enable_turnaround_override=True,
    )
    bldg = _bldg_snap((_elev_snap(0, floor=0), _elev_snap(1, floor=10)))

    # _floor_sector for floor <= lobby_floor
    assert alloc._floor_sector(0, bldg) == 0
    assert alloc._floor_sector(-1, bldg) == 0

    # Force up_peak regime and test down-from-lobby sector adjustment returns 0.0
    alloc._regime = "up_peak"
    down_from_lobby = _req_snap(1, 0, -1) if bldg.min_floor < 0 else _req_snap(1, 1, 0)
    assert alloc._sector_adjustment(bldg.elevators[0], down_from_lobby, bldg) == 0.0
    assert alloc._sector_adjustment(bldg.elevators[0], _req_snap(2, 0, 5), bldg) <= 0.0

    # _score_elevator direct helper
    assert alloc._score_elevator(bldg.elevators[0], _req_snap(3, 0, 6), bldg) > 0.0

    # Early turnaround override: elevator at floor 5 with 1 waiting call (13->14),
    # new call is 5->4 (opposite direction, much faster to serve first).
    waiting_req = _req_snap(10, 13, 14, call_time=9.0, state=CallState.WAITING)
    elev_turn = _elev_snap(
        0,
        floor=5,
        direction=Direction.UP,
        state=ElevatorState.ACCELERATING,
        stop_queue=(13, 14),
        waiting=(waiting_req,),
    )
    bldg_turn = _bldg_snap((elev_turn,), current_time_s=10.0)
    turn_req = _req_snap(11, 5, 4, call_time=10.0, pax=4, weight_kg=300.0)
    decision = alloc.allocate(turn_req, bldg_turn)
    assert decision.elevator_id == 0
    assert decision.stop_queue_override == (5, 4, 13, 14)

    # Turnaround rejected when waiting call exceeds starvation_grace_s
    old_waiting = _req_snap(12, 8, 10, call_time=0.0, state=CallState.WAITING)
    elev_old = _elev_snap(
        0,
        floor=5,
        direction=Direction.UP,
        state=ElevatorState.ACCELERATING,
        stop_queue=(8, 10),
        waiting=(old_waiting,),
    )
    assert (
        alloc._build_early_turnaround_queue(
            elev_old,
            turn_req,
            _bldg_snap((elev_old,), current_time_s=100.0),
        )
        is None
    )

    # Turnaround rejected when moving fast past src
    fast_elev = _elev_snap(
        0,
        floor=6,
        velocity_mps=2.5,
        direction=Direction.UP,
        state=ElevatorState.CRUISING,
        stop_queue=(8, 10),
        waiting=(waiting_req,),
    )
    assert alloc._build_early_turnaround_queue(fast_elev, turn_req, bldg_turn) is None

    # Single elevator idle parking returns None
    assert alloc.get_idle_parking_targets(_bldg_snap((_elev_snap(0),))) is None

    # Multi-elevator idle parking across down_peak and balanced regimes
    e0 = _elev_snap(0, floor=0)
    e1 = _elev_snap(1, floor=1)
    bldg_idle = _bldg_snap((e0, e1), current_time_s=0.0)
    alloc.on_tick(bldg_idle)
    # Before idle_park_delay_s (5.0s), no targets
    assert alloc.get_idle_parking_targets(_bldg_snap((e0, e1), current_time_s=2.0)) is None

    # After idle_park_delay_s in down_peak
    alloc._regime = "down_peak"
    targets_dp = alloc.get_idle_parking_targets(_bldg_snap((e0, e1), current_time_s=10.0))
    assert targets_dp is not None and 0 in targets_dp and 1 in targets_dp

    # Cooldown prevents immediate re-parking
    assert alloc.get_idle_parking_targets(_bldg_snap((e0, e1), current_time_s=15.0)) is None

    # Balanced regime with park_in_balanced=True after cooldown
    alloc._regime = "balanced"
    targets_bal = alloc.get_idle_parking_targets(_bldg_snap((e0, e1), current_time_s=40.0))
    assert targets_bal is not None


def test_call_event_rejects_same_src_and_target() -> None:
    with pytest.raises(ValueError, match="cannot be equal"):
        CallEvent(
            event_type=CallEventType.CALL,
            time_s=0.0,
            request_id=1,
            elevator_id=0,
            src=4,
            target=4,
            passenger_count=1,
        )


def test_engine_override_and_idle_parking_edge_cases() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=6, floor_height_m=3.5)
    elev_cfg = ElevatorsConfig(count=1, capacity_passengers=4, capacity_kg=300.0)
    elev = Elevator(0, 2, elev_cfg, bldg_cfg)
    elev.state = ElevatorState.BOARDING
    elev.door_open_ratio = 1.0

    # Request at current floor that can board now, but override omits its target
    req_board = CallRequest(id=1, call_time=0.0, src=2, target=5, passenger_count=1, weight_kg=75.0)
    ok, reason = validate_stop_queue_override(
        elevator=elev,
        new_request=req_board,
        override=(2, 4),
        min_floor=0,
        max_floor=6,
    )
    assert not ok
    assert "omits target 5" in (reason or "")

    # Engine: invalid allocator return type, duplicate id, finished step, invalid parking targets
    class _WeirdAllocator(Allocator):
        def __init__(self) -> None:
            self.return_bad = False

        def allocate(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> object:
            if self.return_bad:
                return "not_an_int"  # type: ignore[return-value]
            return 0

        def get_idle_parking_targets(self, building: BuildingSnapshot) -> dict[int, int] | None:
            return {99: 2, 0: 999}

    alloc = _WeirdAllocator()
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=6),
        elevators=ElevatorsConfig(count=1),
        simulation=SimulationSettings(dt_s=0.1),
    )
    engine = SimulationEngine(cfg, alloc)
    engine.inject_live_call(0, 3)
    # Invalid parking targets (99, 999) are safely ignored on step
    engine.step()

    # Duplicate request id guard
    engine._next_request_id = 1
    with pytest.raises(ValueError, match="Duplicate CallRequest id 1"):
        engine.inject_live_call(0, 2)

    # Invalid allocator return type
    engine._next_request_id = 2
    alloc.return_bad = True
    with pytest.raises(ValueError, match="invalid type"):
        engine.inject_live_call(0, 2)

    # Finished simulation step is a no-op
    engine.is_finished = True
    t_before = engine.current_time_s
    engine.step()
    assert engine.current_time_s == t_before


def test_elevator_physics_edge_branches() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5)
    elev_cfg = ElevatorsConfig(count=1, max_speed_mps=2.5, acceleration_mps2=1.0)
    doors_cfg = DoorsConfig()
    elev = Elevator(0, 2, elev_cfg, bldg_cfg)

    # can_stop_at_floor while doors opening (velocity=0) vs moving (velocity=0 in ACCELERATING)
    elev.state = ElevatorState.DOORS_OPENING
    assert elev.can_stop_at_floor(2) is True
    assert elev.can_stop_at_floor(5) is False
    elev.state = ElevatorState.ACCELERATING
    assert elev.can_stop_at_floor(5) is True

    # set_parking_target out of range
    with pytest.raises(ValueError, match="outside"):
        elev.set_parking_target(99)

    # _active_sweep_direction with default_target and standalone calls
    elev.state = ElevatorState.IDLE
    elev.direction = Direction.IDLE
    assert elev._active_sweep_direction(default_target=6) == Direction.UP
    assert elev._active_sweep_direction(default_target=0) == Direction.DOWN
    elev.assign_call(CallRequest(id=10, call_time=0.0, src=2, target=5))
    assert elev._active_sweep_direction() == Direction.UP
    elev._standalone_calls = [(4, 1)]
    elev.assigned_waiting.clear()
    assert elev._active_sweep_direction() == Direction.UP

    # _step_motion with empty stop_queue and no parking_target resets to IDLE
    elev.stop_queue.clear()
    elev._standalone_calls.clear()
    elev.state = ElevatorState.CRUISING
    elev.velocity_mps = 1.0
    elev._step_motion(0.1, doors_cfg)
    assert elev.state is ElevatorState.IDLE
    assert elev.velocity_mps == 0.0

    # _ensure_override_targets_preserved reverts if onboard target missing
    req_onboard = CallRequest(id=1, call_time=0.0, src=2, target=6)
    elev.onboard.append(req_onboard)
    elev.set_stop_queue([4])
    elev._ensure_override_targets_preserved()
    assert elev._has_custom_stop_override is False
    assert 6 in elev.stop_queue

    # _resolve_departure_direction with onboard riders ahead in current direction
    elev.direction = Direction.UP
    elev._stop_departure_dir = Direction.IDLE
    elev.stop_queue = [2]
    assert elev._resolve_departure_direction(2) == Direction.UP
    elev.onboard.clear()
    elev.onboard.append(CallRequest(id=2, call_time=0.0, src=5, target=1))
    assert elev._resolve_departure_direction(2) == Direction.DOWN
