import pytest

from elevator_sim.core.config import BuildingConfig, DoorsConfig, ElevatorsConfig
from elevator_sim.core.elevator import Elevator
from elevator_sim.core.models import (
    CallEvent,
    CallEventType,
    CallRequest,
    CallState,
    ElevatorState,
    StopEvent,
)


def _step_until(
    elev: Elevator,
    doors_cfg: DoorsConfig,
    predicate,
    *,
    dt: float = 0.05,
    start_t: float = 0.0,
    max_steps: int = 2000,
) -> tuple[float, list[StopEvent | CallEvent]]:
    events: list[StopEvent | CallEvent] = []
    t = start_t
    for _ in range(max_steps):
        if predicate(elev, events):
            return t, events
        events.extend(elev.step(dt, t, doors_cfg))
        t = round(t + dt, 9)
    raise AssertionError(f"Predicate not satisfied within {max_steps} steps (state={elev.state})")


def test_dwell_time_scales_with_boarding_and_alighting_counts() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=1000.0)
    doors_cfg = DoorsConfig(
        open_time_s=1.0,
        close_time_s=1.0,
        min_dwell_s=2.0,
        boarding_time_per_person_s=0.8,
        alighting_time_per_person_s=0.6,
        close_extra_per_person_s=0.25,
    )

    # Case A: 1 person boarding -> 0.8s < min_dwell_s (2.0s) => dwell ~2.0s
    e_small = Elevator(0, 0, elev_cfg, bldg_cfg)
    req = CallRequest(id=1, call_time=0.0, src=0, target=4, passenger_count=1, weight_kg=75.0)
    e_small.assign_call(req)
    t_board, _ = _step_until(
        e_small, doors_cfg, lambda e, _: e.state is ElevatorState.BOARDING
    )
    t_close, _ = _step_until(
        e_small,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.DOORS_CLOSING,
        start_t=t_board,
    )
    assert t_close - t_board == pytest.approx(2.0, abs=0.06)

    # Case B: 4 alighting + 4 boarding -> 4*0.6 + 4*0.8 = 5.6s > min_dwell_s
    e_busy = Elevator(0, 3, elev_cfg, bldg_cfg)
    e_busy.onboard.append(
        CallRequest(
            id=1,
            call_time=0.0,
            src=0,
            target=3,
            passenger_count=4,
            weight_kg=300.0,
            state=CallState.ONBOARD,
        )
    )
    e_busy.assign_call(
        CallRequest(id=2, call_time=0.0, src=3, target=8, passenger_count=4, weight_kg=300.0)
    )
    e_busy.set_stop_queue([3, 8])
    e_busy.state = ElevatorState.DOORS_OPENING
    e_busy.door_timer_s = doors_cfg.open_time_s

    t_b2, ev_open = _step_until(
        e_busy, doors_cfg, lambda e, _: e.state is ElevatorState.BOARDING
    )
    assert any(
        isinstance(ev, CallEvent) and ev.event_type is CallEventType.ALIGHT for ev in ev_open
    )
    assert any(
        isinstance(ev, CallEvent) and ev.event_type is CallEventType.BOARD for ev in ev_open
    )

    t_c2, _ = _step_until(
        e_busy,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.DOORS_CLOSING,
        start_t=t_b2,
    )
    assert t_c2 - t_b2 == pytest.approx(5.6, abs=0.06)

    _, ev_done = _step_until(
        e_busy,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.ACCELERATING,
        start_t=t_c2,
    )
    stops = [ev for ev in ev_done if isinstance(ev, StopEvent)]
    assert len(stops) == 1
    assert stops[0].boarded == 4
    assert stops[0].alighted == 4
    assert stops[0].dwell_s == pytest.approx(5.6, abs=0.06)


def test_door_closing_duration_scales_with_boarded_crowd() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=1000.0)
    doors_cfg = DoorsConfig(
        open_time_s=1.0,
        close_time_s=1.8,
        min_dwell_s=2.0,
        boarding_time_per_person_s=0.5,
        alighting_time_per_person_s=0.5,
        close_extra_per_person_s=0.25,
    )

    # 0 boarded (1 alighting only) -> close_time = 1.8s
    e_empty = Elevator(0, 2, elev_cfg, bldg_cfg)
    e_empty.onboard.append(
        CallRequest(
            id=1,
            call_time=0.0,
            src=0,
            target=2,
            passenger_count=1,
            weight_kg=75.0,
            state=CallState.ONBOARD,
        )
    )
    e_empty.state = ElevatorState.DOORS_OPENING
    e_empty.door_timer_s = doors_cfg.open_time_s
    t_close_start, _ = _step_until(
        e_empty, doors_cfg, lambda e, _: e.state is ElevatorState.DOORS_CLOSING
    )
    t_close_end, _ = _step_until(
        e_empty,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.IDLE,
        start_t=t_close_start,
    )
    assert t_close_end - t_close_start == pytest.approx(1.8, abs=0.06)

    # 6 boarded -> close_time = 1.8 + 6 * 0.25 = 3.3s
    e_crowd = Elevator(0, 0, elev_cfg, bldg_cfg)
    e_crowd.assign_call(
        CallRequest(id=2, call_time=0.0, src=0, target=5, passenger_count=6, weight_kg=450.0)
    )
    t_c_start, _ = _step_until(
        e_crowd, doors_cfg, lambda e, _: e.state is ElevatorState.DOORS_CLOSING
    )
    t_c_end, _ = _step_until(
        e_crowd,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.ACCELERATING,
        start_t=t_c_start,
    )
    assert t_c_end - t_c_start == pytest.approx(3.3, abs=0.06)


