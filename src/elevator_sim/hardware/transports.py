"""Hardware transport protocol, telemetry tracker, and WiFi HTTP transport."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import (
    HardwareProtocolError,
    HardwareTimeoutError,
    HardwareTransportError,
)

__all__ = [
    "HardwareTelemetry",
    "HardwareTransport",
    "WifiHttpTransport",
]


def _percentile_sorted(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_vals[lo]
    frac = rank - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


@dataclass(slots=True)
class HardwareTelemetry:
    """Mutable round-trip latency, fallback, and circuit-breaker telemetry."""

    transport_mode: str = "wifi_http"
    connected: bool = False
    total_calls: int = 0
    hardware_hits: int = 0
    fallback_count: int = 0
    timeout_count: int = 0
    protocol_error_count: int = 0
    transport_error_count: int = 0
    circuit_open_skips: int = 0
    consecutive_failures: int = 0
    circuit_open: bool = False
    last_rtt_ms: float | None = None
    last_error: str | None = None
    last_device_algo: str | None = None
    last_device_us: float | None = None
    last_heap_free: int | None = None
    min_heap_free: int | None = None
    rtt_samples_ms: list[float] = field(default_factory=list)

    def reset(self) -> None:
        """Clear counters and RTT samples while preserving transport mode."""
        self.total_calls = 0
        self.hardware_hits = 0
        self.fallback_count = 0
        self.timeout_count = 0
        self.protocol_error_count = 0
        self.transport_error_count = 0
        self.circuit_open_skips = 0
        self.consecutive_failures = 0
        self.circuit_open = False
        self.last_rtt_ms = None
        self.last_error = None
        self.last_device_algo = None
        self.last_device_us = None
        self.last_heap_free = None
        self.min_heap_free = None
        self.rtt_samples_ms.clear()

    def record_hit(
        self,
        rtt_ms: float,
        *,
        algo: str | None = None,
        device_us: float | None = None,
        heap_free: int | None = None,
    ) -> None:
        """Record a successful hardware decision and reset failure streak."""
        self.total_calls += 1
        self.hardware_hits += 1
        self.consecutive_failures = 0
        self.circuit_open = False
        self.last_rtt_ms = round(rtt_ms, 3)
        self.rtt_samples_ms.append(rtt_ms)
        if algo is not None:
            self.last_device_algo = algo
        if device_us is not None:
            self.last_device_us = device_us
        if heap_free is not None:
            self.last_heap_free = heap_free
            if self.min_heap_free is None or heap_free < self.min_heap_free:
                self.min_heap_free = heap_free

    def record_fallback(self, kind: str, reason: str) -> None:
        """Record a hardware fallback event by failure category."""
        self.total_calls += 1
        self.fallback_count += 1
        self.last_error = reason
        if kind == "circuit_open":
            self.circuit_open_skips += 1
            return
        self.consecutive_failures += 1
        if kind == "timeout":
            self.timeout_count += 1
        elif kind == "protocol":
            self.protocol_error_count += 1
        else:
            self.transport_error_count += 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize telemetry counters and RTT statistics into JSON-safe dict."""
        ordered = sorted(self.rtt_samples_ms)
        mean_rtt = sum(ordered) / len(ordered) if ordered else 0.0
        p95_rtt = _percentile_sorted(ordered, 95.0)
        max_rtt = ordered[-1] if ordered else 0.0
        return {
            "transport_mode": self.transport_mode,
            "connected": self.connected,
            "total_calls": self.total_calls,
            "hardware_hits": self.hardware_hits,
            "fallback_count": self.fallback_count,
            "timeout_count": self.timeout_count,
            "protocol_error_count": self.protocol_error_count,
            "transport_error_count": self.transport_error_count,
            "circuit_open_skips": self.circuit_open_skips,
            "consecutive_failures": self.consecutive_failures,
            "circuit_open": self.circuit_open,
            "mean_rtt_ms": round(mean_rtt, 3),
            "p95_rtt_ms": round(p95_rtt, 3),
            "max_rtt_ms": round(max_rtt, 3),
            "last_rtt_ms": self.last_rtt_ms,
            "last_error": self.last_error,
            "last_device_algo": self.last_device_algo,
            "last_device_us": self.last_device_us,
            "last_heap_free": self.last_heap_free,
            "min_heap_free": self.min_heap_free,
        }


