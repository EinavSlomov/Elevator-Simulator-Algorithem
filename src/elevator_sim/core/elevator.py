"""Elevator physical cabin, kinematics, 3-leg LOOK routing, and dynamic door physics."""

from __future__ import annotations

import math
from collections.abc import Sequence

from elevator_sim.core.config import BuildingConfig, DoorsConfig, ElevatorsConfig
from elevator_sim.core.models import (
    CallEvent,
    CallEventType,
    CallRequest,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    StopEvent,
)

_POSITION_EPS_M = 0.01
_BRAKING_EPS_M = 0.02
_TIMER_EPS_S = 1e-9


def _compress_consecutive(floors: Sequence[int]) -> list[int]:
    """Remove adjacent duplicate floor stops while preserving order."""
    compressed: list[int] = []
    for floor in floors:
        if not compressed or compressed[-1] != floor:
            compressed.append(floor)
    return compressed


class Elevator:
    """Represents a single physical elevator car with kinematics and dynamic door physics."""

    def __init__(
        self,
        elevator_id: int,
        initial_floor: int,
        elevators_cfg: ElevatorsConfig,
        building_cfg: BuildingConfig,
        doors_cfg: DoorsConfig | None = None,
    ) -> None:
        self.id: int = elevator_id
        self.initial_floor: int = initial_floor
        self.elevators_cfg: ElevatorsConfig = elevators_cfg
        self.building_cfg: BuildingConfig = building_cfg
        self.doors_cfg: DoorsConfig | None = doors_cfg

        self.position_m: float = building_cfg.floor_to_meters(initial_floor)
        self.velocity_mps: float = 0.0
        self.direction: Direction = Direction.IDLE
        self.state: ElevatorState = ElevatorState.IDLE

        self.door_open_ratio: float = 0.0
        self.door_timer_s: float = 0.0
        self.door_reopen_count_this_stop: int = 0
        self.door_obstructed: bool = False

        self.stop_queue: list[int] = []
        self.parking_target_floor: int | None = None
        self.onboard: list[CallRequest] = []
        self.assigned_waiting: list[CallRequest] = []

        self.total_distance_m: float = 0.0
        self.empty_distance_m: float = 0.0
        self.total_stops: int = 0
        self.empty_stops: int = 0
        self.total_door_reopens: int = 0
        self.capacity_overflow_count: int = 0

        # Per-stop door-cycle state
        self._stop_departure_dir: Direction = Direction.IDLE
        self._stop_boarded_pax: int = 0
        self._stop_alighted_pax: int = 0
        self._stop_dwell_accum_s: float = 0.0
        self._current_close_duration_s: float = 0.0
        self._is_reopen_cycle: bool = False
        self._deferred_ids: set[int] = set()
        self._has_custom_stop_override: bool = False
        self._standalone_calls: list[tuple[int, int]] = []

    @property
    def stop_departure_dir(self) -> Direction:
        """Read-only departure direction locked for the current door stop."""
        return self._stop_departure_dir

    @property
    def deferred_ids(self) -> frozenset[int]:
        """Read-only set of request IDs deferred at the current stop."""
        return frozenset(self._deferred_ids)

    def _record_distance(self, delta_m: float) -> None:
        """Accumulate total distance and empty-car distance when onboard is empty."""
        self.total_distance_m += delta_m
        if not self.onboard:
            self.empty_distance_m += delta_m

    def nearest_floor(self) -> int:
        """Return the closest valid floor index to current vertical position_m."""
        raw = round(self.position_m / self.building_cfg.floor_height_m)
        return max(self.building_cfg.min_floor, min(self.building_cfg.max_floor, int(raw)))

    def braking_distance_m(self) -> float:
        """Minimum distance required to decelerate smoothly to zero velocity."""
        return (self.velocity_mps * self.velocity_mps) / (
            2.0 * self.elevators_cfg.acceleration_mps2
        )

    def can_stop_at_floor(self, floor: int) -> bool:
        """Return True if the car can physically commit to stopping at ``floor``."""
        if self.velocity_mps == 0.0 and self.state in {
            ElevatorState.IDLE,
            ElevatorState.DOORS_OPENING,
            ElevatorState.BOARDING,
            ElevatorState.DOORS_CLOSING,
        }:
            return floor == self.nearest_floor() or self.state is ElevatorState.IDLE

        target_m = self.building_cfg.floor_to_meters(floor)
        if self.velocity_mps == 0.0:
            return True
        travel_sign = 1.0 if self.velocity_mps > 0.0 else -1.0
        signed_ahead_m = (target_m - self.position_m) * travel_sign
        if (
            self.state is ElevatorState.DECELERATING
            and self.stop_queue
            and floor == self.stop_queue[0]
            and signed_ahead_m >= -_POSITION_EPS_M
        ):
            return True
        return signed_ahead_m >= self.braking_distance_m() - _BRAKING_EPS_M

    def current_passenger_count(self) -> int:
        """Total number of passengers currently onboard."""
        return sum(req.passenger_count for req in self.onboard)

    def current_weight_kg(self) -> float:
        """Total weight in kg of passengers currently onboard."""
        return sum(req.weight_kg for req in self.onboard)

    def can_fit(self, request: CallRequest) -> bool:
        """Return True if ``request`` fits within remaining passenger and weight capacity."""
        next_pax = self.current_passenger_count() + request.passenger_count
        next_kg = self.current_weight_kg() + request.weight_kg
        return (
            next_pax <= self.elevators_cfg.capacity_passengers
            and next_kg <= self.elevators_cfg.capacity_kg + 1e-9
        )

    def set_stop_queue(self, new_queue: Sequence[int]) -> None:
        """Replace stop_queue, compressing consecutive duplicate floors."""
        self.parking_target_floor = None
        self.stop_queue = _compress_consecutive(new_queue)
        self._standalone_calls.clear()
        self._has_custom_stop_override = True

    def set_parking_target(self, floor: int | None) -> None:
        """Set or clear a preemptible idle-parking target floor (no door cycle)."""
        if floor is not None and not (
            self.building_cfg.min_floor <= floor <= self.building_cfg.max_floor
        ):
            raise ValueError(
                f"parking target floor ({floor}) outside "
                f"[{self.building_cfg.min_floor}, {self.building_cfg.max_floor}]"
            )
        self.parking_target_floor = floor

    def assign_call(self, request: CallRequest, use_default_look: bool = True) -> None:
        """Assign a waiting Destination Dispatch call to this elevator."""
        self.parking_target_floor = None
        request.assigned_elevator_id = self.id
        if request.state is CallState.PENDING:
            request.state = CallState.WAITING
        if request not in self.assigned_waiting:
            self.assigned_waiting.append(request)

        if use_default_look:
            self._has_custom_stop_override = False
            self.rebuild_default_look_queue()

        if self.state is ElevatorState.IDLE and self.stop_queue:
            next_y = self.building_cfg.floor_to_meters(self.stop_queue[0])
            if abs(next_y - self.position_m) > _POSITION_EPS_M:
                self.direction = Direction.UP if next_y > self.position_m else Direction.DOWN
                self.state = ElevatorState.ACCELERATING
            elif self.doors_cfg is not None:
                self._arrive_at_stop(next_y, self.doors_cfg)

    def insert_call_default_look(self, src: int, target: int) -> None:
        """Validate and insert (src, target) using 3-leg directional LOOK routing."""
        if not (self.building_cfg.min_floor <= src <= self.building_cfg.max_floor):
            raise ValueError(f"src ({src}) is outside building range")
        if not (self.building_cfg.min_floor <= target <= self.building_cfg.max_floor):
            raise ValueError(f"target ({target}) is outside building range")
        if src == target:
            raise ValueError(f"src and target must differ (both {src})")

        call = (src, target)
        if call not in self._standalone_calls:
            self._standalone_calls.append(call)
        self.rebuild_default_look_queue()

    def rebuild_default_look_queue(self, *, defer_current_floor: bool = False) -> None:
        """Rebuild stop_queue cleanly from active onboard & waiting obligations in 3 LOOK legs."""
        if not self.onboard and not self.assigned_waiting and not self._standalone_calls:
            self.stop_queue = []
            return

        sweep_dir = self._active_sweep_direction()
        leg1: list[int] = []
        leg2: list[int] = []
        leg3: list[int] = []

        cur_floor = self.nearest_floor()
        at_door_stop = self.state in {
            ElevatorState.DOORS_OPENING,
            ElevatorState.BOARDING,
            ElevatorState.DOORS_CLOSING,
        }

        for req in self.onboard:
            if self._is_in_current_sweep(req.target, sweep_dir, allow_current=False):
                leg1.append(req.target)
            else:
                leg2.append(req.target)

        for req in self.assigned_waiting:
            force_defer = req.id in self._deferred_ids or (
                defer_current_floor and req.src == cur_floor
            )
            self._place_call_into_legs(
                req.src,
                req.target,
                req.direction,
                at_door_stop=at_door_stop,
                cur_floor=cur_floor,
                sweep_dir=sweep_dir,
                leg1=leg1,
                leg2=leg2,
                leg3=leg3,
                force_defer=force_defer,
            )

        for src, target in self._standalone_calls:
            call_dir = Direction.UP if target > src else Direction.DOWN
            self._place_call_into_legs(
                src,
                target,
                call_dir,
                at_door_stop=at_door_stop,
                cur_floor=cur_floor,
                sweep_dir=sweep_dir,
                leg1=leg1,
                leg2=leg2,
                leg3=leg3,
                force_defer=False,
            )

        ordered = self._sort_legs(sweep_dir, leg1, leg2, leg3)
        self.stop_queue = _compress_consecutive(ordered)

    def _place_call_into_legs(
        self,
        src: int,
        target: int,
        call_dir: Direction,
        *,
        at_door_stop: bool,
        cur_floor: int,
        sweep_dir: Direction,
        leg1: list[int],
        leg2: list[int],
        leg3: list[int],
        force_defer: bool,
    ) -> None:
        """Route one (src, target) pair into LOOK Leg 1, Leg 2, or Leg 3."""
        if force_defer:
            if call_dir == sweep_dir:
                leg3.extend([src, target])
            else:
                leg2.extend([src, target])
            return

        at_same_door_floor = at_door_stop and src == cur_floor
        reachable_in_leg1 = at_same_door_floor or self._is_in_current_sweep(
            src, sweep_dir, allow_current=True
        )
        if call_dir == sweep_dir and reachable_in_leg1:
            if not at_same_door_floor:
                leg1.append(src)
            leg1.append(target)
        elif call_dir != sweep_dir:
            leg2.extend([src, target])
        else:
            leg3.extend([src, target])

    def _active_sweep_direction(self, default_target: int | None = None) -> Direction:
        """Determine the primary sweep direction for Leg 1 of LOOK routing."""
        if self.velocity_mps > 0.0:
            return Direction.UP
        if self.velocity_mps < 0.0:
            return Direction.DOWN
        if self.state in {
            ElevatorState.DOORS_OPENING,
            ElevatorState.BOARDING,
            ElevatorState.DOORS_CLOSING,
        }:
            if self._stop_departure_dir != Direction.IDLE:
                return self._stop_departure_dir
        if self.direction != Direction.IDLE:
            return self.direction

        if default_target is not None:
            target_m = self.building_cfg.floor_to_meters(default_target)
            if abs(target_m - self.position_m) > _POSITION_EPS_M:
                return Direction.UP if target_m > self.position_m else Direction.DOWN

        obligations = sorted(
            [*self.onboard, *self.assigned_waiting],
            key=lambda r: (r.call_time, r.id),
        )
        if obligations:
            first = obligations[0]
            ref_floor = first.target if first in self.onboard else first.src
            ref_m = self.building_cfg.floor_to_meters(ref_floor)
            if abs(ref_m - self.position_m) > _POSITION_EPS_M:
                return Direction.UP if ref_m > self.position_m else Direction.DOWN
            return first.direction
        if self._standalone_calls:
            src, target = self._standalone_calls[0]
            ref_m = self.building_cfg.floor_to_meters(src)
            if abs(ref_m - self.position_m) > _POSITION_EPS_M:
                return Direction.UP if ref_m > self.position_m else Direction.DOWN
            return Direction.UP if target > src else Direction.DOWN
        return Direction.UP

    def _is_in_current_sweep(
        self,
        floor: int,
        sweep_dir: Direction,
        *,
        allow_current: bool,
    ) -> bool:
        """Check whether ``floor`` lies ahead of braking commit along ``sweep_dir``."""
        target_m = self.building_cfg.floor_to_meters(floor)
        if self.velocity_mps != 0.0:
            return self.can_stop_at_floor(floor)

        delta = target_m - self.position_m
        if abs(delta) <= _POSITION_EPS_M:
            return allow_current
        return (delta > 0.0) if sweep_dir == Direction.UP else (delta < 0.0)

    @staticmethod
    def _sort_legs(
        sweep_dir: Direction,
        leg1: list[int],
        leg2: list[int],
        leg3: list[int],
    ) -> list[int]:
        """Sort each LOOK sweep leg in its monotonic travel order."""
        leg1_sorted = sorted(set(leg1), reverse=(sweep_dir == Direction.DOWN))
        leg2_sorted = sorted(set(leg2), reverse=(sweep_dir == Direction.UP))
        leg3_sorted = sorted(set(leg3), reverse=(sweep_dir == Direction.DOWN))
        return [*leg1_sorted, *leg2_sorted, *leg3_sorted]

    def step(
        self,
        dt: float,
        current_time: float,
        doors_cfg: DoorsConfig,
    ) -> list[StopEvent | CallEvent]:
        """Advance elevator kinematics and dynamic door physics by ``dt`` seconds."""
        if (
            isinstance(dt, bool)
            or not isinstance(dt, (int, float))
            or not math.isfinite(dt)
            or dt <= 0.0
        ):
            raise ValueError(f"dt must be a finite number > 0, got {dt!r}")
        if self.state is ElevatorState.IDLE:
            if self.stop_queue:
                target_m = self.building_cfg.floor_to_meters(self.stop_queue[0])
                if abs(target_m - self.position_m) <= _POSITION_EPS_M:
                    self._arrive_at_stop(target_m, doors_cfg)
                else:
                    self.direction = Direction.UP if target_m > self.position_m else Direction.DOWN
                    self.state = ElevatorState.ACCELERATING
            elif self.parking_target_floor is not None:
                target_m = self.building_cfg.floor_to_meters(self.parking_target_floor)
                if abs(target_m - self.position_m) <= _POSITION_EPS_M:
                    self.position_m = target_m
                    self.velocity_mps = 0.0
                    self.direction = Direction.IDLE
                    self.parking_target_floor = None
                    return []
                self.direction = Direction.UP if target_m > self.position_m else Direction.DOWN
                self.state = ElevatorState.ACCELERATING
            else:
                self.direction = Direction.IDLE
                return []

        if self.state in {
            ElevatorState.ACCELERATING,
            ElevatorState.CRUISING,
            ElevatorState.DECELERATING,
        }:
            self._step_motion(dt, doors_cfg)
            return []

        if self.state is ElevatorState.DOORS_OPENING:
            return self._step_doors_opening(dt, current_time, doors_cfg)

        if self.state is ElevatorState.BOARDING:
            return self._step_boarding(dt, current_time, doors_cfg)

        if self.state is ElevatorState.DOORS_CLOSING:
            return self._step_doors_closing(dt, current_time, doors_cfg)

        return []

    def _complete_stop_or_park(
        self,
        target_m: float,
        doors_cfg: DoorsConfig,
        is_parking: bool,
    ) -> None:
        if is_parking:
            self._record_distance(abs(target_m - self.position_m))
            self.position_m = target_m
            self.velocity_mps = 0.0
            self.direction = Direction.IDLE
            self.state = ElevatorState.IDLE
            self.parking_target_floor = None
            return
        self._arrive_at_stop(target_m, doors_cfg)

    def _step_motion(self, dt: float, doors_cfg: DoorsConfig) -> None:
        """Advance continuous trapezoidal/triangular motion by one fixed step ``dt``."""
        is_parking = False
        if self.stop_queue:
            target_m = self.building_cfg.floor_to_meters(self.stop_queue[0])
        elif self.parking_target_floor is not None:
            is_parking = True
            target_m = self.building_cfg.floor_to_meters(self.parking_target_floor)
        else:
            self.velocity_mps = 0.0
            self.direction = Direction.IDLE
            self.state = ElevatorState.IDLE
            return

        delta_m = target_m - self.position_m
        dist_m = abs(delta_m)
        a_max = self.elevators_cfg.acceleration_mps2
        v_max = self.elevators_cfg.max_speed_mps

        if dist_m <= _POSITION_EPS_M and abs(self.velocity_mps) <= a_max * dt + 0.05:
            self._complete_stop_or_park(target_m, doors_cfg, is_parking)
            return

        sign = 1.0 if delta_m >= 0.0 else -1.0
        self.direction = Direction.UP if sign > 0.0 else Direction.DOWN
        prev_pos = self.position_m
        prev_v = self.velocity_mps

        if prev_v * sign < -1e-9:
            self.state = ElevatorState.DECELERATING
            speed_after = max(0.0, abs(prev_v) - a_max * dt)
            new_v = -sign * speed_after
            self.position_m = prev_pos + 0.5 * (prev_v + new_v) * dt
            self.velocity_mps = new_v
            self._record_distance(abs(self.position_m - prev_pos))
            return

        d_stop = self.braking_distance_m()
        v_accel = min(v_max, abs(prev_v) + a_max * dt)
        dist_after_accel = dist_m - 0.5 * (abs(prev_v) + v_accel) * dt
        d_stop_after_accel = (v_accel * v_accel) / (2.0 * a_max)

        if dist_m <= d_stop + _POSITION_EPS_M or (
            abs(prev_v) > 0.0 and dist_after_accel <= d_stop_after_accel
        ):
            self.state = ElevatorState.DECELERATING
            a_req = (prev_v * prev_v) / (2.0 * max(dist_m, 1e-9))
            a_applied = min(max(a_req, a_max), 2.0 * a_max) if dist_m <= d_stop else a_max
            speed_after = max(0.0, abs(prev_v) - a_applied * dt)
            new_v = sign * speed_after
            new_pos = prev_pos + 0.5 * (prev_v + new_v) * dt

            if (
                (target_m - new_pos) * sign <= _POSITION_EPS_M
                and abs(new_v) <= max(a_applied * dt + 0.05, 0.95)
            ) or (speed_after == 0.0 and abs(target_m - new_pos) <= 0.05):
                self._complete_stop_or_park(target_m, doors_cfg, is_parking)
                return

            self.position_m = new_pos
            self.velocity_mps = new_v
            self._record_distance(abs(new_pos - prev_pos))
            return

        if abs(prev_v) < v_max - 1e-9:
            self.state = ElevatorState.ACCELERATING
            new_v = sign * v_accel
            new_pos = prev_pos + 0.5 * (prev_v + new_v) * dt
            if (target_m - new_pos) * sign <= _POSITION_EPS_M and abs(new_v) <= a_max * dt + 0.05:
                self._complete_stop_or_park(target_m, doors_cfg, is_parking)
                return
            self.position_m = new_pos
            self.velocity_mps = new_v
            self._record_distance(abs(new_pos - prev_pos))
            if abs(new_v) >= v_max - 1e-9:
                self.state = ElevatorState.CRUISING
            return

        self.state = ElevatorState.CRUISING
        new_v = sign * v_max
        new_pos = prev_pos + new_v * dt
        if (target_m - new_pos) * sign <= _POSITION_EPS_M and abs(new_v) <= a_max * dt + 0.05:
            self._complete_stop_or_park(target_m, doors_cfg, is_parking)
            return
        self.position_m = new_pos
        self.velocity_mps = new_v
        self._record_distance(abs(new_pos - prev_pos))

    def _arrive_at_stop(self, target_m: float, doors_cfg: DoorsConfig) -> None:
        """Snap cabin to stop floor and initiate DOORS_OPENING."""
        self._record_distance(abs(target_m - self.position_m))
        self.position_m = target_m
        self.velocity_mps = 0.0
        if self.stop_queue:
            self.stop_queue.pop(0)
        self.total_stops += 1
        if not self.onboard:
            self.empty_stops += 1
        self.door_reopen_count_this_stop = 0
        self.door_obstructed = False
        self._stop_departure_dir = Direction.IDLE
        self._stop_boarded_pax = 0
        self._stop_alighted_pax = 0
        self._stop_dwell_accum_s = 0.0
        self._is_reopen_cycle = False
        self._deferred_ids.clear()
        self.door_timer_s = doors_cfg.open_time_s
        self.state = ElevatorState.DOORS_OPENING

    def _step_doors_opening(
        self,
        dt: float,
        current_time: float,
        doors_cfg: DoorsConfig,
    ) -> list[StopEvent | CallEvent]:
        """Open doors continuously and transition into BOARDING."""
        self.door_timer_s -= dt
        self.door_open_ratio = min(
            1.0, max(0.0, 1.0 - (self.door_timer_s / doors_cfg.open_time_s))
        )
        if self.door_timer_s > _TIMER_EPS_S:
            return []

        self.door_timer_s = 0.0
        self.door_open_ratio = 1.0
        self.state = ElevatorState.BOARDING
        return self._enter_boarding(round(current_time + dt, 9), doors_cfg)

    def _enter_boarding(
        self,
        event_time: float,
        doors_cfg: DoorsConfig,
    ) -> list[StopEvent | CallEvent]:
        """Alight arriving passengers, board eligible waiting calls, and set dwell timer."""
        cur_floor = self.nearest_floor()
        events: list[StopEvent | CallEvent] = []
        n_alighted_pax = 0
        n_boarded_pax = 0

        remaining_onboard: list[CallRequest] = []
        for req in self.onboard:
            if req.target == cur_floor:
                req.dropoff_time = event_time
                req.state = CallState.COMPLETED
                n_alighted_pax += req.passenger_count
                events.append(
                    CallEvent(
                        event_type=CallEventType.ALIGHT,
                        time_s=event_time,
                        request_id=req.id,
                        elevator_id=self.id,
                        src=req.src,
                        target=req.target,
                        passenger_count=req.passenger_count,
                    )
                )
            else:
                remaining_onboard.append(req)
        self.onboard = remaining_onboard

        self._stop_departure_dir = self._resolve_departure_direction(cur_floor)
        events.extend(self._board_eligible_at_floor(cur_floor, event_time))
        if self._stop_departure_dir != Direction.IDLE:
            self.direction = self._stop_departure_dir
        n_boarded_pax = sum(
            ev.passenger_count
            for ev in events
            if isinstance(ev, CallEvent) and ev.event_type is CallEventType.BOARD
        )

        self._stop_alighted_pax += n_alighted_pax
        self._stop_boarded_pax += n_boarded_pax

        if not self._is_reopen_cycle:
            self.door_timer_s = max(
                doors_cfg.min_dwell_s,
                n_alighted_pax * doors_cfg.alighting_time_per_person_s
                + n_boarded_pax * doors_cfg.boarding_time_per_person_s,
            )
        else:
            self.door_timer_s = n_boarded_pax * doors_cfg.boarding_time_per_person_s

        self._ensure_override_targets_preserved()
        if not self._has_custom_stop_override:
            self.rebuild_default_look_queue()
        return events

    def _step_boarding(
        self,
        dt: float,
        current_time: float,
        doors_cfg: DoorsConfig,
    ) -> list[StopEvent | CallEvent]:
        """Handle late-arrival boarding dwell extension and transition to DOORS_CLOSING."""
        cur_floor = self.nearest_floor()
        events: list[StopEvent | CallEvent] = []

        deferred_before = len(self._deferred_ids)
        late_events = self._board_eligible_at_floor(cur_floor, current_time)
        if late_events:
            events.extend(late_events)
            if self._stop_departure_dir != Direction.IDLE:
                self.direction = self._stop_departure_dir
            added_pax = sum(ev.passenger_count for ev in late_events)
            self._stop_boarded_pax += added_pax
            self.door_timer_s += added_pax * doors_cfg.boarding_time_per_person_s
        if late_events or len(self._deferred_ids) > deferred_before:
            self._ensure_override_targets_preserved()
            if not self._has_custom_stop_override:
                self.rebuild_default_look_queue()

        self.door_timer_s -= dt
        self._stop_dwell_accum_s += dt
        if self.door_timer_s > _TIMER_EPS_S:
            return events

        self._current_close_duration_s = (
            doors_cfg.close_time_s + self._stop_boarded_pax * doors_cfg.close_extra_per_person_s
        )
        self.door_timer_s = self._current_close_duration_s
        self.door_obstructed = False
        self.state = ElevatorState.DOORS_CLOSING
        return events

    def _step_doors_closing(
        self,
        dt: float,
        current_time: float,
        doors_cfg: DoorsConfig,
    ) -> list[StopEvent | CallEvent]:
        """Close doors with crowd scaling and late-arrival obstruction re-opening."""
        cur_floor = self.nearest_floor()
        candidates = self._eligible_waiting_candidates(cur_floor)
        fittable = [req for req in candidates if self.can_fit(req)]
        deferred_before = len(self._deferred_ids)

        if fittable:
            if self.door_reopen_count_this_stop < doors_cfg.max_door_reopens:
                self.door_obstructed = True
                self.door_reopen_count_this_stop += 1
                self.total_door_reopens += 1
                self._is_reopen_cycle = True
                self.door_timer_s = max(
                    0.0, (1.0 - self.door_open_ratio) * doors_cfg.open_time_s
                )
                self.state = ElevatorState.DOORS_OPENING
                return []
            for req in fittable:
                self._deferred_ids.add(req.id)

        for req in candidates:
            if not self.can_fit(req) and req.id not in self._deferred_ids:
                self._deferred_ids.add(req.id)
                self.capacity_overflow_count += 1

        if len(self._deferred_ids) > deferred_before and not self._has_custom_stop_override:
            self.rebuild_default_look_queue()

        self.door_timer_s -= dt
        self.door_open_ratio = max(
            0.0, self.door_timer_s / max(self._current_close_duration_s, 1e-9)
        )
        if self.door_timer_s > _TIMER_EPS_S:
            return []

        self.door_open_ratio = 0.0
        self.door_timer_s = 0.0
        stop_event = StopEvent(
            time_s=round(current_time + dt, 9),
            elevator_id=self.id,
            stop_floor=cur_floor,
            boarded=self._stop_boarded_pax,
            alighted=self._stop_alighted_pax,
            dwell_s=round(self._stop_dwell_accum_s, 9),
        )

        # Ensure remaining waiting calls stay directionally serviceable; else revert to LOOK.
        if self._has_custom_stop_override:
            valid_override = all(
                self.has_directional_pair(
                    self.stop_queue,
                    req,
                    min_start_idx=1 if req.src == cur_floor else 0,
                )
                for req in self.assigned_waiting
            )
            if not valid_override:
                self._has_custom_stop_override = False
                self.rebuild_default_look_queue(defer_current_floor=True)
        else:
            self.rebuild_default_look_queue(defer_current_floor=True)

        self._deferred_ids.clear()
        self.door_reopen_count_this_stop = 0
        self.door_obstructed = False
        self._is_reopen_cycle = False

        if (
            self.stop_queue
            and self.stop_queue[0] == cur_floor
            and not any(req.src == cur_floor for req in self.assigned_waiting)
            and not any(req.target == cur_floor for req in self.onboard)
        ):
            self.stop_queue.pop(0)

        if self.stop_queue:
            next_y = self.building_cfg.floor_to_meters(self.stop_queue[0])
            if abs(next_y - self.position_m) <= _POSITION_EPS_M:
                self._arrive_at_stop(next_y, doors_cfg)
            else:
                self.direction = Direction.UP if next_y > self.position_m else Direction.DOWN
                self.state = ElevatorState.ACCELERATING
        else:
            self._has_custom_stop_override = False
            self.direction = Direction.IDLE
            self.state = ElevatorState.IDLE

        return [stop_event]

    @staticmethod
    def has_directional_pair(
        queue: Sequence[int],
        req: CallRequest,
        *,
        min_start_idx: int = 0,
    ) -> bool:
        """Return True if queue visits src departing in req.direction before target."""
        want_up = req.direction == Direction.UP
        for idx in range(min_start_idx, len(queue) - 1):
            if queue[idx] == req.src and (queue[idx + 1] > req.src) == want_up:
                if req.target in queue[idx + 1 :]:
                    return True
        return False

    def _ensure_override_targets_preserved(self) -> None:
        """Revert a custom stop override to LOOK if any onboard rider lacks their target stop."""
        if not self._has_custom_stop_override:
            return
        if any(req.target not in self.stop_queue for req in self.onboard):
            self._has_custom_stop_override = False
            self.rebuild_default_look_queue()

    def _resolve_departure_direction(self, cur_floor: int) -> Direction:
        """Determine travel direction after this stop for directional boarding eligibility."""
        if self._stop_departure_dir != Direction.IDLE:
            return self._stop_departure_dir

        if self.stop_queue and self.stop_queue[0] != cur_floor:
            return Direction.UP if self.stop_queue[0] > cur_floor else Direction.DOWN

        if self.onboard:
            if self.direction in (Direction.UP, Direction.DOWN):
                ahead = [
                    req
                    for req in self.onboard
                    if (
                        req.target > cur_floor
                        if self.direction == Direction.UP
                        else req.target < cur_floor
                    )
                ]
                if ahead:
                    return self.direction
            continuing = next((req for req in self.onboard if req.target != cur_floor), None)
            if continuing is not None:
                return Direction.UP if continuing.target > cur_floor else Direction.DOWN

        at_floor = sorted(
            (
                req
                for req in self.assigned_waiting
                if req.src == cur_floor and req.id not in self._deferred_ids
            ),
            key=lambda r: (r.call_time, r.id),
        )
        if at_floor:
            return at_floor[0].direction

        return Direction.IDLE

    def _eligible_waiting_candidates(self, cur_floor: int) -> list[CallRequest]:
        """Return FIFO-sorted waiting requests at cur_floor matching departure direction."""
        at_floor = sorted(
            (
                req
                for req in self.assigned_waiting
                if req.src == cur_floor and req.id not in self._deferred_ids
            ),
            key=lambda r: (r.call_time, r.id),
        )
        if self._stop_departure_dir == Direction.IDLE:
            if not at_floor:
                return []
            locked_dir = at_floor[0].direction
            return [req for req in at_floor if req.direction == locked_dir]
        return [req for req in at_floor if req.direction == self._stop_departure_dir]

    def _board_eligible_at_floor(
        self,
        cur_floor: int,
        event_time: float,
    ) -> list[CallEvent]:
        """Board eligible waiting requests FIFO while respecting passenger and weight limits."""
        events: list[CallEvent] = []
        for req in self._eligible_waiting_candidates(cur_floor):
            if self.can_fit(req):
                if self._stop_departure_dir == Direction.IDLE:
                    self._stop_departure_dir = req.direction
                self.assigned_waiting.remove(req)
                self.onboard.append(req)
                min_board_time = (
                    req.assignment_time if req.assignment_time is not None else req.call_time
                )
                board_time = max(event_time, min_board_time, req.call_time)
                req.pickup_time = board_time
                req.state = CallState.ONBOARD
                events.append(
                    CallEvent(
                        event_type=CallEventType.BOARD,
                        time_s=board_time,
                        request_id=req.id,
                        elevator_id=self.id,
                        src=req.src,
                        target=req.target,
                        passenger_count=req.passenger_count,
                    )
                )
            elif req.id not in self._deferred_ids:
                self._deferred_ids.add(req.id)
                self.capacity_overflow_count += 1
        return events

    def to_snapshot(self) -> ElevatorSnapshot:
        """Create a deeply frozen ElevatorSnapshot of current state."""
        return ElevatorSnapshot(
            id=self.id,
            position_m=self.position_m,
            current_floor=self.nearest_floor(),
            velocity_mps=self.velocity_mps,
            direction=self.direction,
            state=self.state,
            door_open_ratio=self.door_open_ratio,
            door_timer_s=self.door_timer_s,
            stop_queue=tuple(self.stop_queue),
            onboard_requests=tuple(req.to_snapshot() for req in self.onboard),
            assigned_waiting_requests=tuple(req.to_snapshot() for req in self.assigned_waiting),
            passenger_count=self.current_passenger_count(),
            current_weight_kg=self.current_weight_kg(),
            capacity_passengers=self.elevators_cfg.capacity_passengers,
            capacity_kg=self.elevators_cfg.capacity_kg,
            door_obstructed=self.door_obstructed,
            door_reopen_count_this_stop=self.door_reopen_count_this_stop,
        )
