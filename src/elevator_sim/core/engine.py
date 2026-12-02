"""Discrete-time simulation engine orchestrating fleet movement, calls, and overrides."""

from __future__ import annotations

import heapq
import time
import warnings
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from elevator_sim.core.building import Building
from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.elevator import Elevator
from elevator_sim.core.interfaces import (
    AllocationDecision,
    AllocatorProtocol,
    InvalidStopQueueOverrideWarning,
)
from elevator_sim.core.models import (
    CallEvent,
    CallEventType,
    CallRequest,
    CallState,
    Direction,
    ElevatorState,
    StopEvent,
)
from elevator_sim.core.recorder import BenchmarkResult, SimulationRecorder


@dataclass(frozen=True, slots=True)
class _RequestSpec:
    id: int
    call_time: float
    src: int
    target: int
    passenger_count: int
    weight_kg: float

    def instantiate(self) -> CallRequest:
        return CallRequest(
            id=self.id,
            call_time=self.call_time,
            src=self.src,
            target=self.target,
            passenger_count=self.passenger_count,
            weight_kg=self.weight_kg,
        )


def validate_stop_queue_override(
    elevator: Elevator,
    new_request: CallRequest,
    override: Sequence[int],
    min_floor: int,
    max_floor: int,
) -> tuple[bool, str | None]:
    """Validate safety and physics invariants for an Option 2 stop_queue_override."""
    floors = list(override)
    prev_floor: int | None = None
    for idx, floor in enumerate(floors):
        if isinstance(floor, bool) or not isinstance(floor, int):
            return False, f"stop_queue_override[{idx}] ({floor!r}) must be an int"
        if not (min_floor <= floor <= max_floor):
            return False, (
                f"stop_queue_override[{idx}] ({floor}) outside [{min_floor}, {max_floor}]"
            )
        if prev_floor is not None and floor == prev_floor:
            return False, f"consecutive duplicate floor {floor} in stop_queue_override"
        prev_floor = floor

    if floors and elevator.state in {
        ElevatorState.ACCELERATING,
        ElevatorState.CRUISING,
        ElevatorState.DECELERATING,
    }:
        committed = elevator.stop_queue[0] if elevator.stop_queue else None
        if floors[0] != committed and not elevator.can_stop_at_floor(floors[0]):
            return False, (
                f"first override stop {floors[0]} violates braking commit distance "
                f"({elevator.braking_distance_m():.2f}m)"
            )

    cur_floor = elevator.nearest_floor()
    # DOORS_CLOSING is conservatively treated as closed here because reopen budget
    # is not passed into this validator; overrides during closing must preserve a return pair.
    at_open_door = elevator.state in {ElevatorState.DOORS_OPENING, ElevatorState.BOARDING}

    for req in elevator.onboard:
        if at_open_door and req.target == cur_floor:
            continue
        if req.target not in floors:
            return False, f"override drops onboard passenger target floor {req.target}"

    alighting_pax = (
        sum(req.passenger_count for req in elevator.onboard if req.target == cur_floor)
        if at_open_door
        else 0
    )
    alighting_kg = (
        sum(req.weight_kg for req in elevator.onboard if req.target == cur_floor)
        if at_open_door
        else 0.0
    )
    rem_pax = elevator.elevators_cfg.capacity_passengers - (
        elevator.current_passenger_count() - alighting_pax
    )
    rem_kg = elevator.elevators_cfg.capacity_kg - (
        elevator.current_weight_kg() - alighting_kg
    )

    effective_dep_dir = elevator.stop_departure_dir
    if at_open_door and effective_dep_dir == Direction.IDLE:
        non_alighting = [req for req in elevator.onboard if req.target != cur_floor]
        if floors and floors[0] != cur_floor:
            effective_dep_dir = Direction.UP if floors[0] > cur_floor else Direction.DOWN
        elif non_alighting:
            effective_dep_dir = (
                Direction.UP if non_alighting[0].target > cur_floor else Direction.DOWN
            )

    waiting_obligations = [*elevator.assigned_waiting]
    if new_request not in waiting_obligations:
        waiting_obligations.append(new_request)
    waiting_obligations.sort(key=lambda r: (r.call_time, r.id))

    deferred_ids = elevator.deferred_ids
    for req in waiting_obligations:
        fits_now = req.passenger_count <= rem_pax and req.weight_kg <= rem_kg + 1e-9
        same_dir_or_unset = (
            effective_dep_dir == Direction.IDLE or effective_dep_dir == req.direction
        )
        can_board_now = (
            at_open_door
            and cur_floor == req.src
            and req.id not in deferred_ids
            and same_dir_or_unset
            and fits_now
        )
        if can_board_now:
            if effective_dep_dir == Direction.IDLE:
                effective_dep_dir = req.direction
            rem_pax -= req.passenger_count
            rem_kg -= req.weight_kg
            if req.target not in floors:
                return False, f"override omits target {req.target} for boarding request {req.id}"
            continue

        min_idx = 1 if (at_open_door and req.src == cur_floor) else 0
        if req.src not in floors[min_idx:]:
            return False, f"override omits waiting pickup floor {req.src} for request {req.id}"
        if not Elevator.has_directional_pair(floors, req, min_start_idx=min_idx):
            return False, (
                f"override must depart pickup {req.src} in {req.direction.name} direction "
                f"before visiting target {req.target} for request {req.id}"
            )

    return True, None


