"""Compact JSON wire serialization and strict response validation for ESP32."""

from __future__ import annotations

import json
import math
from typing import Any

from elevator_sim.core import AllocationDecision, BuildingSnapshot, CallRequestSnapshot
from elevator_sim.hardware.errors import HardwareProtocolError

WIRE_SCHEMA_VERSION = "1.0"
MAX_WIRE_PAYLOAD_BYTES = 4096
_MAX_ELEVATOR_STOPS_ON_WIRE = 8

__all__ = [
    "MAX_WIRE_PAYLOAD_BYTES",
    "WIRE_SCHEMA_VERSION",
    "decode_allocation_response",
    "encode_allocation_bytes",
    "encode_allocation_dict",
]


def _require_strict_int(value: object, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise HardwareProtocolError(f"{name} must be an int, got {type(value).__name__}")
    return value


def encode_allocation_dict(
    request: CallRequestSnapshot,
    building: BuildingSnapshot,
) -> dict[str, Any]:
    """Encode an allocation snapshot pair into the compact ESP32 JSON dictionary."""
    floor_h = building.floor_height_m if building.floor_height_m > 0.0 else 3.5
    elevs_payload = []
    for elev in building.elevators:
        max_wait_s = max(
            (
                max(0.0, building.current_time_s - r.call_time)
                for r in elev.assigned_waiting_requests
            ),
            default=0.0,
        )
        elevs_payload.append(
            {
                "id": elev.id,
                "fl": round(elev.position_m / floor_h, 2),
                "dir": int(elev.direction),
                "st": str(elev.state),
                "vel": round(elev.velocity_mps, 3),
                "pax": elev.passenger_count,
                "cap": elev.capacity_passengers,
                "wt": round(elev.current_weight_kg, 1),
                "cap_w": round(elev.capacity_kg, 1),
                "max_w": round(max_wait_s, 2),
                "stops": list(elev.stop_queue[:_MAX_ELEVATOR_STOPS_ON_WIRE]),
            }
        )
    return {
        "v": WIRE_SCHEMA_VERSION,
        "req": {
            "id": request.id,
            "t": round(request.call_time, 3),
            "src": request.src,
            "tgt": request.target,
            "pax": request.passenger_count,
            "wt": round(request.weight_kg, 1),
        },
        "bldg": {
            "t": round(building.current_time_s, 3),
            "min_f": building.min_floor,
            "max_f": building.max_floor,
            "fh": round(floor_h, 3),
            "elevs": elevs_payload,
        },
    }


def encode_allocation_bytes(
    request: CallRequestSnapshot,
    building: BuildingSnapshot,
    *,
    max_bytes: int = MAX_WIRE_PAYLOAD_BYTES,
) -> bytes:
    """Serialize compact allocation JSON as UTF-8 bytes and enforce the size budget."""
    payload_dict = encode_allocation_dict(request, building)
    raw = json.dumps(payload_dict, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    if len(raw) > max_bytes:
        raise HardwareProtocolError(
            f"Encoded ESP32 payload size {len(raw)} bytes exceeds limit {max_bytes} bytes"
        )
    return raw


def decode_allocation_response(
    raw: bytes | str | dict[str, Any],
    *,
    elevator_count: int,
    expected_request_id: int | None = None,
) -> tuple[AllocationDecision, dict[str, Any]]:
    """Decode and validate an ESP32 JSON decision and extract optional metadata."""
    if elevator_count <= 0:
        raise HardwareProtocolError(f"Invalid elevator_count={elevator_count}")

    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HardwareProtocolError(f"ESP32 response is not valid UTF-8: {exc}") from exc
    elif isinstance(raw, str):
        text = raw
    elif isinstance(raw, dict):
        data = raw
        text = ""
    else:
        raise HardwareProtocolError(
            f"Unsupported ESP32 response type {type(raw).__name__}"
        )

    if not isinstance(raw, dict):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise HardwareProtocolError(f"Malformed ESP32 JSON response: {exc}") from exc
        if not isinstance(parsed, dict):
            raise HardwareProtocolError(
                f"Expected JSON object from ESP32, got {type(parsed).__name__}"
            )
        data = parsed

    if expected_request_id is not None and "req_id" in data and data["req_id"] is not None:
        resp_req_id = _require_strict_int(data["req_id"], name="req_id")
        if resp_req_id != expected_request_id:
            raise HardwareProtocolError(
                f"Stale/mismatched ESP32 req_id={resp_req_id}; expected {expected_request_id}"
            )

    if "elevator_id" not in data:
        raise HardwareProtocolError("ESP32 response missing required 'elevator_id'")
    elevator_id = _require_strict_int(data["elevator_id"], name="elevator_id")
    if not (0 <= elevator_id < elevator_count):
        raise HardwareProtocolError(
            f"ESP32 elevator_id={elevator_id} outside fleet [0, {elevator_count - 1}]"
        )

    raw_override = data.get("stop_queue_override")
    stop_override: tuple[int, ...] | None
    if raw_override is None:
        stop_override = None
    elif isinstance(raw_override, list):
        stop_override = tuple(
            _require_strict_int(item, name="stop_queue_override item")
            for item in raw_override
        )
    else:
        raise HardwareProtocolError(
            "ESP32 stop_queue_override must be null or a list of integers"
        )

    algo_raw = data.get("algo")
    algo = algo_raw if isinstance(algo_raw, str) and algo_raw.strip() else None

    device_us_raw = data.get("device_us")
    device_us: float | None = None
    if (
        device_us_raw is not None
        and not isinstance(device_us_raw, bool)
        and isinstance(device_us_raw, int | float)
    ):
        val = float(device_us_raw)
        if math.isfinite(val) and val >= 0.0:
            device_us = val

    heap_free_raw = data.get("heap_free")
    heap_free: int | None = None
    if (
        heap_free_raw is not None
        and not isinstance(heap_free_raw, bool)
        and isinstance(heap_free_raw, int)
        and heap_free_raw >= 0
    ):
        heap_free = heap_free_raw

    decision = AllocationDecision(
        elevator_id=elevator_id,
        stop_queue_override=stop_override,
    )
    meta: dict[str, Any] = {"algo": algo, "device_us": device_us}
    if heap_free is not None:
        meta["heap_free"] = heap_free
    return decision, meta
