"""Resilient ESP32 hardware-in-the-loop Allocator with fallback and circuit breaker."""

from __future__ import annotations

import time
import warnings
from collections.abc import Callable
from typing import Any

from elevator_sim.allocators import (
    AlgorithmExecutionError,
    AlgorithmTimeoutError,
    AllocationDecision,
    Allocator,
    SmartDestinationDispatchAllocator,
    normalize_allocation_decision,
)
from elevator_sim.core import BuildingSnapshot, CallRequestSnapshot, SimulationConfig
from elevator_sim.hardware.ble_transport import BleUartTransport
from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import (
    HardwareError,
    HardwareProtocolError,
    HardwareTimeoutError,
)
from elevator_sim.hardware.transports import (
    HardwareTelemetry,
    HardwareTransport,
    WifiHttpTransport,
)
from elevator_sim.hardware.wire import decode_allocation_response, encode_allocation_bytes

__all__ = [
    "ESP32Allocator",
    "create_esp32_allocator",
]


class ESP32Allocator(Allocator):
    """Remote Destination Dispatch allocator backed by an ESP32 over WiFi or BLE."""

    name = "ESP32HardwareAllocator"
    version = "1.0"

    def __init__(
        self,
        *,
        config: ESP32HardwareConfig | None = None,
        transport: HardwareTransport | None = None,
        fallback_allocator: Allocator | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config if config is not None else ESP32HardwareConfig()
        self._transport: HardwareTransport = (
            transport if transport is not None else _build_transport(self._config)
        )
        self._fallback: Allocator = (
            fallback_allocator
            if fallback_allocator is not None
            else SmartDestinationDispatchAllocator()
        )
        self._clock = clock
        self._circuit_opened_at: float | None = None
        self.telemetry = HardwareTelemetry(transport_mode=self._config.transport)

    @property
    def hardware_config(self) -> ESP32HardwareConfig:
        """Return immutable configuration used by this hardware allocator."""
        return self._config

    def on_simulation_start(self, config: SimulationConfig) -> None:
        """Reset telemetry counters, prepare fallback allocator, and connect transport."""
        self.telemetry.reset()
        self.telemetry.connected = False
        self._circuit_opened_at = None
        self._fallback.on_simulation_start(config)
        if not self._config.connect_on_start:
            return
        try:
            self._transport.connect()
            if self._transport.transport_name == "ble_uart":
                self.telemetry.connected = True
        except Exception as exc:
            self.telemetry.connected = False
            self.telemetry.last_error = f"Connect failed: {exc}"
            if not self._config.fallback_on_error:
                raise AlgorithmExecutionError(
                    f"Failed to connect ESP32 transport ({self._config.transport}): {exc}"
                ) from exc
            warnings.warn(
                f"ESP32 connect failed ({exc}); using SmartDD fallback.",
                RuntimeWarning,
                stacklevel=2,
            )

    def _fallback_decision(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
        *,
        kind: str,
        reason: str,
    ) -> AllocationDecision:
        if kind in {"timeout", "transport", "circuit_open"}:
            self.telemetry.connected = False
        self.telemetry.record_fallback(kind, reason)
        threshold = self._config.circuit_breaker_threshold
        if (
            kind != "circuit_open"
            and threshold > 0
            and self.telemetry.consecutive_failures >= threshold
        ):
            self.telemetry.circuit_open = True
            self._circuit_opened_at = self._clock()

        if kind != "circuit_open":
            warnings.warn(
                f"ESP32 allocator fallback ({kind}): {reason}",
                RuntimeWarning,
                stacklevel=3,
            )

        raw = self._fallback.allocate(request, building)
        return normalize_allocation_decision(
            raw,
            elevator_count=len(building.elevators),
            allocator_name=self._fallback.name,
        )

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision:
        """Delegate call allocation to ESP32 over WiFi/BLE, falling back cleanly on fault."""
        now = self._clock()
        if self.telemetry.circuit_open and self._circuit_opened_at is not None:
            elapsed = now - self._circuit_opened_at
            if elapsed < self._config.circuit_breaker_cooldown_s:
                return self._fallback_decision(
                    request,
                    building,
                    kind="circuit_open",
                    reason=(
                        f"Circuit open ({self.telemetry.consecutive_failures} consecutive errors); "
                        f"retrying after cooldown"
                    ),
                )

        timeout_s = self._config.timeout_ms / 1000.0
        try:
            payload = encode_allocation_bytes(request, building)
            t0 = self._clock()
            raw_reply = self._transport.request_allocation(payload, timeout_s=timeout_s)
            rtt_ms = max(0.0, (self._clock() - t0) * 1000.0)
            decision, meta = decode_allocation_response(
                raw_reply,
                elevator_count=len(building.elevators),
                expected_request_id=request.id,
            )
        except HardwareTimeoutError as exc:
            if not self._config.fallback_on_error:
                raise AlgorithmTimeoutError(str(exc)) from exc
            return self._fallback_decision(request, building, kind="timeout", reason=str(exc))
        except HardwareProtocolError as exc:
            if not self._config.fallback_on_error:
                raise AlgorithmExecutionError(str(exc)) from exc
            return self._fallback_decision(request, building, kind="protocol", reason=str(exc))
        except (HardwareError, TimeoutError, OSError) as exc:
            if not self._config.fallback_on_error:
                if isinstance(exc, TimeoutError):
                    raise AlgorithmTimeoutError(str(exc)) from exc
                raise AlgorithmExecutionError(str(exc)) from exc
            kind = "timeout" if isinstance(exc, TimeoutError) else "transport"
            return self._fallback_decision(request, building, kind=kind, reason=str(exc))

        self.telemetry.connected = True
        self._circuit_opened_at = None
        self.telemetry.record_hit(
            rtt_ms,
            algo=meta.get("algo"),
            device_us=meta.get("device_us"),
            heap_free=meta.get("heap_free"),
        )
        return decision

    def health_check(self) -> dict[str, Any]:
        """Probe remote ESP32 node health endpoint / BLE ping."""
        timeout_s = max(0.5, self._config.timeout_ms / 1000.0)
        res = self._transport.health_check(timeout_s=timeout_s)
        self.telemetry.connected = True
        return res

    def get_telemetry(self) -> dict[str, Any]:
        """Return a JSON-serializable telemetry snapshot."""
        return self.telemetry.to_dict()

    def close(self) -> None:
        """Close transport connection and release resources."""
        try:
            self._transport.close()
        finally:
            self.telemetry.connected = False


def _build_transport(config: ESP32HardwareConfig) -> HardwareTransport:
    if config.transport == "wifi_http":
        return WifiHttpTransport(config)
    if config.transport == "ble_uart":
        return BleUartTransport(config)
    raise ValueError(f"Unsupported ESP32 transport mode: {config.transport!r}")


def create_esp32_allocator(
    config: ESP32HardwareConfig | None = None,
    *,
    transport: HardwareTransport | None = None,
) -> ESP32Allocator:
    """Factory helper constructing a configured ``ESP32Allocator`` instance."""
    return ESP32Allocator(config=config, transport=transport)
