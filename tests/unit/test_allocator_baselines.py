from elevator_sim.allocators import FCFSAllocator, NearestElevatorAllocator, SCANLookAllocator
from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)


def _make_req(
    *,
    req_id: int = 1,
    src: int = 0,
    target: int = 5,
    pax: int = 1,
    weight_kg: float = 75.0,
) -> CallRequestSnapshot:
    return CallRequestSnapshot(
        id=req_id,
        call_time=0.0,
        src=src,
        target=target,
        direction=Direction.UP if target > src else Direction.DOWN,
        passenger_count=pax,
        weight_kg=weight_kg,
        assigned_elevator_id=None,
        state=CallState.PENDING,
    )


def _make_elev(
    *,
    elev_id: int,
    floor: int,
    position_m: float | None = None,
    velocity_mps: float = 0.0,
    direction: Direction = Direction.IDLE,
    state: ElevatorState = ElevatorState.IDLE,
    stop_queue: tuple[int, ...] = (),
    pax: int = 0,
    weight_kg: float = 0.0,
    cap_pax: int = 10,
    cap_kg: float = 800.0,
    waiting: tuple[CallRequestSnapshot, ...] = (),
) -> ElevatorSnapshot:
    pos = float(floor * 3.5) if position_m is None else position_m
    return ElevatorSnapshot(
        id=elev_id,
        position_m=pos,
        current_floor=floor,
        velocity_mps=velocity_mps,
        direction=direction,
        state=state,
        door_open_ratio=0.0,
        door_timer_s=0.0,
        stop_queue=stop_queue,
        onboard_requests=(),
        assigned_waiting_requests=waiting,
        passenger_count=pax,
        current_weight_kg=weight_kg,
        capacity_passengers=cap_pax,
        capacity_kg=cap_kg,
    )


def _make_building(elevators: tuple[ElevatorSnapshot, ...]) -> BuildingSnapshot:
    return BuildingSnapshot(
        current_time_s=0.0,
        min_floor=0,
        max_floor=14,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=elevators,
        active_waiting_count=0,
        config_summary={},
    )


def test_fcfs_cycles_deterministically_and_resets_between_runs() -> None:
    cfg = SimulationConfig()
    alloc = FCFSAllocator()
    alloc.on_simulation_start(cfg)

    bldg = _make_building(
        (
            _make_elev(elev_id=0, floor=0),
            _make_elev(elev_id=1, floor=5),
            _make_elev(elev_id=2, floor=10),
        )
    )
    req = _make_req(src=2, target=8)

    first_run = [alloc.allocate(req, bldg) for _ in range(5)]
    assert first_run == [0, 1, 2, 0, 1]

    alloc.on_simulation_start(cfg)
    second_run = [alloc.allocate(req, bldg) for _ in range(3)]
    assert second_run == [0, 1, 2]


def test_nearest_allocator_prefers_closer_car_and_avoids_overloaded_car() -> None:
    alloc = NearestElevatorAllocator()
    alloc.on_simulation_start(SimulationConfig())

    bldg = _make_building(
        (
            _make_elev(elev_id=0, floor=0),
            _make_elev(elev_id=1, floor=8),
            _make_elev(elev_id=2, floor=4),
        )
    )
    assert alloc.allocate(_make_req(src=7, target=12), bldg) == 1

    # Car 1 is closer (floor 7) but full; Car 2 (floor 3) has space
    full_bldg = _make_building(
        (
            _make_elev(elev_id=0, floor=0, pax=10, cap_pax=10),
            _make_elev(elev_id=1, floor=7, pax=9, cap_pax=10),
            _make_elev(elev_id=2, floor=3, pax=2, cap_pax=10),
        )
    )
    assert alloc.allocate(_make_req(src=7, target=12, pax=2, weight_kg=150.0), full_bldg) == 2


def test_scan_look_allocator_prefers_aligned_car_over_counter_direction_car() -> None:
    alloc = SCANLookAllocator()
    alloc.on_simulation_start(SimulationConfig())

    # Call at floor 5 going UP:
    # - Car 0 is closer (floor 6) but moving UP to floor 12 -> passed floor 5!
    # - Car 1 is at floor 2 moving UP to floor 10 -> sweeps cleanly through floor 5!
    bldg = _make_building(
        (
            _make_elev(
                elev_id=0,
                floor=6,
                velocity_mps=2.0,
                direction=Direction.UP,
                state=ElevatorState.CRUISING,
                stop_queue=(12,),
            ),
            _make_elev(
                elev_id=1,
                floor=2,
                velocity_mps=2.0,
                direction=Direction.UP,
                state=ElevatorState.CRUISING,
                stop_queue=(10,),
            ),
        )
    )
    assert alloc.allocate(_make_req(src=5, target=9), bldg) == 1


def test_scan_look_allocator_avoids_car_already_past_braking_commit_distance() -> None:
    alloc = SCANLookAllocator()
    alloc.on_simulation_start(SimulationConfig())

    # v=2.5 m/s, a=1.0 m/s^2 => d_stop = 3.125 m.
    # Call at floor 5 (17.5 m) going UP:
    # - Car 0 is at 15.0 m going UP (delta_y = 2.5 m < 3.125 m): CANNOT stop at floor 5 in time!
    # - Car 1 is IDLE at floor 3 (10.5 m): distance 7.0 m cleanly reachable!
    bldg = _make_building(
        (
            _make_elev(
                elev_id=0,
                floor=4,
                position_m=15.0,
                velocity_mps=2.5,
                direction=Direction.UP,
                state=ElevatorState.CRUISING,
                stop_queue=(14,),
            ),
            _make_elev(
                elev_id=1,
                floor=3,
                position_m=10.5,
                velocity_mps=0.0,
                direction=Direction.IDLE,
                state=ElevatorState.IDLE,
            ),
        )
    )
    assert alloc.allocate(_make_req(src=5, target=9), bldg) == 1


def test_scan_look_treats_empty_open_door_turnaround_as_aligned_at_floor() -> None:
    alloc = SCANLookAllocator()
    alloc.on_simulation_start(SimulationConfig())

    # Car 0 is empty at floor 0, DOORS_OPENING with stale incoming direction=DOWN and stop_queue=().
    # Car 1 is IDLE at floor 0 too, or at floor 0 vs Car 0 with 1 stop? Wait: Car 0 at floor 0
    # vs Car 1 moving UP at floor 0 (passed braking commit?); simpler: _effective_sweep_direction
    # returns IDLE when free turnaround, so dist_m == 0.0 and Car 0 wins over Car 1 at floor 1!
    bldg = _make_building(
        (
            _make_elev(
                elev_id=0,
                floor=0,
                direction=Direction.DOWN,
                state=ElevatorState.DOORS_OPENING,
                stop_queue=(),
            ),
            _make_elev(
                elev_id=1,
                floor=1,
                direction=Direction.IDLE,
                state=ElevatorState.IDLE,
            ),
        )
    )
    assert alloc.allocate(_make_req(src=0, target=8), bldg) == 0
