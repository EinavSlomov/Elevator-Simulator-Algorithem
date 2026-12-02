"""Smart Destination Dispatch marginal-cost elevator allocator."""

from __future__ import annotations

import math
from collections.abc import Sequence

from elevator_sim.allocators.base import (
    OPEN_DOOR_STATES,
    AlgorithmExecutionError,
    Allocator,
    is_free_turnaround_at_door,
)
from elevator_sim.core import (
    AllocationDecision,
    BuildingSnapshot,
    CallRequestSnapshot,
    Direction,
    DoorsConfig,
    ElevatorsConfig,
    ElevatorSnapshot,
    ElevatorState,
    SimulationConfig,
)

__all__ = ["SmartDestinationDispatchAllocator"]

_POS_EPS_M = 0.02


def _can_fit(
    elev: ElevatorSnapshot,
    pax: int,
    kg: float,
    req: CallRequestSnapshot,
) -> bool:
    return (
        pax + req.passenger_count <= elev.capacity_passengers
        and kg + req.weight_kg <= elev.capacity_kg + 1e-9
    )


def _compress_consecutive(floors: Sequence[int]) -> list[int]:
    result: list[int] = []
    for floor in floors:
        if not result or result[-1] != floor:
            result.append(floor)
    return result


def _segment_travel_time(
    pos_m: float,
    vel_mps: float,
    target_m: float,
    v_max: float,
    a_max: float,
) -> float:
    """Compute continuous trapezoidal/triangular segment travel time in seconds."""
    disp = target_m - pos_m
    dist = abs(disp)
    if dist <= 0.01:
        return 0.0

    moving_toward = abs(vel_mps) > 1e-6 and ((disp > 0.0) == (vel_mps > 0.0))
    v0 = min(abs(vel_mps), v_max) if moving_toward else 0.0

    d_accel_to_max = max(0.0, (v_max * v_max - v0 * v0) / (2.0 * a_max))
    d_decel_from_max = (v_max * v_max) / (2.0 * a_max)
    if dist >= d_accel_to_max + d_decel_from_max:
        t_accel = (v_max - v0) / a_max
        t_cruise = (dist - d_accel_to_max - d_decel_from_max) / v_max
        t_decel = v_max / a_max
        return t_accel + t_cruise + t_decel

    v_peak = math.sqrt(max(v0 * v0, a_max * dist + 0.5 * v0 * v0))
    return ((v_peak - v0) / a_max) + (v_peak / a_max)


def _resolve_sweep_direction(
    elev: ElevatorSnapshot,
    floor_h: float,
    req: CallRequestSnapshot,
) -> Direction:
    if elev.velocity_mps > 0.0:
        return Direction.UP
    if elev.velocity_mps < 0.0:
        return Direction.DOWN
    if not is_free_turnaround_at_door(elev):
        if elev.state in OPEN_DOOR_STATES and elev.direction != Direction.IDLE:
            return elev.direction
        if elev.direction != Direction.IDLE:
            return elev.direction
    if elev.stop_queue:
        first_m = elev.stop_queue[0] * floor_h
        if abs(first_m - elev.position_m) > _POS_EPS_M:
            return Direction.UP if first_m > elev.position_m else Direction.DOWN
    src_m = req.src * floor_h
    if abs(src_m - elev.position_m) > _POS_EPS_M:
        return Direction.UP if src_m > elev.position_m else Direction.DOWN
    return req.direction


def _is_reachable_in_sweep(
    floor: int,
    elev: ElevatorSnapshot,
    floor_h: float,
    sweep_dir: Direction,
    a_max: float,
) -> bool:
    d_stop = (elev.velocity_mps * elev.velocity_mps) / (2.0 * a_max)
    delta_m = (
        (floor * floor_h - elev.position_m)
        if sweep_dir is Direction.UP
        else (elev.position_m - floor * floor_h)
    )
    return delta_m >= (d_stop - _POS_EPS_M)


