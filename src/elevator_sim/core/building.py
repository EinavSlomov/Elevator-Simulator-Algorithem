"""Building domain model managing the elevator fleet and floor waiting queues."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.elevator import Elevator
from elevator_sim.core.models import BuildingSnapshot, CallRequest, _freeze_value


class Building:
    """Owns the building floor bounds, elevator fleet, and waiting passengers per floor."""

    def __init__(self, config: SimulationConfig) -> None:
        self.config: SimulationConfig = config
        self.min_floor: int = config.building.min_floor
        self.max_floor: int = config.building.max_floor
        self.lobby_floor: int = config.building.lobby_floor
        self.floor_height_m: float = config.building.floor_height_m

        # Cache frozen config_summary once (SimulationConfig is immutable) to avoid
        # recomputing SHA-256 on every 20 Hz snapshot.
        self._cached_config_summary: Mapping[str, Any] = _freeze_value(config.summary_dict())

        self.elevators: list[Elevator] = []
        self.waiting_by_floor: dict[int, list[CallRequest]] = {}
        self.reset()

    def reset(self) -> None:
        """Reset all elevators to initial floors and clear waiting floor queues."""
        initial_floors = self.config.resolved_initial_floors()
        self.elevators = [
            Elevator(
                elevator_id=idx,
                initial_floor=floor,
                elevators_cfg=self.config.elevators,
                building_cfg=self.config.building,
                doors_cfg=self.config.doors,
            )
            for idx, floor in enumerate(initial_floors)
        ]
        self.waiting_by_floor = {
            floor: [] for floor in range(self.min_floor, self.max_floor + 1)
        }

    def get_elevator(self, elevator_id: int) -> Elevator:
        """Return elevator by 0-based ID, raising IndexError if invalid."""
        if isinstance(elevator_id, bool) or not isinstance(elevator_id, int):
            raise IndexError(f"Invalid elevator_id: {elevator_id!r}")
        if not (0 <= elevator_id < len(self.elevators)):
            raise IndexError(
                f"elevator_id ({elevator_id}) out of range [0, {len(self.elevators) - 1}]"
            )
        return self.elevators[elevator_id]

    def _validate_floor(self, name: str, floor: int) -> None:
        if not (self.min_floor <= floor <= self.max_floor):
            raise ValueError(
                f"{name} ({floor}) is outside building range [{self.min_floor}, {self.max_floor}]"
            )

    def validate_request(self, req: CallRequest) -> None:
        """Verify floor bounds and single-car capacity limits for ``req``."""
        self._validate_floor("req.src", req.src)
        self._validate_floor("req.target", req.target)
        max_pax = self.config.elevators.capacity_passengers
        if req.passenger_count > max_pax:
            raise ValueError(
                f"req.passenger_count ({req.passenger_count}) exceeds "
                f"capacity_passengers ({max_pax})"
            )
        max_kg = self.config.elevators.capacity_kg
        if req.weight_kg > max_kg:
            raise ValueError(
                f"req.weight_kg ({req.weight_kg}) exceeds capacity_kg ({max_kg})"
            )

    def add_waiting_request(self, req: CallRequest) -> None:
        """Validate request constraints and enqueue ``req`` at its source floor."""
        self.validate_request(req)
        queue = self.waiting_by_floor[req.src]
        if req not in queue:
            queue.append(req)

    def remove_waiting_request(self, req: CallRequest) -> None:
        """Remove ``req`` from its source floor queue if present."""
        queue = self.waiting_by_floor.get(req.src)
        if queue is not None and req in queue:
            queue.remove(req)

    def active_waiting_count(self) -> int:
        """Total number of requests currently waiting across all floors."""
        return sum(len(queue) for queue in self.waiting_by_floor.values())

    def to_snapshot(self, current_time_s: float) -> BuildingSnapshot:
        """Create a deeply immutable BuildingSnapshot reusing cached config_summary."""
        return BuildingSnapshot(
            current_time_s=current_time_s,
            min_floor=self.min_floor,
            max_floor=self.max_floor,
            lobby_floor=self.lobby_floor,
            floor_height_m=self.floor_height_m,
            elevators=tuple(elev.to_snapshot() for elev in self.elevators),
            active_waiting_count=self.active_waiting_count(),
            config_summary=self._cached_config_summary,
        )
