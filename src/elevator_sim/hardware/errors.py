"""Hardware transport, wire protocol, and dependency exception hierarchy."""

from __future__ import annotations

from elevator_sim.allocators.base import AllocatorError

__all__ = [
    "HardwareDependencyError",
    "HardwareError",
    "HardwareProtocolError",
    "HardwareTransportError",
]


class HardwareError(AllocatorError):
    """Base exception for hardware-in-the-loop transport and protocol failures."""


class HardwareTransportError(HardwareError):
    """Raised when WiFi HTTP or BLE GATT communication fails or times out."""


class HardwareProtocolError(HardwareError):
    """Raised when an outbound payload or inbound hardware frame violates the wire contract."""


class HardwareDependencyError(HardwareError):
    """Raised when an optional hardware driver such as ``bleak`` is unavailable."""
