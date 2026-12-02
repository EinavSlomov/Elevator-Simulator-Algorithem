"""Built-in baseline elevator dispatch algorithms."""

from __future__ import annotations

from elevator_sim.allocators.base import (
    AlgorithmExecutionError,
    Allocator,
    is_free_turnaround_at_door,
)
from elevator_sim.core import (
    BuildingSnapshot,
    CallRequestSnapshot,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    SimulationConfig,
)

__all__ = [
    "FCFSAllocator",
    "NearestElevatorAllocator",
    "SCANLookAllocator",
]

_NEAREST_OVERLOAD_PENALTY_FLOORS = 500.0
_SCAN_OVERLOAD_PENALTY_FLOORS = 1000.0
_POSITION_TOLERANCE_M = 0.02
_DEFAULT_ACCELERATION_MPS2 = 1.0


def _require_elevators(building: BuildingSnapshot, allocator_name: str) -> None:
    if not building.elevators:
        raise AlgorithmExecutionError(
            f"Allocator {allocator_name!r} received building with zero elevators"
        )


def _active_passenger_load(elev: ElevatorSnapshot) -> tuple[int, float]:
    waiting_pax = sum(req.passenger_count for req in elev.assigned_waiting_requests)
    waiting_kg = sum(req.weight_kg for req in elev.assigned_waiting_requests)
    return (elev.passenger_count + waiting_pax, elev.current_weight_kg + waiting_kg)


def _would_exceed_capacity(
    elev: ElevatorSnapshot,
    request: CallRequestSnapshot,
) -> bool:
    load_pax, load_kg = _active_passenger_load(elev)
    return (
        (load_pax + request.passenger_count) > elev.capacity_passengers
        or (load_kg + request.weight_kg) > (elev.capacity_kg + 1e-9)
    )


def _effective_sweep_direction(elev: ElevatorSnapshot) -> Direction:
    if elev.state is ElevatorState.IDLE or is_free_turnaround_at_door(elev):
        return Direction.IDLE
    if elev.velocity_mps > 0.0:
        return Direction.UP
    if elev.velocity_mps < 0.0:
        return Direction.DOWN
    return elev.direction


class FCFSAllocator(Allocator):
    """Cyclic round-robin FCFS lower-bound baseline allocator."""

    name: str = "FCFSAllocator"
    version: str = "1.0"

    def __init__(self) -> None:
        self._next_index: int = 0

    def on_simulation_start(self, config: SimulationConfig) -> None:
        self._next_index = 0

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> int:
        _require_elevators(building, self.name)
        chosen = building.elevators[self._next_index % len(building.elevators)].id
        self._next_index += 1
        return chosen


class NearestElevatorAllocator(Allocator):
    """Assigns each call to the spatially nearest car with a capacity overload penalty."""

    name: str = "NearestElevatorAllocator"
    version: str = "1.0"

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> int:
        _require_elevators(building, self.name)
        floor_h = building.floor_height_m
        req_y = request.src * floor_h

        def _score(elev: ElevatorSnapshot) -> tuple[float, int, int]:
            dist_floors = abs(elev.position_m - req_y) / floor_h
            penalty = (
                _NEAREST_OVERLOAD_PENALTY_FLOORS
                if _would_exceed_capacity(elev, request)
                else 0.0
            )
            active_pax, _ = _active_passenger_load(elev)
            return (dist_floors + penalty, active_pax, elev.id)

        return min(building.elevators, key=_score).id


class SCANLookAllocator(Allocator):
    """Classical directional LOOK sweep-distance heuristic with braking commit awareness."""

    name: str = "SCANLookAllocator"
    version: str = "1.0"

    def __init__(self) -> None:
        self._acceleration_mps2: float = _DEFAULT_ACCELERATION_MPS2

    def on_simulation_start(self, config: SimulationConfig) -> None:
        self._acceleration_mps2 = config.elevators.acceleration_mps2

    def _estimate_sweep_distance_m(
        self,
        elev: ElevatorSnapshot,
        request: CallRequestSnapshot,
        floor_h: float,
    ) -> float:
        req_y = request.src * floor_h
        sweep_dir = _effective_sweep_direction(elev)
        if sweep_dir is Direction.IDLE:
            return abs(req_y - elev.position_m)

        at_open_door = (
            abs(elev.position_m - req_y) <= _POSITION_TOLERANCE_M
            and elev.state in {ElevatorState.DOORS_OPENING, ElevatorState.BOARDING}
            and sweep_dir == request.direction
        )
        if at_open_door:
            return 0.0

        d_stop = (elev.velocity_mps * elev.velocity_mps) / (
            2.0 * self._acceleration_mps2
        )
        signed_reach = (
            (req_y - elev.position_m)
            if sweep_dir is Direction.UP
            else (elev.position_m - req_y)
        )
        can_stop_ahead = signed_reach >= (d_stop - _POSITION_TOLERANCE_M)
        if sweep_dir == request.direction and can_stop_ahead:
            return abs(req_y - elev.position_m)

        queue_ys = [floor * floor_h for floor in elev.stop_queue]
        if sweep_dir is Direction.UP:
            extreme_m = max([elev.position_m, *queue_ys])
            if request.direction is Direction.DOWN:
                return (extreme_m - elev.position_m) + abs(extreme_m - req_y)
            low_turn_m = min([req_y, *queue_ys])
            return (
                (extreme_m - elev.position_m)
                + (extreme_m - low_turn_m)
                + (req_y - low_turn_m)
            )

        extreme_m = min([elev.position_m, *queue_ys])
        if request.direction is Direction.UP:
            return (elev.position_m - extreme_m) + abs(req_y - extreme_m)
        high_turn_m = max([req_y, *queue_ys])
        return (
            (elev.position_m - extreme_m)
            + (high_turn_m - extreme_m)
            + (high_turn_m - req_y)
        )

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> int:
        _require_elevators(building, self.name)
        floor_h = building.floor_height_m

        def _score(elev: ElevatorSnapshot) -> tuple[float, int, int]:
            dist_m = self._estimate_sweep_distance_m(elev, request, floor_h)
            stop_overhead_m = 0.25 * floor_h * len(elev.stop_queue)
            overload_m = (
                (_SCAN_OVERLOAD_PENALTY_FLOORS * floor_h)
                if _would_exceed_capacity(elev, request)
                else 0.0
            )
            active_pax, _ = _active_passenger_load(elev)
            return (dist_m + stop_overhead_m + overload_m, active_pax, elev.id)

        return min(building.elevators, key=_score).id
