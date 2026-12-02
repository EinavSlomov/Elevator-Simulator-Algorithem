"""ESP32 hardware-in-the-loop integration layer for Destination Dispatch."""

from __future__ import annotations

from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import (
    HardwareDependencyError,
    HardwareError,
    HardwareProtocolError,
    HardwareTransportError,
)
from elevator_sim.hardware.wire import (
    MAX_WIRE_PAYLOAD_BYTES,
    WIRE_SCHEMA_VERSION,
    decode_allocation_response,
    encode_allocation_bytes,
    encode_allocation_dict,
)

__all__ = [
    "ESP32HardwareConfig",
    "HardwareDependencyError",
    "HardwareError",
    "HardwareProtocolError",
    "HardwareTransportError",
    "MAX_WIRE_PAYLOAD_BYTES",
    "WIRE_SCHEMA_VERSION",
    "decode_allocation_response",
    "encode_allocation_bytes",
    "encode_allocation_dict",
]
