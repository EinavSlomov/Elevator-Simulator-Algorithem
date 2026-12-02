"""Strict Pydantic REST and WebSocket payload schemas for the web bridge."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

__all__ = [
    "AllocatorInfo",
    "AllocatorListResponse",
    "BenchmarkRunRequest",
    "BenchmarkRunResponse",
    "GenerateRequestsResponse",
    "KioskAssignmentPayload",
    "KioskCallRequest",
    "SelectAllocatorRequest",
    "WsCommandMessage",
]


class _StrictApiModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        frozen=True,
    )


class GenerateRequestsResponse(_StrictApiModel):
    """Response payload returned after generating or uploading a request stream."""

    config_hash: str
    request_count: int
    summary: dict[str, Any]
    preview_requests: list[dict[str, Any]]


class AllocatorInfo(_StrictApiModel):
    """Descriptor for a built-in or uploaded allocator registered in a session."""

    id: str
    name: str
    version: str
    source: Literal["builtin", "uploaded"]


class AllocatorListResponse(_StrictApiModel):
    """List of available allocators alongside the currently active allocator ID."""

    active_allocator_id: str
    allocators: list[AllocatorInfo]


class SelectAllocatorRequest(_StrictApiModel):
    """Request payload to switch the active simulation allocator."""

    allocator_id: str = Field(min_length=1)


class BenchmarkRunRequest(_StrictApiModel):
    """Request payload specifying which registered allocators to benchmark."""

    allocator_ids: list[str] | None = None

    @field_validator("allocator_ids")
    @classmethod
    def _reject_empty_list(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            if not value:
                raise ValueError("allocator_ids cannot be empty when specified")
            if any(not item.strip() for item in value):
                raise ValueError("allocator_ids cannot contain blank entries")
        return value


class BenchmarkRunResponse(_StrictApiModel):
    """Sorted multi-allocator benchmark metrics response."""

    config_hash: str
    request_count: int
    results: list[dict[str, Any]]


class KioskCallRequest(_StrictApiModel):
    """Live Destination Dispatch kiosk call payload."""

    src: StrictInt
    target: StrictInt
    passenger_count: StrictInt = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _validate_distinct_floors(self) -> KioskCallRequest:
        if self.src == self.target:
            raise ValueError(f"src ({self.src}) and target ({self.target}) cannot be equal")
        return self


class KioskAssignmentPayload(_StrictApiModel):
    """Immediate WebSocket acknowledgment answering a live kiosk call."""

    type: Literal["kiosk_assignment"] = "kiosk_assignment"
    request_id: int
    assigned_elevator_id: int
    src: int
    target: int
    passenger_count: int


class WsCommandMessage(_StrictApiModel):
    """Validated client-to-server WebSocket control command."""

    cmd: Literal["play", "pause", "step", "set_speed", "reset", "kiosk_call"]
    speed: float | None = None
    src: StrictInt | None = None
    target: StrictInt | None = None
    passenger_count: StrictInt | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_command_fields(self) -> WsCommandMessage:
        if self.cmd == "set_speed":
            if (
                self.speed is None
                or isinstance(self.speed, bool)
                or not math.isfinite(self.speed)
                or not (0.5 <= self.speed <= 50.0)
            ):
                raise ValueError("set_speed requires finite speed in [0.5, 50.0]")
        elif self.cmd == "kiosk_call":
            if self.src is None or self.target is None:
                raise ValueError("kiosk_call requires both src and target")
            if self.src == self.target:
                raise ValueError(f"src ({self.src}) and target ({self.target}) cannot be equal")
        return self