class HardwareTransport(Protocol):
    """Transport abstraction for synchronous PC-to-ESP32 communication."""

    transport_name: str

    def connect(self) -> None:
        """Initialize connection / socket resources."""

    def close(self) -> None:
        """Release underlying connection or background worker resources."""

    def health_check(self, timeout_s: float) -> dict[str, Any]:
        """Probe the remote hardware node and return parsed status JSON."""

    def request_allocation(self, payload_bytes: bytes, timeout_s: float) -> bytes:
        """Send encoded allocation JSON bytes and return raw JSON response bytes."""


class WifiHttpTransport:
    """Persistent HTTP keep-alive client communicating with an ESP32 WiFi node."""

    transport_name: str = "wifi_http"

    def __init__(
        self,
        config: ESP32HardwareConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._config = config
        self._base_url = f"http://{config.host}:{config.port}"
        self._owns_client = http_client is None
        self._client = http_client

    def connect(self) -> None:
        """Create the persistent HTTP client if not already initialized."""
        if self._client is None:
            self._client = httpx.Client(
                base_url=self._base_url,
                headers={"Content-Type": "application/json"},
            )

    def close(self) -> None:
        """Close owned HTTP client resources."""
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _ensure_client(self) -> httpx.Client:
        if self._client is None:
            self.connect()
        assert self._client is not None
        return self._client

    def health_check(self, timeout_s: float) -> dict[str, Any]:
        """Execute ``GET /health`` and return parsed JSON object."""
        client = self._ensure_client()
        try:
            resp = client.get(self._config.health_path, timeout=timeout_s)
        except httpx.TimeoutException as exc:
            raise HardwareTimeoutError(
                f"ESP32 HTTP health probe timed out after {timeout_s:.3f}s: {exc}"
            ) from exc
        except httpx.HTTPError as exc:
            raise HardwareTransportError(f"ESP32 HTTP health probe failed: {exc}") from exc

        if resp.status_code != 200:
            raise HardwareTransportError(
                f"ESP32 HTTP health probe returned status {resp.status_code}"
            )
        try:
            parsed = resp.json()
        except ValueError as exc:
            raise HardwareProtocolError(f"Invalid JSON from ESP32 /health: {exc}") from exc
        if not isinstance(parsed, dict):
            raise HardwareProtocolError("ESP32 /health response must be a JSON object")
        return parsed

    def request_allocation(self, payload_bytes: bytes, timeout_s: float) -> bytes:
        """Execute ``POST /allocate`` with compact JSON bytes and return raw body."""
        client = self._ensure_client()
        try:
            resp = client.post(
                self._config.allocate_path,
                content=payload_bytes,
                headers={"Content-Type": "application/json"},
                timeout=timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise HardwareTimeoutError(
                f"ESP32 HTTP /allocate timed out after {timeout_s:.3f}s: {exc}"
            ) from exc
        except httpx.HTTPError as exc:
            raise HardwareTransportError(f"ESP32 HTTP /allocate failed: {exc}") from exc

        if resp.status_code != 200:
            raise HardwareTransportError(
                f"ESP32 HTTP /allocate returned status {resp.status_code}"
            )
        return bytes(resp.content)


def _decode_json_dict(raw: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HardwareProtocolError(f"Invalid JSON frame from ESP32: {exc}") from exc
    if not isinstance(parsed, dict):
        raise HardwareProtocolError("Expected JSON object frame from ESP32")
    return parsed