def _split_existing_queue(
    queue: Sequence[int],
    sweep_dir: Direction,
    elev: ElevatorSnapshot,
    floor_h: float,
    a_max: float,
) -> tuple[list[int], list[int], list[int]]:
    """Partition an existing stop_queue into 3 LOOK legs matching sweep_dir."""
    leg1: list[int] = []
    leg2: list[int] = []
    leg3: list[int] = []
    phase = 1
    up1 = sweep_dir is Direction.UP

    for floor in queue:
        if phase == 1:
            if not leg1:
                if _is_reachable_in_sweep(floor, elev, floor_h, sweep_dir, a_max) or (
                    elev.state in OPEN_DOOR_STATES and floor == elev.current_floor
                ):
                    leg1.append(floor)
                    continue
                phase = 2
            elif (floor >= leg1[-1]) if up1 else (floor <= leg1[-1]):
                leg1.append(floor)
                continue
            else:
                phase = 2

        if phase == 2:
            if not leg2 or ((floor <= leg2[-1]) if up1 else (floor >= leg2[-1])):
                leg2.append(floor)
                continue
            phase = 3

        leg3.append(floor)
    return leg1, leg2, leg3


def _insert_call_into_snapshot_queue(
    elev: ElevatorSnapshot,
    req: CallRequestSnapshot,
    floor_h: float,
    a_max: float,
) -> list[int]:
    """Return a candidate 3-leg LOOK stop queue after assigning req to elev."""
    sweep_dir = _resolve_sweep_direction(elev, floor_h, req)
    leg1, leg2, leg3 = _split_existing_queue(
        elev.stop_queue, sweep_dir, elev, floor_h, a_max
    )

    at_door_stop = elev.state in OPEN_DOOR_STATES
    at_same_door = (
        at_door_stop
        and req.src == elev.current_floor
        and req.direction == sweep_dir
    )
    reachable_leg1 = at_same_door or _is_reachable_in_sweep(
        req.src, elev, floor_h, sweep_dir, a_max
    )
    if req.direction == sweep_dir and reachable_leg1:
        if not at_same_door:
            leg1.append(req.src)
        leg1.append(req.target)
    elif req.direction != sweep_dir:
        leg2.extend((req.src, req.target))
    else:
        leg3.extend((req.src, req.target))

    rev1 = sweep_dir is Direction.DOWN
    ordered = [
        *sorted(set(leg1), reverse=rev1),
        *sorted(set(leg2), reverse=not rev1),
        *sorted(set(leg3), reverse=rev1),
    ]
    return _compress_consecutive(ordered)


