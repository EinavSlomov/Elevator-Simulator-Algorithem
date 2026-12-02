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

__all__ = [
    "AlgorithmExecutionError",
    "AlgorithmLoadError",
    "AlgorithmTimeoutError",
    "AllocationDecision",
    "Allocator",
    "AllocatorError",
    "AllocatorProtocol",
    "InvalidStopQueueOverrideWarning",
    "normalize_allocation_decision",
    "validate_stop_queue_override",
]