class SimulationEngine:
    """Discrete-time orchestrator driving calls, allocation, physics, and recording."""

    def __init__(
        self,
        config: SimulationConfig,
        allocator: AllocatorProtocol,
        requests: Sequence[CallRequest] | None = None,
    ) -> None:
        self.config: SimulationConfig = config
        self.allocator: AllocatorProtocol = allocator
        self.building: Building = Building(config)
        self.recorder: SimulationRecorder = SimulationRecorder()

        self._initial_specs: list[_RequestSpec] = [
            _RequestSpec(
                id=req.id,
                call_time=req.call_time,
                src=req.src,
                target=req.target,
                passenger_count=req.passenger_count,
                weight_kg=req.weight_kg,
            )
            for req in (requests or ())
        ]

        self.current_time_s: float = 0.0
        self.tick_count: int = 0
        self.is_finished: bool = False
        self.recent_events: deque[dict[str, Any]] = deque(maxlen=50)

        self._all_requests: list[CallRequest] = []
        self._req_by_id: dict[int, CallRequest] = {}
        self._pending_heap: list[tuple[float, int, CallRequest]] = []
        self._max_call_time: float = 0.0
        self._next_request_id: int = 1
        self._timed_out: bool = False

        on_tick_fn = getattr(type(self.allocator), "on_tick", None)
        code = getattr(on_tick_fn, "__code__", None)
        self._has_on_tick: bool = bool(
            on_tick_fn is not None
            and (code is None or code.co_names or code.co_freevars or len(code.co_code) > 6)
        )
        park_fn = getattr(type(self.allocator), "get_idle_parking_targets", None)
        self._has_idle_parking: bool = bool(
            park_fn is not None
            and getattr(park_fn, "__qualname__", "") != "Allocator.get_idle_parking_targets"
        )

        self.reset()

    @property
    def all_requests(self) -> tuple[CallRequest, ...]:
        """Read-only tuple of all scheduled and live-injected requests."""
        return tuple(self._all_requests)

    def _validate_requests_batch(self, requests: Sequence[CallRequest]) -> None:
        """Verify unique request IDs and building constraints before activating requests."""
        seen_ids: set[int] = set()
        for req in requests:
            if req.id in seen_ids:
                raise ValueError(f"Duplicate CallRequest id {req.id}")
            seen_ids.add(req.id)
            self.building.validate_request(req)

    def reset(self, requests: Sequence[CallRequest] | None = None) -> None:
        """Restore t=0, reset fleet & recorder, and reload clean CallRequest clones."""
        if requests is not None:
            self._validate_requests_batch(requests)
            self._initial_specs = [
                _RequestSpec(
                    id=req.id,
                    call_time=req.call_time,
                    src=req.src,
                    target=req.target,
                    passenger_count=req.passenger_count,
                    weight_kg=req.weight_kg,
                )
                for req in requests
            ]

        instantiated = [spec.instantiate() for spec in self._initial_specs]
        self._validate_requests_batch(instantiated)

        self.building.reset()
        self.recorder.reset()
        self.current_time_s = 0.0
        self.tick_count = 0
        self.is_finished = False
        self._timed_out = False
        self.recent_events.clear()

        self._all_requests = instantiated
        self._req_by_id = {req.id: req for req in self._all_requests}
        self._pending_heap = [
            (req.call_time, req.id, req) for req in self._all_requests
        ]
        heapq.heapify(self._pending_heap)
        self._max_call_time = max((req.call_time for req in self._all_requests), default=0.0)
        self._next_request_id = max((req.id for req in self._all_requests), default=0) + 1

        self.allocator.on_simulation_start(self.config)

    def inject_live_call(
        self,
        src: int,
        target: int,
        passenger_count: int = 1,
        weight_kg: float | None = None,
    ) -> CallRequest:
        """Schedule and immediately allocate a live Destination Dispatch call at current_time_s."""
        if self._timed_out:
            raise RuntimeError("Cannot inject live call after simulation drain timeout")
        resolved_weight = (
            weight_kg
            if weight_kg is not None
            else passenger_count * self.config.traffic.avg_passenger_weight_kg
        )
        req_id = self._next_request_id
        if req_id in self._req_by_id:
            raise ValueError(f"Duplicate CallRequest id {req_id}")
        req = CallRequest(
            id=req_id,
            call_time=self.current_time_s,
            src=src,
            target=target,
            passenger_count=passenger_count,
            weight_kg=resolved_weight,
        )
        self._dispatch_request(req)
        self._next_request_id = req_id + 1
        self._all_requests.append(req)
        self._req_by_id[req.id] = req
        self._max_call_time = max(self._max_call_time, req.call_time)
        self.is_finished = False
        return req

    def _dispatch_request(self, req: CallRequest) -> None:
        """Validate request, ask allocator for assignment, and enqueue without partial mutation."""
        self.building.validate_request(req)
        building_snap = self.building.to_snapshot(self.current_time_s)
        raw_decision = self.allocator.allocate(req.to_snapshot(), building_snap)

        if isinstance(raw_decision, AllocationDecision):
            decision = raw_decision
        elif not isinstance(raw_decision, bool) and isinstance(raw_decision, int):
            decision = AllocationDecision(elevator_id=raw_decision)
        else:
            raise ValueError(
                f"Allocator {self.allocator.name!r} returned invalid type {type(raw_decision)}"
            )

        if not (0 <= decision.elevator_id < len(self.building.elevators)):
            raise ValueError(
                f"Allocator {self.allocator.name!r} returned out-of-range "
                f"elevator_id={decision.elevator_id}"
            )

        self.building.add_waiting_request(req)
        elevator = self.building.get_elevator(decision.elevator_id)
        dispatch_time = max(self.current_time_s, req.call_time)
        req.assigned_elevator_id = elevator.id
        req.assignment_time = dispatch_time
        req.state = CallState.WAITING

        call_ev = CallEvent(
            event_type=CallEventType.CALL,
            time_s=dispatch_time,
            request_id=req.id,
            elevator_id=elevator.id,
            src=req.src,
            target=req.target,
            passenger_count=req.passenger_count,
        )
        self.recorder.record_call_event(call_ev)
        self.recent_events.append(
            {
                "type": "CALL",
                "text": f"Call #{req.id}: {req.src} -> {req.target} -> E{elevator.id}",
                "elevator_id": elevator.id,
                "t": self.current_time_s,
            }
        )

        if decision.stop_queue_override is not None:
            is_valid, reason = validate_stop_queue_override(
                elevator=elevator,
                new_request=req,
                override=decision.stop_queue_override,
                min_floor=self.building.min_floor,
                max_floor=self.building.max_floor,
            )
            if is_valid:
                elevator.set_stop_queue(decision.stop_queue_override)
                elevator.assign_call(req, use_default_look=False)
                return

            msg = (
                f"Invalid stop_queue_override for elevator {elevator.id}: {reason}; "
                "falling back to default LOOK."
            )
            warnings.warn(msg, InvalidStopQueueOverrideWarning, stacklevel=2)
            self.recorder.record_warning(msg)

        elevator.assign_call(req, use_default_look=True)

    def step(self) -> None:
        """Advance the simulation by one fixed timestep ``dt_s``."""
        if self.is_finished:
            return

        dt = self.config.simulation.dt_s

        while self._pending_heap and self._pending_heap[0][0] <= self.current_time_s + 1e-12:
            _, _, req = heapq.heappop(self._pending_heap)
            self._dispatch_request(req)

        if self._has_on_tick or self._has_idle_parking:
            snap = self.building.to_snapshot(self.current_time_s)
            if self._has_on_tick:
                self.allocator.on_tick(snap)
            if self._has_idle_parking and (
                self._pending_heap or snap.active_waiting_count > 0
            ):
                targets = self.allocator.get_idle_parking_targets(snap)
                if targets:
                    for elev_id, target_floor in targets.items():
                        if not (0 <= elev_id < len(self.building.elevators)):
                            continue
                        if not (self.building.min_floor <= target_floor <= self.building.max_floor):
                            continue
                        elev = self.building.elevators[elev_id]
                        if (
                            elev.state is ElevatorState.IDLE
                            and not elev.stop_queue
                            and not elev.onboard
                            and not elev.assigned_waiting
                        ):
                            elev.set_parking_target(target_floor)

        for elevator in self.building.elevators:
            events = elevator.step(dt, self.current_time_s, self.config.doors)
            for ev in events:
                if isinstance(ev, StopEvent):
                    self.recorder.record_stop_event(ev)
                    self.recent_events.append(
                        {
                            "type": "STOP",
                            "text": (
                                f"E{ev.elevator_id} @ F{ev.stop_floor} "
                                f"(+{ev.boarded}/-{ev.alighted})"
                            ),
                            "elevator_id": ev.elevator_id,
                            "t": ev.time_s,
                        }
                    )
                else:
                    self.recorder.record_call_event(ev)
                    if ev.event_type is CallEventType.BOARD:
                        boarded_req = self._req_by_id.get(ev.request_id)
                        if boarded_req is not None:
                            self.building.remove_waiting_request(boarded_req)

        self.tick_count += 1
        self.current_time_s = round(self.tick_count * dt, 9)

        if self._all_requests and not self._pending_heap:
            all_elevators_idle = all(
                elev.state is ElevatorState.IDLE for elev in self.building.elevators
            )
            if all_elevators_idle and all(
                req.state is CallState.COMPLETED for req in self._all_requests
            ):
                self.is_finished = True
                return

            drain_deadline = self._max_call_time + self.config.simulation.drain_timeout_s
            if self.current_time_s >= drain_deadline - 1e-9:
                for req in self._all_requests:
                    if req.state is not CallState.COMPLETED:
                        req.state = CallState.UNSERVED
                self._timed_out = True
                self.is_finished = True

    def run_headless(self) -> BenchmarkResult:
        """Run the simulation from current state until completion or drain timeout."""
        t0 = time.perf_counter()
        if not self._all_requests and not self._pending_heap:
            self.is_finished = True
        while not self.is_finished:
            self.step()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        hw_telemetry_fn = getattr(self.allocator, "get_telemetry", None)
        hardware_telemetry = hw_telemetry_fn() if callable(hw_telemetry_fn) else None
        return self.recorder.build_result(
            building=self.building,
            requests=self._all_requests,
            algorithm_name=self.allocator.name,
            algorithm_version=self.allocator.version,
            sim_duration_s=self.current_time_s,
            compute_time_ms=elapsed_ms,
            hardware_telemetry=hardware_telemetry,
        )

    def get_ui_frame(self, is_playing: bool = False, speed: float = 1.0) -> dict[str, Any]:
        """Build a JSON-serializable state frame for the 3D WebSocket frontend."""
        completed = [req for req in self._all_requests if req.state is CallState.COMPLETED]
        wait_times = [req.wait_time for req in completed if req.wait_time is not None]
        total_times = [req.total_time for req in completed if req.total_time is not None]

        elevators_payload = [
            {
                "id": elev.id,
                "position_m": round(elev.position_m, 4),
                "velocity_mps": round(elev.velocity_mps, 4),
                "direction": int(elev.direction),
                "state": elev.state.value,
                "door_open_ratio": round(elev.door_open_ratio, 4),
                "door_obstructed": elev.door_obstructed,
                "passenger_count": elev.current_passenger_count(),
                "capacity_passengers": elev.elevators_cfg.capacity_passengers,
                "stop_queue": list(elev.stop_queue),
            }
            for elev in self.building.elevators
        ]

        waiting_payload = [
            {
                "id": req.id,
                "src": req.src,
                "target": req.target,
                "passenger_count": req.passenger_count,
                "assigned_elevator_id": req.assigned_elevator_id,
                "call_time": req.call_time,
            }
            for floor_queue in self.building.waiting_by_floor.values()
            for req in floor_queue
        ]

        return {
            "t": self.current_time_s,
            "is_playing": is_playing,
            "speed": speed,
            "is_finished": self.is_finished,
            "active_allocator": {
                "name": self.allocator.name,
                "version": self.allocator.version,
            },
            "elevators": elevators_payload,
            "waiting_requests": waiting_payload,
            "recent_events": list(self.recent_events),
            "metrics": {
                "completed": len(completed),
                "total": len(self._all_requests),
                "avg_wait_s": (sum(wait_times) / len(wait_times)) if wait_times else 0.0,
                "avg_total_s": (sum(total_times) / len(total_times)) if total_times else 0.0,
                "max_wait_s": max(wait_times) if wait_times else 0.0,
                "door_reopens": sum(e.total_door_reopens for e in self.building.elevators),
                "overflows": sum(e.capacity_overflow_count for e in self.building.elevators),
            },
        }