def test_late_arrival_during_boarding_boards_and_extends_dwell() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=1000.0)
    doors_cfg = DoorsConfig(
        open_time_s=1.0,
        close_time_s=1.5,
        min_dwell_s=2.0,
        boarding_time_per_person_s=0.8,
        alighting_time_per_person_s=0.6,
        close_extra_per_person_s=0.2,
    )

    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    r1 = CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=1, weight_kg=75.0)
    elev.assign_call(r1)
    t, _ = _step_until(elev, doors_cfg, lambda e, _: e.state is ElevatorState.BOARDING)

    # Step halfway into dwell, then arrive late with 2 more passengers
    for _ in range(10):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
    timer_before = elev.door_timer_s

    r2 = CallRequest(id=2, call_time=t, src=0, target=7, passenger_count=2, weight_kg=150.0)
    elev.assign_call(r2)
    events = elev.step(0.05, t, doors_cfg)

    assert r2.state is CallState.ONBOARD
    assert any(
        isinstance(ev, CallEvent) and ev.event_type is CallEventType.BOARD and ev.request_id == 2
        for ev in events
    )
    assert elev.door_timer_s == pytest.approx(timer_before + 2 * 0.8 - 0.05, abs=1e-6)


def test_late_arrival_during_doors_closing_triggers_reopen_and_cap() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=1000.0)
    doors_cfg = DoorsConfig(
        open_time_s=1.0,
        close_time_s=1.5,
        min_dwell_s=1.0,
        boarding_time_per_person_s=0.5,
        alighting_time_per_person_s=0.5,
        close_extra_per_person_s=0.0,
        max_door_reopens=2,
    )

    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    elev.assign_call(CallRequest(id=1, call_time=0.0, src=0, target=6, passenger_count=1))
    t, _ = _step_until(elev, doors_cfg, lambda e, _: e.state is ElevatorState.DOORS_CLOSING)

    # Advance 0.5s into closing so doors are ~2/3 open, then trigger 2 re-opens
    for reopen_idx in range(1, 3):
        for _ in range(10):
            elev.step(0.05, t, doors_cfg)
            t = round(t + 0.05, 9)
        late_req = CallRequest(
            id=10 + reopen_idx, call_time=t, src=0, target=6, passenger_count=1
        )
        elev.assign_call(late_req)
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)

        assert elev.state is ElevatorState.DOORS_OPENING
        assert elev.door_obstructed is True
        assert elev.door_reopen_count_this_stop == reopen_idx
        assert elev.total_door_reopens == reopen_idx

        t, _ = _step_until(
            elev,
            doors_cfg,
            lambda e, _: e.state is ElevatorState.DOORS_CLOSING,
            start_t=t,
        )
        assert late_req.state is CallState.ONBOARD

    # 3rd late arrival exceeds max_door_reopens=2: must NOT reopen; rider waits for return
    for _ in range(5):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
    third_late = CallRequest(id=99, call_time=t, src=0, target=6, passenger_count=1)
    elev.assign_call(third_late)
    t, ev_close = _step_until(
        elev,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.ACCELERATING,
        start_t=t,
    )

    assert elev.total_door_reopens == 2
    assert elev.door_reopen_count_this_stop == 0
    assert elev.door_obstructed is False
    assert third_late.state is CallState.WAITING
    assert 0 in elev.stop_queue  # floor 0 scheduled for return visit

    stops = [ev for ev in ev_close if isinstance(ev, StopEvent)]
    assert len(stops) == 1
    assert stops[0].boarded == 3


