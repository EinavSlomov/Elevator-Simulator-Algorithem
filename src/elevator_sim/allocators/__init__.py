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

__all__ = [
    "AlgorithmExecutionError",
    "AlgorithmLoadError",
    "AlgorithmTimeoutError",
    "AllocationDecision",
    "Allocator",
    "AllocatorError",
    "AllocatorProtocol",
    "FCFSAllocator",
    "InvalidStopQueueOverrideWarning",
    "NearestElevatorAllocator",
    "SCANLookAllocator",
    "normalize_allocation_decision",
    "validate_stop_queue_override",
]
