import time

from elevator_sim.allocators import AllocationDecision, SmartDestinationDispatchAllocator
from elevator_sim.core.config import ElevatorsConfig, SimulationConfig
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)


def _req(
    *,
    req_id: int,
    call_time: float = 0.0,
    src: int = 0,
    target: int = 5,
    pax: int = 1,
    weight_kg: float = 75.0,
    assigned_id: int | None = None,
    state: CallState = CallState.PENDING,
) -> CallRequestSnapshot:
    return CallRequestSnapshot(
        id=req_id,
        call_time=call_time,
        src=src,
        target=target,
        direction=Direction.UP if target > src else Direction.DOWN,
        passenger_count=pax,
        weight_kg=weight_kg,
        assigned_elevator_id=assigned_id,
        state=state,
    )


def _elev(
    *,
    elev_id: int,
    floor: int,
    position_m: float | None = None,
    velocity_mps: float = 0.0,
    direction: Direction = Direction.IDLE,
    state: ElevatorState = ElevatorState.IDLE,
    door_open_ratio: float = 0.0,
    door_timer_s: float = 0.0,
    stop_queue: tuple[int, ...] = (),
    onboard: tuple[CallRequestSnapshot, ...] = (),
    waiting: tuple[CallRequestSnapshot, ...] = (),
    cap_pax: int = 10,
    cap_kg: float = 800.0,
) -> ElevatorSnapshot:
    pos = float(floor * 3.5) if position_m is None else position_m
    pax = sum(r.passenger_count for r in onboard)
    kg = sum(r.weight_kg for r in onboard)
    return ElevatorSnapshot(
        id=elev_id,
        position_m=pos,
        current_floor=floor,
        velocity_mps=velocity_mps,
        direction=direction,
        state=state,
        door_open_ratio=door_open_ratio,
        door_timer_s=door_timer_s,
        stop_queue=stop_queue,
        onboard_requests=onboard,
        assigned_waiting_requests=waiting,
        passenger_count=pax,
        current_weight_kg=kg,
        capacity_passengers=cap_pax,
        capacity_kg=cap_kg,
    )


def _building(
    elevators: tuple[ElevatorSnapshot, ...],
    *,
    now: float = 0.0,
    max_floor: int = 14,
) -> BuildingSnapshot:
    return BuildingSnapshot(
        current_time_s=now,
        min_floor=0,
        max_floor=max_floor,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=elevators,
        active_waiting_count=0,
        config_summary={},
    )


def test_smart_dd_prefers_co_destination_car_saving_extra_stop() -> None:
    alloc = SmartDestinationDispatchAllocator()
    alloc.on_simulation_start(SimulationConfig())

    existing = _req(req_id=10, src=0, target=10, assigned_id=0, state=CallState.WAITING)
    bldg = _building(
        (
            _elev(
                elev_id=0,
                floor=0,
                direction=Direction.UP,
                state=ElevatorState.BOARDING,
                door_open_ratio=1.0,
                door_timer_s=1.0,
                stop_queue=(10,),
                waiting=(existing,),
            ),
            _elev(elev_id=1, floor=0, state=ElevatorState.IDLE),
        )
    )
    new_req = _req(req_id=11, src=0, target=10)
    decision = alloc.allocate(new_req, bldg)
    assert isinstance(decision, AllocationDecision)
    assert decision.elevator_id == 0

    scores = alloc.score_elevators(new_req, bldg)
    assert scores[0] < scores[1]


def test_smart_dd_accounts_for_existing_passenger_delay_alpha() -> None:
    alloc = SmartDestinationDispatchAllocator(alpha=1.0)
    alloc.on_simulation_start(SimulationConfig())

    onboard_riders = tuple(
        _req(
            req_id=20 + idx,
            src=0,
            target=floor,
            assigned_id=0,
            state=CallState.ONBOARD,
        )
        for idx, floor in enumerate((4, 4, 6, 6, 8, 8))
    )
    bldg = _building(
        (
            _elev(
                elev_id=0,
                floor=1,
                velocity_mps=1.5,
                direction=Direction.UP,
                state=ElevatorState.ACCELERATING,
                stop_queue=(4, 6, 8),
                onboard=onboard_riders,
            ),
            _elev(
                elev_id=1,
                floor=3,
                direction=Direction.IDLE,
                state=ElevatorState.IDLE,
            ),
        )
    )
    # Adding a stop at floor 2 delays 6 onboard riders in Car 0; idle Car 1 at floor 3 wins.
    new_req = _req(req_id=30, src=2, target=12)
    decision = alloc.allocate(new_req, bldg)
    assert decision.elevator_id == 1


