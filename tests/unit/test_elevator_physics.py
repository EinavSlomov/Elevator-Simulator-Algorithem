from dataclasses import FrozenInstanceError

import pytest

from elevator_sim.core.config import BuildingConfig, DoorsConfig, ElevatorsConfig
from elevator_sim.core.interfaces import AllocationDecision
from elevator_sim.core.models import (
    CallRequest,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)


def test_allocation_decision_immutable() -> None:
    decision = AllocationDecision(
        elevator_id=1,
        stop_queue_override=[3, 5],
        metadata={"reason": "grouped", "tags": ["up"]},
    )

    assert decision.elevator_id == 1
    assert decision.stop_queue_override == (3, 5)
    assert decision.metadata["reason"] == "grouped"
    assert decision.metadata["tags"] == ("up",)

    with pytest.raises(FrozenInstanceError):
        decision.elevator_id = 2  # type: ignore[misc]
    with pytest.raises(TypeError):
        decision.metadata["reason"] = "changed"  # type: ignore[index]

    with pytest.raises(ValueError):
        AllocationDecision(elevator_id=-1)
    with pytest.raises(ValueError):
        AllocationDecision(elevator_id=True)
    with pytest.raises(ValueError):
        AllocationDecision(elevator_id=0, stop_queue_override="35")

    bad_elem_decision = AllocationDecision(elevator_id=0, stop_queue_override=[3.0, 5])  # type: ignore[list-item]
    assert bad_elem_decision.stop_queue_override == (3.0, 5)


