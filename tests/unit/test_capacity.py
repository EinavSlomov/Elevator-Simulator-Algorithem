from elevator_sim.core.config import BuildingConfig, DoorsConfig, ElevatorsConfig
from elevator_sim.core.elevator import Elevator
from elevator_sim.core.models import CallRequest, CallState, Direction, ElevatorState


def _run_elevator_until_idle(
    elev: Elevator,
    doors_cfg: DoorsConfig,
    *,
    dt: float = 0.05,
    start_t: float = 0.0,
    max_steps: int = 5000,
) -> float:
    t = start_t
    for _ in range(max_steps):
        elev.step(dt, t, doors_cfg)
        t = round(t + dt, 9)
        if elev.state is ElevatorState.IDLE and not elev.onboard and not elev.assigned_waiting:
            return t
    raise AssertionError(
        f"Elevator did not finish within {max_steps} steps "
        f"(state={elev.state}, onboard={len(elev.onboard)}, waiting={len(elev.assigned_waiting)})"
    )


def test_passenger_count_overflow_requeues_and_serves_all() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=4, capacity_kg=800.0)
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    g1 = CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=3, weight_kg=225.0)
    g2 = CallRequest(id=2, call_time=0.1, src=0, target=5, passenger_count=3, weight_kg=225.0)
    elev.assign_call(g1)
    elev.assign_call(g2)

    t = 0.0
    for _ in range(500):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
        if elev.state is ElevatorState.DOORS_CLOSING:
            break

    # First stop boards g1 (3 pax), leaves g2 (3+3=6 > 4) WAITING, increments overflow once
    assert g1.state is CallState.ONBOARD
    assert g2.state is CallState.WAITING
    assert elev.capacity_overflow_count == 1
    assert 0 in elev.stop_queue

    _run_elevator_until_idle(elev, doors_cfg, start_t=t)
    assert g1.state is CallState.COMPLETED
    assert g2.state is CallState.COMPLETED
    assert g2.pickup_time is not None and g2.pickup_time > g1.dropoff_time  # type: ignore[operator]


def test_weight_capacity_overflow_requeues_and_serves_all() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=150.0)
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    r1 = CallRequest(id=1, call_time=0.0, src=0, target=4, passenger_count=1, weight_kg=90.0)
    r2 = CallRequest(id=2, call_time=0.1, src=0, target=4, passenger_count=1, weight_kg=90.0)
    elev.assign_call(r1)
    elev.assign_call(r2)

    t = 0.0
    for _ in range(500):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
        if elev.state is ElevatorState.DOORS_CLOSING:
            break

    assert r1.state is CallState.ONBOARD
    assert r2.state is CallState.WAITING
    assert elev.capacity_overflow_count == 1

    _run_elevator_until_idle(elev, doors_cfg, start_t=t)
    assert r1.state is CallState.COMPLETED
    assert r2.state is CallState.COMPLETED
    assert r2.pickup_time is not None and r2.pickup_time > r1.dropoff_time  # type: ignore[operator]


def test_turnaround_overflow_at_min_floor_does_not_livelock() -> None:
    bldg_cfg = BuildingConfig(min_floor=-2, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=4, capacity_kg=800.0)
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    # Simulate car decelerating DOWN into boundary floor -2 with 2 overflowing UP requests
    elev = Elevator(0, -1, elev_cfg, bldg_cfg, doors_cfg=doors_cfg)
    elev.state = ElevatorState.DECELERATING
    elev.direction = Direction.DOWN
    elev.velocity_mps = -1.0
    elev.position_m = bldg_cfg.floor_to_meters(-2) + 0.1

    g1 = CallRequest(id=1, call_time=0.0, src=-2, target=3, passenger_count=3, weight_kg=225.0)
    g2 = CallRequest(id=2, call_time=0.1, src=-2, target=3, passenger_count=3, weight_kg=225.0)
    elev.assign_call(g1)
    elev.assign_call(g2)

    t = 0.0
    for _ in range(500):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
        if elev.state is ElevatorState.ACCELERATING:
            break

    assert elev.state is ElevatorState.ACCELERATING
    assert elev.direction is Direction.UP
    assert g1.state is CallState.ONBOARD
    assert g2.state is CallState.WAITING
    assert elev.capacity_overflow_count == 1
    assert elev.stop_queue == [3, -2, 3]

    _run_elevator_until_idle(elev, doors_cfg, start_t=t)
    assert g1.state is CallState.COMPLETED
    assert g2.state is CallState.COMPLETED
    assert elev.total_stops <= 6


def test_partial_boarding_skips_oversized_group_and_boards_smaller_following_call() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=4, capacity_kg=800.0)
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    elev = Elevator(0, 0, elev_cfg, bldg_cfg, doors_cfg=doors_cfg)
    r_init = CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=2, weight_kg=150.0)
    r_big = CallRequest(id=2, call_time=0.1, src=0, target=4, passenger_count=3, weight_kg=225.0)
    r_small = CallRequest(id=3, call_time=0.2, src=0, target=6, passenger_count=1, weight_kg=75.0)
    elev.assign_call(r_init)
    elev.assign_call(r_big)
    elev.assign_call(r_small)

    t = 0.0
    for _ in range(500):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
        if elev.state is ElevatorState.DOORS_CLOSING:
            break

    assert r_init.state is CallState.ONBOARD
    assert r_small.state is CallState.ONBOARD
    assert r_big.state is CallState.WAITING
    assert elev.capacity_overflow_count == 1
    # Deferred r_big's return leg (0 -> 4) must already appear cleanly after Leg 1 (5, 6)
    assert elev.stop_queue == [5, 6, 0, 4]

    _run_elevator_until_idle(elev, doors_cfg, start_t=t)
    assert r_init.state is CallState.COMPLETED
    assert r_small.state is CallState.COMPLETED
    assert r_big.state is CallState.COMPLETED
