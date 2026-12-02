"""Validated configuration model for ESP32 hardware-in-the-loop allocation."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, StrictInt, field_validator

from elevator_sim.core.config import StrictConfigModel

__all__ = ["ESP32HardwareConfig"]


class ESP32HardwareConfig(StrictConfigModel):
    """Connection, transport, timeout, and circuit-breaker settings for an ESP32 node."""

    transport: Literal["wifi_http", "ble_uart"] = "wifi_http"
    host: str = Field(default="192.168.4.1", min_length=1)
    port: StrictInt = Field(default=80, ge=1, le=65535)
    ble_device_name: str = Field(default="ElevatorESP32", min_length=1)
    ble_address: str | None = None
    ble_chunk_bytes: StrictInt = Field(default=180, ge=20, le=512)
    timeout_ms: float = Field(default=250.0, gt=0.0, le=10000.0)
    fallback_on_error: bool = True
    connect_on_start: bool = True
    circuit_breaker_threshold: StrictInt = Field(default=5, ge=0)
    circuit_breaker_cooldown_s: float = Field(default=5.0, ge=0.0)
    health_path: str = Field(default="/health", min_length=1)
    allocate_path: str = Field(default="/allocate", min_length=1)

    @field_validator("health_path", "allocate_path")
    @classmethod
    def _ensure_leading_slash(cls, value: str) -> str:
        if not value.startswith("/"):
            return f"/{value}"
        return value