def test_single_floor_triangle_and_multi_floor_trapezoid_motion() -> None:
    from elevator_sim.core.elevator import Elevator

    bldg_cfg = BuildingConfig(min_floor=0, max_floor=14, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(
        count=1,
        capacity_passengers=10,
        capacity_kg=800.0,
        max_speed_mps=2.5,
        acceleration_mps2=1.0,
    )
    doors_cfg = DoorsConfig()
    dt = 0.05

    # 1-floor trip (0 -> 1, 3.5m): triangular profile (never reaches v_max cruise)
    elev_short = Elevator(0, 0, elev_cfg, bldg_cfg)
    elev_short.set_stop_queue([1])
    elev_short.state = ElevatorState.ACCELERATING
    elev_short.direction = Direction.UP

    seen_states: set[ElevatorState] = set()
    t = 0.0
    for _ in range(400):
        elev_short.step(dt, t, doors_cfg)
        seen_states.add(elev_short.state)
        t += dt
        if elev_short.state is ElevatorState.DOORS_OPENING:
            break

    assert ElevatorState.ACCELERATING in seen_states
    assert ElevatorState.DECELERATING in seen_states
    assert ElevatorState.CRUISING not in seen_states
    assert elev_short.state is ElevatorState.DOORS_OPENING
    assert elev_short.position_m == pytest.approx(3.5, abs=1e-9)
    assert elev_short.velocity_mps == pytest.approx(0.0, abs=1e-9)
    assert elev_short.total_distance_m == pytest.approx(3.5, abs=1e-6)
    assert elev_short.total_stops == 1
    assert elev_short.stop_queue == []

    # 6-floor trip (0 -> 6, 21.0m): full trapezoidal profile
    elev_long = Elevator(0, 0, elev_cfg, bldg_cfg)
    elev_long.set_stop_queue([6])
    elev_long.state = ElevatorState.ACCELERATING
    elev_long.direction = Direction.UP

    long_states: set[ElevatorState] = set()
    max_v = 0.0
    t = 0.0
    for _ in range(600):
        elev_long.step(dt, t, doors_cfg)
        long_states.add(elev_long.state)
        max_v = max(max_v, abs(elev_long.velocity_mps))
        t += dt
        if elev_long.state is ElevatorState.DOORS_OPENING:
            break

    assert ElevatorState.ACCELERATING in long_states
    assert ElevatorState.CRUISING in long_states
    assert ElevatorState.DECELERATING in long_states
    assert max_v == pytest.approx(2.5, abs=1e-6)
    assert elev_long.state is ElevatorState.DOORS_OPENING
    assert elev_long.position_m == pytest.approx(21.0, abs=1e-9)
    assert elev_long.velocity_mps == pytest.approx(0.0, abs=1e-9)
    assert elev_long.total_distance_m == pytest.approx(21.0, abs=1e-6)
    assert elev_long.total_stops == 1


def test_braking_distance_commit_rule() -> None:
    from elevator_sim.core.elevator import Elevator

    bldg_cfg = BuildingConfig(min_floor=0, max_floor=14, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(max_speed_mps=2.5, acceleration_mps2=1.0)
    elev = Elevator(0, 0, elev_cfg, bldg_cfg)

    # At floor 0 heading UP at 2.5 m/s, stopping distance is 2.5^2 / (2*1.0) = 3.125m
    elev.position_m = 2.0  # floor 1 is 1.5m ahead (< 3.125m), floor 2 is 5.0m ahead (>= 3.125m)
    elev.velocity_mps = 2.5
    elev.direction = Direction.UP
    elev.state = ElevatorState.CRUISING

    assert elev.braking_distance_m() == pytest.approx(3.125)
    assert elev.can_stop_at_floor(1) is False
    assert elev.can_stop_at_floor(2) is True
    assert elev.can_stop_at_floor(0) is False

    # Defer close same-direction call (1 -> 3) to Leg 3 after onboard target 6
    onboard_req = CallRequest(id=1, call_time=0.0, src=0, target=6, state=CallState.ONBOARD)
    elev.onboard.append(onboard_req)
    elev.assign_call(CallRequest(id=2, call_time=0.5, src=1, target=3))
    assert elev.stop_queue == [6, 1, 3]


def test_three_leg_directional_look_canonical_cases() -> None:
    from elevator_sim.core.elevator import Elevator

    bldg_cfg = BuildingConfig(min_floor=0, max_floor=14, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(max_speed_mps=2.5, acceleration_mps2=1.0)

    # 1. IDLE at 0 + (5 -> 2) -> [5, 2]
    e1 = Elevator(0, 0, elev_cfg, bldg_cfg)
    e1.assign_call(CallRequest(id=1, call_time=0.0, src=5, target=2))
    assert e1.stop_queue == [5, 2]

    # 2. Moving UP at 2 heading to [10] + (5 -> 2) -> [10, 5, 2]
    e2 = Elevator(0, 2, elev_cfg, bldg_cfg)
    e2.state = ElevatorState.ACCELERATING
    e2.direction = Direction.UP
    e2.velocity_mps = 1.0
    e2.onboard.append(CallRequest(id=1, call_time=0.0, src=0, target=10, state=CallState.ONBOARD))
    e2.assign_call(CallRequest(id=2, call_time=0.5, src=5, target=2))
    assert e2.stop_queue == [10, 5, 2]

    # 3. Moving UP at 1 heading to [3] + (5 -> 2) -> [3, 5, 2]
    e3 = Elevator(0, 1, elev_cfg, bldg_cfg)
    e3.state = ElevatorState.ACCELERATING
    e3.direction = Direction.UP
    e3.velocity_mps = 0.5
    e3.onboard.append(CallRequest(id=1, call_time=0.0, src=0, target=3, state=CallState.ONBOARD))
    e3.assign_call(CallRequest(id=2, call_time=0.5, src=5, target=2))
    assert e3.stop_queue == [3, 5, 2]

    # 4. Moving UP at 1 heading to [10] + (3 -> 7) -> [3, 7, 10]
    e4 = Elevator(0, 1, elev_cfg, bldg_cfg)
    e4.state = ElevatorState.ACCELERATING
    e4.direction = Direction.UP
    e4.velocity_mps = 0.5
    e4.onboard.append(CallRequest(id=1, call_time=0.0, src=0, target=10, state=CallState.ONBOARD))
    e4.assign_call(CallRequest(id=2, call_time=0.5, src=3, target=7))
    assert e4.stop_queue == [3, 7, 10]

    # 5. Moving UP at 8 heading to [10] + (3 -> 7) -> [10, 3, 7]
    e5 = Elevator(0, 8, elev_cfg, bldg_cfg)
    e5.state = ElevatorState.CRUISING
    e5.direction = Direction.UP
    e5.velocity_mps = 2.0
    e5.onboard.append(CallRequest(id=1, call_time=0.0, src=0, target=10, state=CallState.ONBOARD))
    e5.assign_call(CallRequest(id=2, call_time=0.5, src=3, target=7))
    assert e5.stop_queue == [10, 3, 7]

    # 6. Moving UP at 1 with onboard (1->5), (1->10) + waiting (5->2) -> [5, 10, 5, 2]
    e6 = Elevator(0, 1, elev_cfg, bldg_cfg)
    e6.state = ElevatorState.ACCELERATING
    e6.direction = Direction.UP
    e6.velocity_mps = 0.5
    e6.onboard.append(CallRequest(id=1, call_time=0.0, src=1, target=5, state=CallState.ONBOARD))
    e6.onboard.append(CallRequest(id=2, call_time=0.0, src=1, target=10, state=CallState.ONBOARD))
    e6.assign_call(CallRequest(id=3, call_time=0.5, src=5, target=2))
    assert e6.stop_queue == [5, 10, 5, 2]


def test_elevator_capacity_helpers_and_snapshot() -> None:
    from elevator_sim.core.elevator import Elevator

    bldg_cfg = BuildingConfig(min_floor=-2, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=4, capacity_kg=300.0)
    elev = Elevator(2, -1, elev_cfg, bldg_cfg)

    assert elev.position_m == pytest.approx(-3.5)
    assert elev.nearest_floor() == -1

    elev.onboard.append(
        CallRequest(
            id=1,
            call_time=0.0,
            src=-1,
            target=4,
            passenger_count=3,
            weight_kg=220.0,
            state=CallState.ONBOARD,
        )
    )
    assert elev.current_passenger_count() == 3
    assert elev.current_weight_kg() == pytest.approx(220.0)
    assert elev.can_fit(CallRequest(id=2, call_time=1.0, src=0, target=2, weight_kg=80.0)) is True
    assert (
        elev.can_fit(
            CallRequest(id=3, call_time=1.0, src=0, target=2, passenger_count=2, weight_kg=80.0)
        )
        is False
    )
    assert (
        elev.can_fit(
            CallRequest(id=4, call_time=1.0, src=0, target=2, passenger_count=1, weight_kg=85.0)
        )
        is False
    )

    elev.set_stop_queue([4, 4, 2, 2, 0])
    assert elev.stop_queue == [4, 2, 0]

    snap = elev.to_snapshot()
    assert isinstance(snap, ElevatorSnapshot)
    assert snap.id == 2
    assert snap.current_floor == -1
    assert snap.stop_queue == (4, 2, 0)
    assert snap.passenger_count == 3
    assert snap.current_weight_kg == pytest.approx(220.0)


def test_insert_call_default_look_preserves_existing_calls() -> None:
    from elevator_sim.core.elevator import Elevator

    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(max_speed_mps=2.5, acceleration_mps2=1.0)
    elev = Elevator(0, 1, elev_cfg, bldg_cfg)
    elev.state = ElevatorState.ACCELERATING
    elev.direction = Direction.UP
    elev.velocity_mps = 0.5
    elev.onboard.append(CallRequest(id=1, call_time=0.0, src=0, target=10, state=CallState.ONBOARD))
    elev.rebuild_default_look_queue()

    elev.insert_call_default_look(3, 7)
    assert elev.stop_queue == [3, 7, 10]

    with pytest.raises(ValueError):
        elev.insert_call_default_look(3, 3)
    with pytest.raises(ValueError):
        elev.insert_call_default_look(-1, 5)


def test_can_stop_at_floor_preserves_committed_decelerating_stop() -> None:
    from elevator_sim.core.elevator import Elevator

    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(max_speed_mps=2.5, acceleration_mps2=1.0)
    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    elev.set_stop_queue([2])
    elev.state = ElevatorState.DECELERATING
    elev.direction = Direction.UP
    # Place elevator slightly past ideal stopping distance (e.g., from sub-tick alignment),
    # while still short of floor 2 (7.0 m).
    elev.position_m = 5.1
    elev.velocity_mps = 2.0  # d_stop = 2.0^2 / (2*1.0) = 2.0m > 1.9m remaining

    assert elev.can_stop_at_floor(2) is True
    assert elev.can_stop_at_floor(1) is False
