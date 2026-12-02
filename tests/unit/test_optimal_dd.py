"""Unit tests for OptimalDDAllocator and preemptible idle parking."""

from __future__ import annotations

from elevator_sim.allocators import (
    BUILTIN_ALLOCATORS,
    Allocator,
    OptimalDDAllocator,
    get_builtin_allocator,
)
from elevator_sim.core import (
    BuildingConfig,
    BuildingSnapshot,
    CallRequest,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorsConfig,
    ElevatorSnapshot,
    ElevatorState,
    SimulationConfig,
    SimulationEngine,
    SimulationSettings,
)


def _make_elev(
    eid: int,
    *,
    floor: int = 0,
    direction: Direction = Direction.IDLE,
    state: ElevatorState = ElevatorState.IDLE,
    stop_queue: tuple[int, ...] = (),
    onboard: tuple[CallRequestSnapshot, ...] = (),
    waiting: tuple[CallRequestSnapshot, ...] = (),
    pax: int = 0,
    kg: float = 0.0,
    cap_pax: int = 10,
    cap_kg: float = 800.0,
) -> ElevatorSnapshot:
    return ElevatorSnapshot(
        id=eid,
        position_m=floor * 3.5,
        current_floor=floor,
        velocity_mps=0.0,
        direction=direction,
        state=state,
        door_open_ratio=0.0,
        door_timer_s=0.0,
        stop_queue=stop_queue,
        onboard_requests=onboard,
        assigned_waiting_requests=waiting,
        passenger_count=pax,
        current_weight_kg=kg,
        capacity_passengers=cap_pax,
        capacity_kg=cap_kg,
    )


def _make_building(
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


def _make_req(
    rid: int,
    src: int,
    target: int,
    *,
    call_time: float = 10.0,
    pax: int = 1,
    weight_kg: float = 75.0,
    state: CallState = CallState.PENDING,
) -> CallRequestSnapshot:
    direction = Direction.UP if target > src else Direction.DOWN
    return CallRequestSnapshot(
        id=rid,
        call_time=call_time,
        src=src,
        target=target,
        direction=direction,
        passenger_count=pax,
        weight_kg=weight_kg,
        assigned_elevator_id=None,
        state=state,
    )


def test_optimal_dd_registered_as_builtin() -> None:
    assert "optimal_dd" in BUILTIN_ALLOCATORS
    alloc = get_builtin_allocator("optimal_dd")
    assert isinstance(alloc, OptimalDDAllocator)


def test_anti_starvation_protects_long_waiting_call() -> None:
    alloc = OptimalDDAllocator(starvation_threshold_s=20.0)
    alloc.on_simulation_start(SimulationConfig())

    # E0 has a 60s-old waiting call at floor 2 going DOWN, while currently at floor 4 going UP.
    old_waiting = _make_req(10, src=2, target=0, call_time=10.0, state=CallState.WAITING)
    e0 = _make_elev(
        0,
        floor=4,
        direction=Direction.UP,
        state=ElevatorState.CRUISING,
        stop_queue=(6, 2, 0),
        waiting=(old_waiting,),
    )
    # E1 is slightly further from floor 5, with no starving waiting call.
    e1 = _make_elev(
        1,
        floor=1,
        direction=Direction.UP,
        state=ElevatorState.CRUISING,
        stop_queue=(8,),
    )
    bldg = _make_building((e0, e1), current_time_s=70.0)
    new_call = _make_req(11, src=5, target=9, call_time=70.0)

    decision = alloc.allocate(new_call, bldg)
    assert decision.elevator_id == 1


def test_soft_load_balancing_avoids_crowded_car() -> None:
    alloc = OptimalDDAllocator(load_balance_weight_s=40.0, soft_load_threshold=0.6)
    alloc.on_simulation_start(SimulationConfig())

    # E0 is at floor 0 with 9/10 pax onboard going to floor 10.
    e0 = _make_elev(
        0,
        floor=0,
        direction=Direction.UP,
        state=ElevatorState.IDLE,
        stop_queue=(10,),
        pax=9,
        kg=675.0,
        cap_pax=10,
        cap_kg=800.0,
    )
    # E1 is also at floor 0 and completely empty.
    e1 = _make_elev(1, floor=0, direction=Direction.IDLE, state=ElevatorState.IDLE)
    bldg = _make_building((e0, e1), current_time_s=5.0)
    new_call = _make_req(20, src=0, target=10, call_time=5.0, pax=1, weight_kg=75.0)

    decision = alloc.allocate(new_call, bldg)
    assert decision.elevator_id == 1


def test_up_peak_regime_and_sectoring() -> None:
    alloc = OptimalDDAllocator(sector_bonus_s=6.0, sector_mismatch_penalty_s=4.0)
    alloc.on_simulation_start(SimulationConfig())

    e0 = _make_elev(0, floor=0)
    e1 = _make_elev(1, floor=0)
    bldg = _make_building((e0, e1), current_time_s=20.0, min_floor=0, max_floor=10)

    # Feed 6 up-peak lobby calls to activate up_peak regime.
    for idx in range(1, 7):
        alloc.allocate(_make_req(idx, src=0, target=8, call_time=10.0 + idx), bldg)

    assert alloc._regime == "up_peak"

    # E0 already has a low-sector target (floor 2); E1 is idle at lobby.
    e0_busy = _make_elev(
        0,
        floor=0,
        direction=Direction.UP,
        state=ElevatorState.BOARDING,
        stop_queue=(2,),
        onboard=(_make_req(99, src=0, target=2, call_time=19.0, state=CallState.ONBOARD),),
        pax=1,
        kg=75.0,
    )
    e1_idle = _make_elev(1, floor=0)
    bldg2 = _make_building((e0_busy, e1_idle), current_time_s=21.0, min_floor=0, max_floor=10)

    high_call = _make_req(100, src=0, target=9, call_time=21.0)
    assert alloc.allocate(high_call, bldg2).elevator_id == 1


def test_idle_parking_moves_silently_and_is_preemptible() -> None:
    class _ParkLobbyAllocator(Allocator):
        name = "ParkLobby"
        version = "1.0"

        def allocate(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> int:
            return 0

        def get_idle_parking_targets(self, building: BuildingSnapshot) -> dict[int, int] | None:
            return {0: 0}

    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=1),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=60.0),
    )
    # Call 5 -> 8 leaves car at floor 8; call at t=45s keeps pending heap alive.
    requests = [
        CallRequest(id=1, call_time=0.0, src=5, target=8),
        CallRequest(id=2, call_time=45.0, src=0, target=4),
    ]
    engine = SimulationEngine(config=cfg, allocator=_ParkLobbyAllocator(), requests=requests)

    # Run until t=43s: car should finish req 1 at floor 8 (~27s) and silently park at floor 0.
    while engine.current_time_s < 43.0:
        engine.step()

    elev = engine.building.elevators[0]
    assert elev.nearest_floor() == 0
    assert elev.state is ElevatorState.IDLE
    # Only 2 real stops happened (pickup at 5, dropoff at 8); parking caused 0 door cycles.
    assert elev.total_stops == 2

    res = engine.run_headless()
    assert res.completed_requests == 2
    assert res.unserved_requests == 0
