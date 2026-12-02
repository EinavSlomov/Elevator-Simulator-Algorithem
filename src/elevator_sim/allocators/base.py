"""Allocator abstract base class, decision normalizer, and error hierarchy."""

from __future__ import annotations

from abc import ABC, abstractmethod

from elevator_sim.core import (
    AllocationDecision,
    AllocatorProtocol,
    BuildingSnapshot,
    CallRequestSnapshot,
    ElevatorSnapshot,
    ElevatorState,
    InvalidStopQueueOverrideWarning,
    SimulationConfig,
    validate_stop_queue_override,
)

__all__ = [
    "AlgorithmExecutionError",
    "AlgorithmLoadError",
    "AlgorithmTimeoutError",
    "AllocationDecision",
    "Allocator",
    "AllocatorError",
    "AllocatorProtocol",
    "InvalidStopQueueOverrideWarning",
    "OPEN_DOOR_STATES",
    "is_free_turnaround_at_door",
    "normalize_allocation_decision",
    "validate_stop_queue_override",
]

OPEN_DOOR_STATES = frozenset(
    {
        ElevatorState.DOORS_OPENING,
        ElevatorState.BOARDING,
        ElevatorState.DOORS_CLOSING,
    }
)


def is_free_turnaround_at_door(elev: ElevatorSnapshot) -> bool:
    """Return True when an open-door car has no queued stops or continuing onboard riders."""
    return (
        elev.state in OPEN_DOOR_STATES
        and not elev.stop_queue
        and all(req.target == elev.current_floor for req in elev.onboard_requests)
    )


class AllocatorError(Exception):
    """Base exception for elevator allocator loading, validation, and runtime errors."""


class AlgorithmLoadError(AllocatorError):
    """Raised when an external allocator file cannot be discovered, imported, or adapted."""


class AlgorithmExecutionError(AllocatorError):
    """Raised when an allocator fails at runtime or returns an invalid decision."""


class AlgorithmTimeoutError(AlgorithmExecutionError):
    """Raised when an allocator exceeds the configured per-call timeout budget."""


class Allocator(ABC):
    """Abstract base class for Destination Dispatch elevator allocation algorithms."""

    name: str = "UnnamedAllocator"
    version: str = "1.0"

    def on_simulation_start(self, config: SimulationConfig) -> None:  # noqa: B027
        """Optional lifecycle hook invoked at t=0 before a simulation run begins."""

    @abstractmethod
    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision | int:
        """Choose an elevator ID (or full AllocationDecision) for one incoming call."""

    def on_tick(self, building: BuildingSnapshot) -> None:  # noqa: B027
        """Optional observation-only hook invoked once per simulation tick."""

    def get_idle_parking_targets(
        self,
        building: BuildingSnapshot,
    ) -> dict[int, int] | None:
        """Optional hook returning {elevator_id: target_floor} for idle repositioning."""
        return None


def normalize_allocation_decision(
    raw: AllocationDecision | int,
    *,
    elevator_count: int,
    allocator_name: str = "Allocator",
) -> AllocationDecision:
    """Validate and wrap an allocator return value into an AllocationDecision."""
    if elevator_count <= 0:
        raise AlgorithmExecutionError(
            f"Allocator {allocator_name!r} called on building with invalid "
            f"fleet size {elevator_count}"
        )

    if isinstance(raw, AllocationDecision):
        decision = raw
    elif not isinstance(raw, bool) and isinstance(raw, int):
        if not (0 <= raw < elevator_count):
            raise AlgorithmExecutionError(
                f"Allocator {allocator_name!r} returned out-of-range elevator_id="
                f"{raw} for fleet size {elevator_count}"
            )
        decision = AllocationDecision(elevator_id=raw)
    else:
        raise AlgorithmExecutionError(
            f"Allocator {allocator_name!r} returned invalid type {type(raw).__name__}; "
            "expected int or AllocationDecision"
        )

    if not (0 <= decision.elevator_id < elevator_count):
        raise AlgorithmExecutionError(
            f"Allocator {allocator_name!r} returned out-of-range elevator_id="
            f"{decision.elevator_id} for fleet size {elevator_count}"
        )
    return decision
