from dataclasses import FrozenInstanceError

import pytest

from elevator_sim.core.models import (
    BuildingSnapshot,
    CallEvent,
    CallEventType,
    CallRequest,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    StopEvent,
)


def test_enums_match_spec_values() -> None:
    assert Direction.DOWN == -1
    assert Direction.IDLE == 0
    assert Direction.UP == 1

    assert [s.value for s in CallState] == [
        "PENDING",
        "WAITING",
        "ONBOARD",
        "COMPLETED",
        "UNSERVED",
    ]
    assert [s.value for s in ElevatorState] == [
        "IDLE",
        "ACCELERATING",
        "CRUISING",
        "DECELERATING",
        "DOORS_OPENING",
        "BOARDING",
        "DOORS_CLOSING",
    ]


def test_call_request_direction_and_timing_properties() -> None:
    up_req = CallRequest(id=1, call_time=2.5, src=0, target=10, passenger_count=2, weight_kg=150.0)
    down_req = CallRequest(id=2, call_time=5.0, src=8, target=0)

    assert up_req.direction is Direction.UP
    assert down_req.direction is Direction.DOWN
    assert up_req.state is CallState.PENDING
    assert up_req.wait_time is None
    assert up_req.ride_time is None
    assert up_req.total_time is None

    up_req.pickup_time = 6.0
    assert up_req.wait_time == pytest.approx(3.5)
    assert up_req.ride_time is None
    assert up_req.total_time is None

    up_req.dropoff_time = 18.5
    assert up_req.ride_time == pytest.approx(12.5)
    assert up_req.total_time == pytest.approx(16.0)

    # total_time requires both pickup_time and dropoff_time (I2)
    no_pickup = CallRequest(id=3, call_time=1.0, src=0, target=4)
    no_pickup.dropoff_time = 10.0
    assert no_pickup.total_time is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"id": 0, "call_time": 0.0, "src": 0, "target": 1},
        {"id": True, "call_time": 0.0, "src": 0, "target": 1},
        {"id": 1, "call_time": False, "src": 0, "target": 1},
        {"id": 1, "call_time": -0.1, "src": 0, "target": 1},
        {"id": 1, "call_time": float("nan"), "src": 0, "target": 1},
        {"id": 1, "call_time": 0.0, "src": 3, "target": 3},
        {"id": 1, "call_time": 0.0, "src": 0.5, "target": 2},
        {"id": 1, "call_time": 0.0, "src": False, "target": 2},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 2.5},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "passenger_count": 0},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "passenger_count": True},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "passenger_count": 1.5},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "weight_kg": 0.0},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "weight_kg": True},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "weight_kg": float("inf")},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "assigned_elevator_id": -1},
        {"id": 1, "call_time": 0.0, "src": 0, "target": 1, "assigned_elevator_id": True},
        {"id": 1, "call_time": 5.0, "src": 0, "target": 1, "assignment_time": 4.0},
        {"id": 1, "call_time": 5.0, "src": 0, "target": 1, "pickup_time": 4.0},
        {
            "id": 1,
            "call_time": 1.0,
            "src": 0,
            "target": 1,
            "assignment_time": 3.0,
            "pickup_time": 2.0,
        },
        {"id": 1, "call_time": 1.0, "src": 0, "target": 1, "dropoff_time": 5.0},
        {
            "id": 1,
            "call_time": 1.0,
            "src": 0,
            "target": 1,
            "pickup_time": 5.0,
            "dropoff_time": 4.0,
        },
        {
            "id": 1,
            "call_time": 1.0,
            "src": 0,
            "target": 1,
            "pickup_time": 2.0,
            "dropoff_time": float("nan"),
        },
    ],
)
def test_call_request_validation_rejects_invalid_inputs(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        CallRequest(**kwargs)  # type: ignore[arg-type]


def test_snapshot_isolation_from_live_mutation() -> None:
    req = CallRequest(id=7, call_time=1.0, src=1, target=9)
    snap = req.to_snapshot()

    assert isinstance(snap, CallRequestSnapshot)
    assert snap.state is CallState.PENDING
    assert snap.assigned_elevator_id is None
    assert snap.direction is Direction.UP

    req.state = CallState.ONBOARD
    req.assigned_elevator_id = 2
    req.pickup_time = 4.5

    assert snap.state is CallState.PENDING
    assert snap.assigned_elevator_id is None


def test_snapshots_are_deeply_immutable() -> None:
    req_snap = CallRequest(id=1, call_time=0.0, src=0, target=5).to_snapshot()
    caller_stop_queue = [5]
    caller_assigned = [req_snap]
    elev_snap = ElevatorSnapshot(
        id=0,
        position_m=0.0,
        current_floor=0,
        velocity_mps=0.0,
        direction=Direction.IDLE,
        state=ElevatorState.IDLE,
        door_open_ratio=0.0,
        door_timer_s=0.0,
        stop_queue=caller_stop_queue,  # type: ignore[arg-type]
        onboard_requests=[],  # type: ignore[arg-type]
        assigned_waiting_requests=caller_assigned,  # type: ignore[arg-type]
        passenger_count=0,
        current_weight_kg=0.0,
        capacity_passengers=10,
        capacity_kg=800.0,
        door_obstructed=True,
        door_reopen_count_this_stop=2,
    )
    caller_elevators = [elev_snap]
    raw_summary = {
        "building": {"name": "Ariel", "floors": [0, 1, 2], "tags": {"smart"}},
        "raw": bytearray(b"abc"),
    }
    bldg_snap = BuildingSnapshot(
        current_time_s=12.5,
        min_floor=0,
        max_floor=14,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=caller_elevators,  # type: ignore[arg-type]
        active_waiting_count=1,
        config_summary=raw_summary,
    )

    assert isinstance(elev_snap.stop_queue, tuple)
    assert isinstance(elev_snap.onboard_requests, tuple)
    assert isinstance(elev_snap.assigned_waiting_requests, tuple)
    assert isinstance(bldg_snap.elevators, tuple)
    assert elev_snap.door_obstructed is True
    assert elev_snap.door_reopen_count_this_stop == 2

    # Mutating caller lists/sets/bytearrays does not affect frozen snapshots (I1)
    caller_stop_queue.append(99)
    caller_assigned.clear()
    caller_elevators.clear()
    raw_summary["building"]["name"] = "ExternalMutation"
    raw_summary["building"]["tags"].add("hacked")  # type: ignore[union-attr]
    raw_summary["raw"].extend(b"xyz")  # type: ignore[union-attr]

    assert elev_snap.stop_queue == (5,)
    assert len(elev_snap.assigned_waiting_requests) == 1
    assert len(bldg_snap.elevators) == 1
    assert bldg_snap.config_summary["building"]["name"] == "Ariel"
    assert isinstance(bldg_snap.config_summary["building"]["floors"], tuple)
    assert isinstance(bldg_snap.config_summary["building"]["tags"], frozenset)
    assert bldg_snap.config_summary["building"]["tags"] == frozenset({"smart"})
    assert isinstance(bldg_snap.config_summary["raw"], bytes)
    assert bldg_snap.config_summary["raw"] == b"abc"

    with pytest.raises(FrozenInstanceError):
        req_snap.assigned_elevator_id = 1  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        elev_snap.position_m = 7.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        elev_snap.door_obstructed = False  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        bldg_snap.active_waiting_count = 0  # type: ignore[misc]

    with pytest.raises(TypeError):
        bldg_snap.config_summary["new_key"] = 123  # type: ignore[index]
    with pytest.raises(TypeError):
        bldg_snap.config_summary["building"]["name"] = "Mutated"


def test_event_dtos_immutable_and_validated() -> None:
    assert [t.value for t in CallEventType] == ["CALL", "BOARD", "ALIGHT"]

    stop = StopEvent(
        time_s=14.8,
        elevator_id=2,
        stop_floor=9,
        boarded=0,
        alighted=2,
        dwell_s=2.0,
    )
    call = CallEvent(
        event_type="CALL",
        time_s=0.45,
        request_id=1,
        elevator_id=2,
        src=0,
        target=11,
        passenger_count=1,
    )

    assert stop.stop_floor == 9
    assert call.elevator_id == 2
    assert call.event_type is CallEventType.CALL

    with pytest.raises(FrozenInstanceError):
        stop.dwell_s = 3.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        call.elevator_id = 0  # type: ignore[misc]

    with pytest.raises(ValueError):
        CallEvent(
            event_type="INVALID",
            time_s=0.0,
            request_id=1,
            elevator_id=0,
            src=0,
            target=1,
            passenger_count=1,
        )
    with pytest.raises(ValueError):
        CallEvent(
            event_type=CallEventType.BOARD,
            time_s=0.0,
            request_id=1,
            elevator_id=-1,
            src=0,
            target=1,
            passenger_count=1,
        )
    with pytest.raises(ValueError):
        StopEvent(
            time_s=float("nan"),
            elevator_id=0,
            stop_floor=0,
            boarded=0,
            alighted=0,
            dwell_s=1.0,
        )
    with pytest.raises(ValueError):
        StopEvent(
            time_s=1.0,
            elevator_id=0,
            stop_floor=0,
            boarded=-1,
            alighted=0,
            dwell_s=1.0,
        )
