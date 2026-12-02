"""ESP32 hardware-in-the-loop integration layer for Destination Dispatch."""

from __future__ import annotations

from elevator_sim.hardware.ble_transport import (
    NUS_RX_CHAR_UUID,
    NUS_SERVICE_UUID,
    NUS_TX_CHAR_UUID,
    BleClientLike,
    BleUartTransport,
)
from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import (
    HardwareDependencyError,
    HardwareError,
    HardwareProtocolError,
    HardwareTimeoutError,
    HardwareTransportError,
)
from elevator_sim.hardware.esp32_allocator import ESP32Allocator, create_esp32_allocator
from elevator_sim.hardware.transports import (
    HardwareTelemetry,
    HardwareTransport,
    WifiHttpTransport,
)
from elevator_sim.hardware.wire import (
    MAX_WIRE_PAYLOAD_BYTES,
    WIRE_SCHEMA_VERSION,
    decode_allocation_response,
    encode_allocation_bytes,
    encode_allocation_dict,
)

__all__ = [
    "BleClientLike",
    "BleUartTransport",
    "ESP32Allocator",
    "ESP32HardwareConfig",
    "HardwareDependencyError",
    "HardwareError",
    "HardwareProtocolError",
    "HardwareTelemetry",
    "HardwareTimeoutError",
    "HardwareTransport",
    "HardwareTransportError",
    "MAX_WIRE_PAYLOAD_BYTES",
    "NUS_RX_CHAR_UUID",
    "NUS_SERVICE_UUID",
    "NUS_TX_CHAR_UUID",
    "WIRE_SCHEMA_VERSION",
    "WifiHttpTransport",
    "create_esp32_allocator",
    "decode_allocation_response",
    "encode_allocation_bytes",
    "encode_allocation_dict",
]