class SmartDestinationDispatchAllocator(Allocator):
    """Marginal total-time Destination Dispatch solver with door & capacity awareness."""

    name: str = "SmartDestinationDispatchAllocator"
    version: str = "1.0"

    def __init__(
        self,
        *,
        alpha: float = 0.65,
        grouping_bonus_s: float = 1.5,
        overload_penalty_s: float = 120.0,
    ) -> None:
        if alpha < 0.0 or grouping_bonus_s < 0.0 or overload_penalty_s < 0.0:
            raise ValueError("SmartDD weighting parameters must be non-negative")
        self.alpha = alpha
        self.grouping_bonus_s = grouping_bonus_s
        self.overload_penalty_s = overload_penalty_s
        self._elevators_cfg: ElevatorsConfig = ElevatorsConfig()
        self._doors_cfg: DoorsConfig = DoorsConfig()

    def on_simulation_start(self, config: SimulationConfig) -> None:
        self._elevators_cfg = config.elevators
        self._doors_cfg = config.doors

    def _simulate_queue_dropoffs(
        self,
        elev: ElevatorSnapshot,
        queue: Sequence[int],
        building: BuildingSnapshot,
        *,
        extra_req: CallRequestSnapshot | None = None,
    ) -> tuple[dict[int, float], int]:
        """Simulate stop execution and estimate request drop-off timestamps & overflows."""
        doors = self._doors_cfg
        v_max = self._elevators_cfg.max_speed_mps
        a_max = self._elevators_cfg.acceleration_mps2
        floor_h = building.floor_height_m

        time_s = building.current_time_s
        cur_y = elev.position_m
        cur_v = elev.velocity_mps
        pax = elev.passenger_count
        kg = elev.current_weight_kg

        onboard: list[CallRequestSnapshot] = list(elev.onboard_requests)
        waiting: list[CallRequestSnapshot] = sorted(
            [*elev.assigned_waiting_requests, *([extra_req] if extra_req else [])],
            key=lambda r: (r.call_time, r.id),
        )
        dropoffs: dict[int, float] = {}
        overflow_count = 0

        if elev.state in OPEN_DOOR_STATES:
            cur_floor = elev.current_floor
            if queue and queue[0] != cur_floor:
                dep_dir = Direction.UP if queue[0] > cur_floor else Direction.DOWN
            elif is_free_turnaround_at_door(elev):
                dep_dir = Direction.IDLE
            else:
                dep_dir = elev.direction
            time_s, pax, kg, extra_ovf = self._advance_ongoing_door_phase(
                elev=elev,
                cur_floor=cur_floor,
                dep_dir=dep_dir,
                time_s=time_s,
                pax=pax,
                kg=kg,
                onboard=onboard,
                waiting=waiting,
                extra_req=extra_req,
                dropoffs=dropoffs,
            )
            overflow_count += extra_ovf
            cur_v = 0.0

        for idx, stop_f in enumerate(queue):
            time_s += _segment_travel_time(cur_y, cur_v, stop_f * floor_h, v_max, a_max)
            cur_y = stop_f * floor_h
            cur_v = 0.0

            n_alight = 0
            remaining_onboard: list[CallRequestSnapshot] = []
            for req in onboard:
                if req.target == stop_f:
                    dropoffs[req.id] = time_s + doors.open_time_s
                    pax = max(0, pax - req.passenger_count)
                    kg = max(0.0, kg - req.weight_kg)
                    n_alight += req.passenger_count
                else:
                    remaining_onboard.append(req)
            onboard = remaining_onboard

            dep_dir = Direction.IDLE
            if idx + 1 < len(queue) and queue[idx + 1] != stop_f:
                dep_dir = Direction.UP if queue[idx + 1] > stop_f else Direction.DOWN
            else:
                for w_req in waiting:
                    if w_req.src == stop_f:
                        dep_dir = w_req.direction
                        break

            n_board, extra_ovf, pax, kg = self._board_at_floor(
                elev, stop_f, dep_dir, pax, kg, onboard, waiting
            )
            overflow_count += extra_ovf

            dwell_s = max(
                doors.min_dwell_s,
                n_alight * doors.alighting_time_per_person_s
                + n_board * doors.boarding_time_per_person_s,
            )
            close_s = doors.close_time_s + n_board * doors.close_extra_per_person_s
            time_s += doors.open_time_s + dwell_s + close_s

        span_m = max(1, building.max_floor - building.min_floor) * floor_h
        fallback_rtt_s = (
            2.0 * _segment_travel_time(0.0, 0.0, span_m, v_max, a_max)
            + 2.0 * (doors.open_time_s + doors.min_dwell_s + doors.close_time_s)
        )
        for req in [*onboard, *waiting]:
            dropoffs.setdefault(req.id, time_s + fallback_rtt_s)

        return dropoffs, overflow_count

    def _advance_ongoing_door_phase(
        self,
        *,
        elev: ElevatorSnapshot,
        cur_floor: int,
        dep_dir: Direction,
        time_s: float,
        pax: int,
        kg: float,
        onboard: list[CallRequestSnapshot],
        waiting: list[CallRequestSnapshot],
        extra_req: CallRequestSnapshot | None,
        dropoffs: dict[int, float],
    ) -> tuple[float, int, float, int]:
        doors = self._doors_cfg
        overflow_count = 0

        if elev.state is ElevatorState.DOORS_OPENING:
            time_s += elev.door_timer_s
            still_onboard: list[CallRequestSnapshot] = []
            n_alight = 0
            for req in onboard:
                if req.target == cur_floor:
                    dropoffs[req.id] = time_s
                    pax = max(0, pax - req.passenger_count)
                    kg = max(0.0, kg - req.weight_kg)
                    n_alight += req.passenger_count
                else:
                    still_onboard.append(req)
            onboard[:] = still_onboard

            n_board, ovf, pax, kg = self._board_at_floor(
                elev, cur_floor, dep_dir, pax, kg, onboard, waiting
            )
            overflow_count += ovf
            dwell_s = max(
                doors.min_dwell_s,
                n_alight * doors.alighting_time_per_person_s
                + n_board * doors.boarding_time_per_person_s,
            )
            close_s = doors.close_time_s + n_board * doors.close_extra_per_person_s
            return time_s + dwell_s + close_s, pax, kg, overflow_count

        if elev.state in {ElevatorState.BOARDING, ElevatorState.DOORS_CLOSING}:
            is_closing = elev.state is ElevatorState.DOORS_CLOSING
            can_attempt_board = (
                extra_req is not None
                and extra_req in waiting
                and extra_req.src == cur_floor
                and (dep_dir is Direction.IDLE or extra_req.direction == dep_dir)
                and (not is_closing or elev.door_reopen_count_this_stop < doors.max_door_reopens)
            )
            boarded_extra = False
            if can_attempt_board and extra_req is not None:
                if _can_fit(elev, pax, kg, extra_req):
                    waiting.remove(extra_req)
                    onboard.append(extra_req)
                    pax += extra_req.passenger_count
                    kg += extra_req.weight_kg
                    boarded_extra = True
                else:
                    overflow_count += 1

            if is_closing and not boarded_extra:
                return time_s + elev.door_timer_s, pax, kg, overflow_count

            added_pax = extra_req.passenger_count if (boarded_extra and extra_req) else 0
            close_s = doors.close_time_s + added_pax * doors.close_extra_per_person_s
            if is_closing:
                reopen_s = max(0.0, 1.0 - elev.door_open_ratio) * doors.open_time_s
                dwell_s = max(doors.min_dwell_s, added_pax * doors.boarding_time_per_person_s)
                return time_s + reopen_s + dwell_s + close_s, pax, kg, overflow_count
            extra_dwell = added_pax * doors.boarding_time_per_person_s
            return time_s + elev.door_timer_s + extra_dwell + close_s, pax, kg, overflow_count

    def _board_at_floor(
        self,
        elev: ElevatorSnapshot,
        cur_floor: int,
        dep_dir: Direction,
        pax: int,
        kg: float,
        onboard: list[CallRequestSnapshot],
        waiting: list[CallRequestSnapshot],
    ) -> tuple[int, int, int, float]:
        n_board = 0
        overflow_count = 0
        remaining: list[CallRequestSnapshot] = []
        active_dir = dep_dir
        for req in waiting:
            if req.src == cur_floor and (
                active_dir is Direction.IDLE or req.direction == active_dir
            ):
                if active_dir is Direction.IDLE:
                    active_dir = req.direction
                if _can_fit(elev, pax, kg, req):
                    onboard.append(req)
                    pax += req.passenger_count
                    kg += req.weight_kg
                    n_board += req.passenger_count
                else:
                    overflow_count += 1
                    remaining.append(req)
            else:
                remaining.append(req)
        waiting[:] = remaining
        return n_board, overflow_count, pax, kg

    def _score_elevator(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> float:
        old_dropoffs, old_overflows = self._simulate_queue_dropoffs(
            elev, elev.stop_queue, building
        )
        new_queue = _insert_call_into_snapshot_queue(
            elev,
            request,
            building.floor_height_m,
            self._elevators_cfg.acceleration_mps2,
        )
        new_dropoffs, new_overflows = self._simulate_queue_dropoffs(
            elev,
            new_queue,
            building,
            extra_req=request,
        )

        delta_new = new_dropoffs[request.id] - request.call_time
        delta_existing = sum(
            max(0.0, new_dropoffs[req_id] - old_t)
            for req_id, old_t in old_dropoffs.items()
        )
        grouping_hits = int(request.src in elev.stop_queue) + int(
            request.target in elev.stop_queue
        )
        grouping_credit = self.grouping_bonus_s * grouping_hits
        added_overflows = max(0, new_overflows - old_overflows)
        overflow_cost = self.overload_penalty_s * added_overflows
        return (
            delta_new
            + (self.alpha * delta_existing)
            + overflow_cost
            - grouping_credit
        )

    def score_elevators(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> dict[int, float]:
        """Compute marginal total-time cost score for every elevator in building."""
        if not building.elevators:
            raise AlgorithmExecutionError(
                f"Allocator {self.name!r} received building with zero elevators"
            )
        return {
            elev.id: self._score_elevator(elev, request, building)
            for elev in building.elevators
        }

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision:
        scores = self.score_elevators(request, building)
        best_id, best_score = min(
            scores.items(),
            key=lambda item: (item[1], item[0]),
        )
        return AllocationDecision(
            elevator_id=best_id,
            metadata={"score": round(best_score, 4)},
        )
