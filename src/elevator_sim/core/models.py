"""Core domain enums, call requests, immutable snapshots, and simulation event DTOs."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from types import MappingProxyType
from typing import Any


class Direction(IntEnum):
    """Vertical travel direction for elevators and requests."""

    DOWN = -1
    IDLE = 0
    UP = 1


class CallState(StrEnum):
    """Lifecycle states of a Destination Dispatch call request."""

    PENDING = "PENDING"
    WAITING = "WAITING"
    ONBOARD = "ONBOARD"
    COMPLETED = "COMPLETED"
    UNSERVED = "UNSERVED"


class ElevatorState(StrEnum):
    """Kinematic and door-cycle states of an elevator cabin."""

    IDLE = "IDLE"
    ACCELERATING = "ACCELERATING"
    CRUISING = "CRUISING"
    DECELERATING = "DECELERATING"
    DOORS_OPENING = "DOORS_OPENING"
    BOARDING = "BOARDING"
    DOORS_CLOSING = "DOORS_CLOSING"


def _freeze_value(value: Any) -> Any:
    """Recursively freeze nested mappings and sequences for read-only snapshots."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze_value(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze_value(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class CallRequestSnapshot:
    """Immutable view of a CallRequest exposed to allocators."""

    id: int
    call_time: float
    src: int
    target: int
    direction: Direction
    passenger_count: int
    weight_kg: float
    assigned_elevator_id: int | None
    state: CallState


@dataclass(frozen=True, slots=True)
class ElevatorSnapshot:
    """Immutable view of an Elevator's physical and queue state exposed to allocators."""

    id: int
    position_m: float
    current_floor: int
    velocity_mps: float
    direction: Direction
    state: ElevatorState
    door_open_ratio: float
    door_timer_s: float
    stop_queue: tuple[int, ...]
    onboard_requests: tuple[CallRequestSnapshot, ...]
    assigned_waiting_requests: tuple[CallRequestSnapshot, ...]
    passenger_count: int
    current_weight_kg: float
    capacity_passengers: int
    capacity_kg: float


@dataclass(frozen=True, slots=True)
class BuildingSnapshot:
    """Immutable view of the entire building exposed to allocators."""

    current_time_s: float
    min_floor: int
    max_floor: int
    lobby_floor: int
    floor_height_m: float
    elevators: tuple[ElevatorSnapshot, ...]
    active_waiting_count: int
    config_summary: Mapping[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "config_summary", _freeze_value(self.config_summary))


@dataclass(slots=True)
class CallRequest:
    """Mutable domain entity representing one Destination Dispatch call request."""

    id: int
    call_time: float
    src: int
    target: int
    passenger_count: int = 1
    weight_kg: float = 75.0
    assigned_elevator_id: int | None = None
    assignment_time: float | None = None
    pickup_time: float | None = None
    dropoff_time: float | None = None
    state: CallState = CallState.PENDING

    def __post_init__(self) -> None:
        if self.id < 1:
            raise ValueError(f"id ({self.id}) must be >= 1")
        if not math.isfinite(self.call_time) or self.call_time < 0.0:
            raise ValueError(f"call_time ({self.call_time}) must be a finite float >= 0.0")
        if self.src == self.target:
            raise ValueError(f"src ({self.src}) and target ({self.target}) cannot be equal")
        if self.passenger_count < 1:
            raise ValueError(f"passenger_count ({self.passenger_count}) must be >= 1")
        if not math.isfinite(self.weight_kg) or self.weight_kg <= 0.0:
            raise ValueError(f"weight_kg ({self.weight_kg}) must be a finite float > 0.0")

    @property
    def direction(self) -> Direction:
        """Intended travel direction from source floor to target floor."""
        return Direction.UP if self.target > self.src else Direction.DOWN

    @property
    def wait_time(self) -> float | None:
        """Hall waiting duration from call_time until pickup_time."""
        if self.pickup_time is None:
            return None
        return self.pickup_time - self.call_time

    @property
    def ride_time(self) -> float | None:
        """In-car transit duration from pickup_time until dropoff_time."""
        if self.pickup_time is None or self.dropoff_time is None:
            return None
        return self.dropoff_time - self.pickup_time

    @property
    def total_time(self) -> float | None:
        """Total service time from call_time until dropoff_time."""
        if self.dropoff_time is None:
            return None
        return self.dropoff_time - self.call_time

    def to_snapshot(self) -> CallRequestSnapshot:
        """Create an isolated immutable snapshot of this request."""
        return CallRequestSnapshot(
            id=self.id,
            call_time=self.call_time,
            src=self.src,
            target=self.target,
            direction=self.direction,
            passenger_count=self.passenger_count,
            weight_kg=self.weight_kg,
            assigned_elevator_id=self.assigned_elevator_id,
            state=self.state,
        )


@dataclass(frozen=True, slots=True)
class StopEvent:
    """Immutable record emitted when an elevator completes a floor stop."""

    time_s: float
    elevator_id: int
    stop_floor: int
    boarded: int
    alighted: int
    dwell_s: float


@dataclass(frozen=True, slots=True)
class CallEvent:
    """Immutable record emitted for a call assignment lifecycle event."""

    event_type: str
    time_s: float
    request_id: int
    elevator_id: int
    src: int
    target: int
    passenger_count: int
