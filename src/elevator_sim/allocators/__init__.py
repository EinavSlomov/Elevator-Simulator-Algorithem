"""Destination Dispatch allocators, baselines, and external plugin loader."""

from __future__ import annotations

from elevator_sim.allocators.base import (
    AlgorithmExecutionError,
    AlgorithmLoadError,
    AlgorithmTimeoutError,
    AllocationDecision,
    Allocator,
    AllocatorError,
    AllocatorProtocol,
    InvalidStopQueueOverrideWarning,
    normalize_allocation_decision,
    validate_stop_queue_override,
)
from elevator_sim.allocators.baselines import (
    FCFSAllocator,
    NearestElevatorAllocator,
    SCANLookAllocator,
)
from elevator_sim.allocators.loader import (
    AlgorithmLoader,
    FunctionAllocatorAdapter,
    ProtectedAllocator,
)
from elevator_sim.allocators.optimal_dd import OptimalDDAllocator
from elevator_sim.allocators.smart_dd import SmartDestinationDispatchAllocator

BUILTIN_ALLOCATORS: dict[str, type[Allocator]] = {
    "fcfs": FCFSAllocator,
    "nearest": NearestElevatorAllocator,
    "scan": SCANLookAllocator,
    "smart_dd": SmartDestinationDispatchAllocator,
    "optimal_dd": OptimalDDAllocator,
}


def get_builtin_allocator(name: str) -> Allocator:
    """Instantiate a built-in allocator by slug (case-insensitive)."""
    key = name.strip().lower()
    cls = BUILTIN_ALLOCATORS.get(key)
    if cls is None:
        valid = ", ".join(sorted(BUILTIN_ALLOCATORS))
        raise AlgorithmLoadError(
            f"Unknown built-in allocator {name!r}; expected one of: {valid}"
        )
    return cls()


__all__ = [
    "AlgorithmExecutionError",
    "AlgorithmLoadError",
    "AlgorithmLoader",
    "AlgorithmTimeoutError",
    "AllocationDecision",
    "Allocator",
    "AllocatorError",
    "AllocatorProtocol",
    "BUILTIN_ALLOCATORS",
    "FCFSAllocator",
    "FunctionAllocatorAdapter",
    "InvalidStopQueueOverrideWarning",
    "NearestElevatorAllocator",
    "OptimalDDAllocator",
    "ProtectedAllocator",
    "SCANLookAllocator",
    "SmartDestinationDispatchAllocator",
    "get_builtin_allocator",
    "normalize_allocation_decision",
    "validate_stop_queue_override",
]
