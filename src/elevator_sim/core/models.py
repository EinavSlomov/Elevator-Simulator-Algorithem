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


class CallEventType(StrEnum):
    """Lifecycle event types recorded for Destination Dispatch requests."""

    CALL = "CALL"
    BOARD = "BOARD"
    ALIGHT = "ALIGHT"


def _require_strict_int(name: str, value: object, *, min_value: int | None = None) -> int:
    """Validate that value is a real int (rejecting bool and float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} ({value!r}) must be an int")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} ({value}) must be >= {min_value}")
    return value


def _require_finite_number(
    name: str,
    value: object,
    *,
    min_value: float | None = None,
    strictly_positive: bool = False,
) -> float:
    """Validate that value is a finite int/float (rejecting bool, NaN, inf)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} ({value!r}) must be a finite float")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} ({value}) must be finite")
    if strictly_positive and numeric <= 0.0:
        raise ValueError(f"{name} ({numeric}) must be > 0.0")
    if min_value is not None and numeric < min_value:
        raise ValueError(f"{name} ({numeric}) must be >= {min_value}")
    return numeric


def _freeze_value(value: Any) -> Any:
    """Recursively freeze nested mappings, sequences, sets, and bytearrays."""
    if isinstance(value, MappingProxyType):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze_value(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, set | frozenset):
        return frozenset(_freeze_value(item) for item in value)
    if isinstance(value, bytearray):
        return bytes(value)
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
    door_obstructed: bool = False
    door_reopen_count_this_stop: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "stop_queue", tuple(self.stop_queue))
        object.__setattr__(self, "onboard_requests", tuple(self.onboard_requests))
        object.__setattr__(
            self, "assigned_waiting_requests", tuple(self.assigned_waiting_requests)
        )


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
        object.__setattr__(self, "elevators", tuple(self.elevators))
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
        _require_strict_int("id", self.id, min_value=1)
        _require_finite_number("call_time", self.call_time, min_value=0.0)
        _require_strict_int("src", self.src)
        _require_strict_int("target", self.target)
        if self.src == self.target:
            raise ValueError(f"src ({self.src}) and target ({self.target}) cannot be equal")
        _require_strict_int("passenger_count", self.passenger_count, min_value=1)
        _require_finite_number("weight_kg", self.weight_kg, strictly_positive=True)

        if self.assigned_elevator_id is not None:
            _require_strict_int("assigned_elevator_id", self.assigned_elevator_id, min_value=0)
        if self.assignment_time is not None:
            _require_finite_number(
                "assignment_time", self.assignment_time, min_value=self.call_time
            )
        if self.pickup_time is not None:
            min_pickup = (
                self.assignment_time if self.assignment_time is not None else self.call_time
            )
            _require_finite_number("pickup_time", self.pickup_time, min_value=min_pickup)
        if self.dropoff_time is not None:
            if self.pickup_time is None:
                raise ValueError("dropoff_time cannot be set when pickup_time is None")
            _require_finite_number("dropoff_time", self.dropoff_time, min_value=self.pickup_time)
        object.__setattr__(self, "state", CallState(self.state))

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
        if self.pickup_time is None or self.dropoff_time is None:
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
    """Immutable record emitted when an elevator completes a floor stop.

    ``boarded`` and ``alighted`` represent passenger headcounts (not request counts).
    """

    time_s: float
    elevator_id: int
    stop_floor: int
    boarded: int
    alighted: int
    dwell_s: float

    def __post_init__(self) -> None:
        _require_finite_number("time_s", self.time_s, min_value=0.0)
        _require_strict_int("elevator_id", self.elevator_id, min_value=0)
        _require_strict_int("stop_floor", self.stop_floor)
        _require_strict_int("boarded", self.boarded, min_value=0)
        _require_strict_int("alighted", self.alighted, min_value=0)
        _require_finite_number("dwell_s", self.dwell_s, min_value=0.0)


@dataclass(frozen=True, slots=True)
class CallEvent:
    """Immutable record emitted for a call assignment, boarding, or alighting event."""

    event_type: CallEventType | str
    time_s: float
    request_id: int
    elevator_id: int
    src: int
    target: int
    passenger_count: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_type", CallEventType(self.event_type))
        _require_finite_number("time_s", self.time_s, min_value=0.0)
        _require_strict_int("request_id", self.request_id, min_value=1)
        _require_strict_int("elevator_id", self.elevator_id, min_value=0)
        _require_strict_int("src", self.src)
        _require_strict_int("target", self.target)
        if self.src == self.target:
            raise ValueError(f"src ({self.src}) and target ({self.target}) cannot be equal")
        _require_strict_int("passenger_count", self.passenger_count, min_value=1)