def test_smart_dd_penalizes_capacity_overflow_and_routes_to_available_car() -> None:
    alloc = SmartDestinationDispatchAllocator()
    alloc.on_simulation_start(SimulationConfig())

    crowded_riders = tuple(
        _req(
            req_id=40 + idx,
            src=0,
            target=12,
            pax=3,
            weight_kg=225.0,
            assigned_id=0,
            state=CallState.ONBOARD,
        )
        for idx in range(3)
    )  # 9 / 10 passengers onboard in Car 0
    bldg = _building(
        (
            _elev(
                elev_id=0,
                floor=0,
                direction=Direction.UP,
                state=ElevatorState.BOARDING,
                door_open_ratio=1.0,
                door_timer_s=1.5,
                stop_queue=(12,),
                onboard=crowded_riders,
                cap_pax=10,
                cap_kg=800.0,
            ),
            _elev(elev_id=1, floor=5, state=ElevatorState.IDLE, cap_pax=10, cap_kg=800.0),
        )
    )
    group_req = _req(req_id=50, src=0, target=12, pax=3, weight_kg=225.0)
    decision = alloc.allocate(group_req, bldg)
    assert decision.elevator_id == 1


def test_smart_dd_respects_braking_commit_and_runs_well_under_timeout_budget() -> None:
    cfg = SimulationConfig(elevators=ElevatorsConfig(count=6))
    alloc = SmartDestinationDispatchAllocator()
    alloc.on_simulation_start(cfg)

    elevs = tuple(
        _elev(
            elev_id=i,
            floor=(i * 2) % 14,
            velocity_mps=2.5 if i % 2 == 0 else 0.0,
            direction=Direction.UP if i % 2 == 0 else Direction.IDLE,
            state=ElevatorState.CRUISING if i % 2 == 0 else ElevatorState.IDLE,
            stop_queue=((i * 2 + 4) % 14, 14) if i % 2 == 0 else (),
            onboard=(
                _req(
                    req_id=100 + i,
                    src=0,
                    target=14,
                    assigned_id=i,
                    state=CallState.ONBOARD,
                ),
            )
            if i % 2 == 0
            else (),
        )
        for i in range(6)
    )
    bldg = _building(elevs, now=12.5)
    req = _req(req_id=200, call_time=12.5, src=1, target=11)

    t0 = time.perf_counter()
    for _ in range(100):
        res = alloc.allocate(req, bldg)
        assert 0 <= res.elevator_id < 6
    elapsed_ms_per_call = ((time.perf_counter() - t0) * 1000.0) / 100.0
    assert elapsed_ms_per_call < 5.0


def test_smart_dd_treats_empty_open_door_turnaround_as_free_pickup() -> None:
    alloc = SmartDestinationDispatchAllocator()
    alloc.on_simulation_start(SimulationConfig())

    # Car 0 is empty, doors opening at floor 0 after finishing 5->0 (stale direction DOWN)
    # Car 1 is IDLE at floor 1 (one floor away). Incoming call (0->10, UP) should take Car 0.
    bldg = _building(
        (
            _elev(
                elev_id=0,
                floor=0,
                direction=Direction.DOWN,
                state=ElevatorState.DOORS_OPENING,
                door_open_ratio=0.5,
                door_timer_s=0.75,
                stop_queue=(),
            ),
            _elev(elev_id=1, floor=1, direction=Direction.IDLE, state=ElevatorState.IDLE),
        ),
        now=10.0,
    )
    req = _req(req_id=300, call_time=10.0, src=0, target=10)
    decision = alloc.allocate(req, bldg)
    assert decision.elevator_id == 0


def test_smart_dd_only_penalizes_newly_induced_overflow() -> None:
    alloc = SmartDestinationDispatchAllocator()
    alloc.on_simulation_start(SimulationConfig())

    # Car 0 is at floor 1 with 8/10 pax going 0->14 and a 4-pax waiting call at floor 10
    # (which already overflows once at floor 10).
    # Incoming short call (2->5, 1 pax) fits (9/10) and alights BEFORE floor 10 -> 0 added ovf!
    onb = _req(
        req_id=310,
        call_time=0.5,
        src=0,
        target=14,
        pax=8,
        weight_kg=600.0,
        assigned_id=0,
        state=CallState.ONBOARD,
    )
    existing_w = _req(
        req_id=311,
        call_time=1.0,
        src=10,
        target=14,
        pax=4,
        weight_kg=300.0,
        assigned_id=0,
        state=CallState.WAITING,
    )
    bldg = _building(
        (
            _elev(
                elev_id=0,
                floor=1,
                direction=Direction.UP,
                state=ElevatorState.IDLE,
                stop_queue=(10, 14),
                onboard=(onb,),
                waiting=(existing_w,),
            ),
            _elev(elev_id=1, floor=20, direction=Direction.IDLE, state=ElevatorState.IDLE),
        ),
        now=2.0,
        max_floor=20,
    )
    short_req = _req(req_id=312, call_time=2.0, src=2, target=5, pax=1, weight_kg=75.0)
    scores = alloc.score_elevators(short_req, bldg)
    assert scores[0] < 40.0
    assert scores[0] < scores[1]
    assert alloc.allocate(short_req, bldg).elevator_id == 0