def test_counter_direction_rider_waits_for_return_sweep() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=1000.0)
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    r_up_0 = CallRequest(id=1, call_time=0.0, src=0, target=8)
    elev.assign_call(r_up_0)

    # Board at 0 and start moving UP toward 8
    t, _ = _step_until(elev, doors_cfg, lambda e, _: e.state is ElevatorState.ACCELERATING)
    r_up_5 = CallRequest(id=2, call_time=t, src=5, target=8)
    r_down_5 = CallRequest(id=3, call_time=t, src=5, target=1)
    elev.assign_call(r_up_5)
    elev.assign_call(r_down_5)
    assert elev.stop_queue == [5, 8, 5, 1]

    # Stop at floor 5 heading UP: r_up_5 boards, r_down_5 MUST remain WAITING (not overflow!)
    t, _ = _step_until(
        elev,
        doors_cfg,
        lambda e, _: e.nearest_floor() == 5 and e.state is ElevatorState.DOORS_CLOSING,
        start_t=t,
    )
    assert r_up_5.state is CallState.ONBOARD
    assert r_down_5.state is CallState.WAITING
    assert elev.capacity_overflow_count == 0

    # Complete UP sweep to 8, return to 5, board r_down_5, and deliver to 1
    t, _ = _step_until(
        elev,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.IDLE and not e.onboard and not e.assigned_waiting,
        start_t=t,
        max_steps=4000,
    )
    assert r_up_0.state is CallState.COMPLETED
    assert r_up_5.state is CallState.COMPLETED
    assert r_down_5.state is CallState.COMPLETED
    assert r_down_5.pickup_time is not None and r_down_5.pickup_time > r_up_0.dropoff_time  # type: ignore[operator]


def test_idle_elevator_at_source_opens_doors_without_moving() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig()
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    elev = Elevator(0, 3, elev_cfg, bldg_cfg)
    req = CallRequest(id=1, call_time=0.0, src=3, target=7)
    elev.assign_call(req)

    elev.step(0.05, 0.0, doors_cfg)
    assert elev.state is ElevatorState.DOORS_OPENING
    assert elev.total_distance_m == 0.0

    _step_until(
        elev,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.IDLE and req.state is CallState.COMPLETED,
        start_t=0.05,
        max_steps=2000,
    )
    assert req.state is CallState.COMPLETED
    assert elev.nearest_floor() == 7


def test_same_floor_idle_assignment_opens_doors_immediately_exact_ticks() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig()
    doors_cfg = DoorsConfig(open_time_s=1.5, close_time_s=1.0, min_dwell_s=0.5)

    # With doors_cfg bound (as Building does), assign_call enters DOORS_OPENING immediately.
    elev = Elevator(0, 3, elev_cfg, bldg_cfg, doors_cfg=doors_cfg)
    req = CallRequest(id=1, call_time=0.0, src=3, target=6)
    elev.assign_call(req)
    assert elev.state is ElevatorState.DOORS_OPENING
    assert elev.door_open_ratio == 0.0

    t = 0.0
    for _ in range(29):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
        assert elev.state is ElevatorState.DOORS_OPENING
    elev.step(0.05, t, doors_cfg)
    assert elev.state is ElevatorState.BOARDING
    assert req.state is CallState.ONBOARD

    # Without pre-bound doors_cfg, step() advances DOORS_OPENING on tick 1 (30 ticks total).
    elev_unbound = Elevator(0, 3, elev_cfg, bldg_cfg)
    req2 = CallRequest(id=2, call_time=0.0, src=3, target=6)
    elev_unbound.assign_call(req2)
    t2 = 0.0
    for _ in range(29):
        elev_unbound.step(0.05, t2, doors_cfg)
        t2 = round(t2 + 0.05, 9)
        assert elev_unbound.state is ElevatorState.DOORS_OPENING
    elev_unbound.step(0.05, t2, doors_cfg)
    assert elev_unbound.state is ElevatorState.BOARDING


def test_intermediate_alight_with_higher_down_call_never_drags_down_rider_up() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(capacity_passengers=10, capacity_kg=1000.0)
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)

    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    r_up_0_5 = CallRequest(id=1, call_time=0.0, src=0, target=5)
    elev.assign_call(r_up_0_5)

    t, _ = _step_until(elev, doors_cfg, lambda e, _: e.state is ElevatorState.ACCELERATING)
    r_down_8_2 = CallRequest(id=2, call_time=t, src=8, target=2)
    r_down_5_1 = CallRequest(id=3, call_time=t, src=5, target=1)
    elev.assign_call(r_down_8_2)
    elev.assign_call(r_down_5_1)
    assert elev.stop_queue == [5, 8, 5, 2, 1]

    # Stop at floor 5 to alight r_up_0_5 while r_down_8_2 is higher up:
    # r_down_5_1 MUST NOT board while car still heads UP to 8!
    t, _ = _step_until(
        elev,
        doors_cfg,
        lambda e, _: e.nearest_floor() == 5 and e.state is ElevatorState.DOORS_CLOSING,
        start_t=t,
    )
    assert r_up_0_5.state is CallState.COMPLETED
    assert r_down_5_1.state is CallState.WAITING

    t, _ = _step_until(
        elev,
        doors_cfg,
        lambda e, _: e.state is ElevatorState.IDLE and not e.onboard and not e.assigned_waiting,
        start_t=t,
        max_steps=5000,
    )
    assert r_down_8_2.state is CallState.COMPLETED
    assert r_down_5_1.state is CallState.COMPLETED
    assert r_down_5_1.pickup_time is not None and r_down_8_2.pickup_time is not None
    assert r_down_5_1.pickup_time > r_down_8_2.pickup_time
