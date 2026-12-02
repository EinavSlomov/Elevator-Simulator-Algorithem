"""Hardware transport, wire protocol, and dependency exception hierarchy."""

from __future__ import annotations

from elevator_sim.allocators.base import AllocatorError

__all__ = [
    "HardwareDependencyError",
    "HardwareError",
    "HardwareProtocolError",
    "HardwareTimeoutError",
    "HardwareTransportError",
]


class HardwareError(AllocatorError):
    """Base exception for hardware-in-the-loop transport and protocol failures."""


class HardwareTransportError(HardwareError):
    """Raised when WiFi HTTP or BLE GATT communication fails or times out."""


class HardwareTimeoutError(HardwareTransportError, TimeoutError):
    """Raised when a hardware allocation request or health probe exceeds its timeout."""


class HardwareProtocolError(HardwareError):
    """Raised when an outbound payload or inbound hardware frame violates the wire contract."""


class HardwareDependencyError(HardwareError):
    """Raised when an optional hardware driver such as ``bleak`` is unavailable."""
