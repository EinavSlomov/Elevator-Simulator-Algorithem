"""Core domain models, configuration, physics, and simulation engine."""

from elevator_sim.core.building import Building
from elevator_sim.core.config import (
    BuildingConfig,
    DoorsConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.core.elevator import Elevator
from elevator_sim.core.engine import SimulationEngine, validate_stop_queue_override
from elevator_sim.core.interfaces import (
    AllocationDecision,
    AllocatorProtocol,
    InvalidStopQueueOverrideWarning,
)
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallEvent,
    CallEventType,
    CallRequest,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    StopEvent,
)
from elevator_sim.core.recorder import BenchmarkResult, SimulationRecorder

__all__ = [
    "AllocationDecision",
    "AllocatorProtocol",
    "BenchmarkResult",
    "Building",
    "BuildingConfig",
    "BuildingSnapshot",
    "CallEvent",
    "CallEventType",
    "CallRequest",
    "CallRequestSnapshot",
    "CallState",
    "Direction",
    "DoorsConfig",
    "Elevator",
    "ElevatorSnapshot",
    "ElevatorState",
    "ElevatorsConfig",
    "InvalidStopQueueOverrideWarning",
    "SimulationConfig",
    "SimulationEngine",
    "SimulationRecorder",
    "SimulationSettings",
    "StopEvent",
    "TrafficConfig",
    "TrafficDifficulty",
    "TrafficProfile",
    "validate_stop_queue_override",
]
