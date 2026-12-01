"""Elevator physical cabin, trapezoidal kinematics, and 3-leg directional LOOK routing."""

from __future__ import annotations

from collections.abc import Sequence

from elevator_sim.core.config import BuildingConfig, DoorsConfig, ElevatorsConfig
from elevator_sim.core.models import (
    CallEvent,
    CallRequest,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    StopEvent,
)

_POSITION_EPS_M = 0.01
_BRAKING_EPS_M = 0.02


def _compress_consecutive(floors: Sequence[int]) -> list[int]:
    """Remove adjacent duplicate floor stops while preserving order."""
    compressed: list[int] = []
    for floor in floors:
        if not compressed or compressed[-1] != floor:
            compressed.append(floor)
    return compressed


class Elevator:
    """Represents a single physical elevator car with continuous kinematics and LOOK queue."""

    def __init__(
        self,
        elevator_id: int,
        initial_floor: int,
        elevators_cfg: ElevatorsConfig,
        building_cfg: BuildingConfig,
    ) -> None:
        self.id: int = elevator_id
        self.initial_floor: int = initial_floor
        self.elevators_cfg: ElevatorsConfig = elevators_cfg
        self.building_cfg: BuildingConfig = building_cfg

        self.position_m: float = building_cfg.floor_to_meters(initial_floor)
        self.velocity_mps: float = 0.0
        self.direction: Direction = Direction.IDLE
        self.state: ElevatorState = ElevatorState.IDLE

        self.door_open_ratio: float = 0.0
        self.door_timer_s: float = 0.0
        self.door_reopen_count_this_stop: int = 0
        self.door_obstructed: bool = False

        self.stop_queue: list[int] = []
        self.onboard: list[CallRequest] = []
        self.assigned_waiting: list[CallRequest] = []

        self.total_distance_m: float = 0.0
        self.total_stops: int = 0
        self.total_door_reopens: int = 0
        self.capacity_overflow_count: int = 0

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
        self.stop_queue = _compress_consecutive(new_queue)

    def assign_call(self, request: CallRequest, use_default_look: bool = True) -> None:
        """Assign a waiting Destination Dispatch call to this elevator."""
        if request not in self.assigned_waiting:
            self.assigned_waiting.append(request)

        if use_default_look:
            self.rebuild_default_look_queue()

        if self.state is ElevatorState.IDLE and self.stop_queue:
            next_y = self.building_cfg.floor_to_meters(self.stop_queue[0])
            if abs(next_y - self.position_m) > _POSITION_EPS_M:
                self.direction = Direction.UP if next_y > self.position_m else Direction.DOWN
                self.state = ElevatorState.ACCELERATING

    def insert_call_default_look(self, src: int, target: int) -> None:
        """Rebuild or insert (src, target) using 3-leg directional LOOK routing."""
        if self.onboard or self.assigned_waiting:
            self.rebuild_default_look_queue()
            return

        # Standalone routing fallback when called directly without CallRequest obligations.
        req_dir = Direction.UP if target > src else Direction.DOWN
        sweep_dir = self._active_sweep_direction(default_target=src)
        leg1: list[int] = list(self.stop_queue)
        leg2: list[int] = []
        leg3: list[int] = []

        if req_dir == sweep_dir and self.can_stop_at_floor(src):
            leg1.extend([src, target])
        elif req_dir != sweep_dir:
            leg2.extend([src, target])
        else:
            leg3.extend([src, target])

        ordered = self._sort_legs(sweep_dir, leg1, leg2, leg3)
        self.stop_queue = _compress_consecutive(ordered)

    def rebuild_default_look_queue(self) -> None:
        """Rebuild stop_queue cleanly from active onboard & waiting obligations in 3 LOOK legs."""
        if not self.onboard and not self.assigned_waiting:
            self.stop_queue = []
            return

        sweep_dir = self._active_sweep_direction()
        leg1: list[int] = []
        leg2: list[int] = []
        leg3: list[int] = []

        cur_floor = self.nearest_floor()
        at_door_stop = self.state in {ElevatorState.DOORS_OPENING, ElevatorState.BOARDING}

        for req in self.onboard:
            if self._is_in_current_sweep(req.target, sweep_dir, allow_current=False):
                leg1.append(req.target)
            else:
                leg2.append(req.target)

        for req in self.assigned_waiting:
            at_same_door_floor = at_door_stop and req.src == cur_floor
            reachable_in_leg1 = at_same_door_floor or self._is_in_current_sweep(
                req.src, sweep_dir, allow_current=True
            )
            if req.direction == sweep_dir and reachable_in_leg1:
                if not at_same_door_floor:
                    leg1.append(req.src)
                leg1.append(req.target)
            elif req.direction != sweep_dir:
                leg2.extend([req.src, req.target])
            else:
                leg3.extend([req.src, req.target])

        ordered = self._sort_legs(sweep_dir, leg1, leg2, leg3)
        self.stop_queue = _compress_consecutive(ordered)

    def _active_sweep_direction(self, default_target: int | None = None) -> Direction:
        """Determine the primary sweep direction for Leg 1 of LOOK routing."""
        if self.velocity_mps > 0.0:
            return Direction.UP
        if self.velocity_mps < 0.0:
            return Direction.DOWN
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
        """Advance elevator physics by ``dt`` seconds."""
        if self.state is ElevatorState.IDLE:
            if not self.stop_queue:
                self.direction = Direction.IDLE
                return []
            target_m = self.building_cfg.floor_to_meters(self.stop_queue[0])
            if abs(target_m - self.position_m) <= _POSITION_EPS_M:
                self._arrive_at_stop(target_m, doors_cfg)
                return []
            self.direction = Direction.UP if target_m > self.position_m else Direction.DOWN
            self.state = ElevatorState.ACCELERATING

        if self.state in {
            ElevatorState.ACCELERATING,
            ElevatorState.CRUISING,
            ElevatorState.DECELERATING,
        }:
            self._step_motion(dt, doors_cfg)
            return []

        return []

    def _step_motion(self, dt: float, doors_cfg: DoorsConfig) -> None:
        """Advance continuous trapezoidal/triangular motion by one fixed step ``dt``."""
        if not self.stop_queue:
            self.velocity_mps = 0.0
            self.direction = Direction.IDLE
            self.state = ElevatorState.IDLE
            return

        target_m = self.building_cfg.floor_to_meters(self.stop_queue[0])
        delta_m = target_m - self.position_m
        dist_m = abs(delta_m)
        a_max = self.elevators_cfg.acceleration_mps2
        v_max = self.elevators_cfg.max_speed_mps

        if dist_m <= _POSITION_EPS_M and abs(self.velocity_mps) <= a_max * dt + 0.05:
            self._arrive_at_stop(target_m, doors_cfg)
            return

        sign = 1.0 if delta_m >= 0.0 else -1.0
        self.direction = Direction.UP if sign > 0.0 else Direction.DOWN
        prev_pos = self.position_m
        prev_v = self.velocity_mps

        # Moving opposite to the current target: brake to zero first.
        if prev_v * sign < -1e-9:
            self.state = ElevatorState.DECELERATING
            speed_after = max(0.0, abs(prev_v) - a_max * dt)
            new_v = -sign * speed_after
            self.position_m = prev_pos + 0.5 * (prev_v + new_v) * dt
            self.velocity_mps = new_v
            self.total_distance_m += abs(self.position_m - prev_pos)
            return

        d_stop = self.braking_distance_m()
        # Look one tick ahead if accelerating so we never enter a tick past braking point.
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

            if (target_m - new_pos) * sign <= _POSITION_EPS_M or (
                speed_after == 0.0 and abs(target_m - new_pos) <= 0.05
            ):
                self._arrive_at_stop(target_m, doors_cfg)
                return

            self.position_m = new_pos
            self.velocity_mps = new_v
            self.total_distance_m += abs(new_pos - prev_pos)
            return

        if abs(prev_v) < v_max - 1e-9:
            self.state = ElevatorState.ACCELERATING
            new_v = sign * v_accel
            new_pos = prev_pos + 0.5 * (prev_v + new_v) * dt
            if (target_m - new_pos) * sign <= _POSITION_EPS_M:
                self._arrive_at_stop(target_m, doors_cfg)
                return
            self.position_m = new_pos
            self.velocity_mps = new_v
            self.total_distance_m += abs(new_pos - prev_pos)
            if abs(new_v) >= v_max - 1e-9:
                self.state = ElevatorState.CRUISING
            return

        self.state = ElevatorState.CRUISING
        new_v = sign * v_max
        new_pos = prev_pos + new_v * dt
        if (target_m - new_pos) * sign <= _POSITION_EPS_M:
            self._arrive_at_stop(target_m, doors_cfg)
            return
        self.position_m = new_pos
        self.velocity_mps = new_v
        self.total_distance_m += abs(new_pos - prev_pos)

    def _arrive_at_stop(self, target_m: float, doors_cfg: DoorsConfig) -> None:
        """Snap cabin to stop floor and initiate DOORS_OPENING."""
        self.total_distance_m += abs(target_m - self.position_m)
        self.position_m = target_m
        self.velocity_mps = 0.0
        if self.stop_queue:
            self.stop_queue.pop(0)
        self.total_stops += 1
        self.door_reopen_count_this_stop = 0
        self.door_obstructed = False
        self.door_timer_s = doors_cfg.open_time_s
        self.state = ElevatorState.DOORS_OPENING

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
