"""FastAPI REST/WebSocket web bridge for interactive 3D elevator visualization."""

from __future__ import annotations

from elevator_sim.web.app import create_app
from elevator_sim.web.schemas import (
    AllocatorInfo,
    AllocatorListResponse,
    BenchmarkRunRequest,
    BenchmarkRunResponse,
    ESP32RegisterRequest,
    ESP32StatusResponse,
    GenerateRequestsResponse,
    KioskAssignmentPayload,
    KioskCallRequest,
    SelectAllocatorRequest,
    WsCommandMessage,
)
from elevator_sim.web.session import SimulationSession

__all__ = [
    "AllocatorInfo",
    "AllocatorListResponse",
    "BenchmarkRunRequest",
    "BenchmarkRunResponse",
    "ESP32RegisterRequest",
    "ESP32StatusResponse",
    "GenerateRequestsResponse",
    "KioskAssignmentPayload",
    "KioskCallRequest",
    "SelectAllocatorRequest",
    "SimulationSession",
    "WsCommandMessage",
    "create_app",
]
