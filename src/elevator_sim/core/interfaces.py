"""Core allocator protocol, decision DTO, and override warning types."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    _freeze_value,
    _require_strict_int,
)


class InvalidStopQueueOverrideWarning(UserWarning):
    """Emitted when an allocator returns an unsafe or unphysical stop_queue_override."""


@dataclass(frozen=True, slots=True)
class AllocationDecision:
    """Immutable decision returned by an allocator for a Destination Dispatch call."""

    elevator_id: int
    stop_queue_override: Sequence[int] | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_strict_int("elevator_id", self.elevator_id, min_value=0)
        if self.stop_queue_override is not None:
            frozen_stops = tuple(
                _require_strict_int(f"stop_queue_override[{idx}]", floor)
                for idx, floor in enumerate(self.stop_queue_override)
            )
            object.__setattr__(self, "stop_queue_override", frozen_stops)
        object.__setattr__(self, "metadata", _freeze_value(self.metadata))


@runtime_checkable
class AllocatorProtocol(Protocol):
    """Structural interface that all built-in, external, and hardware allocators satisfy."""

    name: str
    version: str

    def on_simulation_start(self, config: SimulationConfig) -> None:
        """Initialize allocator state before a simulation run begins."""

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision | int:
        """Choose an elevator (and optional stop_queue_override) for one incoming call."""

    def on_tick(self, building: BuildingSnapshot) -> None:
        """Optional observation-only hook invoked once per simulation tick."""
