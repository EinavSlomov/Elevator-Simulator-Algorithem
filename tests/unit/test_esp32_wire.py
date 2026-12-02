import json

import pytest
from pydantic import ValidationError

from elevator_sim.allocators import AllocatorError
from elevator_sim.core import AllocationDecision
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)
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


def test_hardware_error_hierarchy_inherits_from_allocator_error() -> None:
    assert issubclass(HardwareError, AllocatorError)
    assert issubclass(HardwareTransportError, HardwareError)
    assert issubclass(HardwareProtocolError, HardwareError)
    assert issubclass(HardwareDependencyError, HardwareError)


def test_esp32_hardware_config_defaults_and_strict_validation() -> None:
    cfg = ESP32HardwareConfig()
    assert cfg.transport == "wifi_http"
    assert cfg.host == "192.168.4.1"
    assert cfg.port == 80
    assert cfg.ble_device_name == "ElevatorESP32"
    assert cfg.ble_address is None
    assert cfg.ble_chunk_bytes == 180
    assert cfg.timeout_ms == 250.0
    assert cfg.fallback_on_error is True
    assert cfg.connect_on_start is True
    assert cfg.circuit_breaker_threshold == 5
    assert cfg.circuit_breaker_cooldown_s == 5.0
    assert cfg.health_path == "/health"
    assert cfg.allocate_path == "/allocate"

    with pytest.raises(ValidationError):
        ESP32HardwareConfig(unknown_key=123)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ESP32HardwareConfig(port=0)
    with pytest.raises(ValidationError):
        ESP32HardwareConfig(port=70000)
    with pytest.raises(ValidationError):
        ESP32HardwareConfig(timeout_ms=0.0)
    with pytest.raises(ValidationError):
        ESP32HardwareConfig(ble_chunk_bytes=10)
    with pytest.raises(ValidationError):
        ESP32HardwareConfig(host="")


def _sample_building(elevator_count: int, *, stops_per_elev: int | None = None) -> BuildingSnapshot:
    elevators = tuple(
        ElevatorSnapshot(
            id=idx,
            position_m=float((idx % 12) * 3.5),
            current_floor=idx % 12,
            velocity_mps=1.5 if idx % 2 == 0 else 0.0,
            direction=Direction.UP if idx % 2 == 0 else Direction.IDLE,
            state=ElevatorState.CRUISING if idx % 2 == 0 else ElevatorState.IDLE,
            door_open_ratio=0.0,
            door_timer_s=0.0,
            stop_queue=tuple(
                range(
                    1,
                    1 + (stops_per_elev if stops_per_elev is not None else min(5, idx % 5)),
                )
            ),
            onboard_requests=(),
            assigned_waiting_requests=(),
            passenger_count=idx % 8,
            current_weight_kg=float((idx % 8) * 75.0),
            capacity_passengers=10,
            capacity_kg=800.0,
        )
        for idx in range(elevator_count)
    )
    return BuildingSnapshot(
        current_time_s=42.25,
        min_floor=-2,
        max_floor=20,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=elevators,
        active_waiting_count=5,
        config_summary={},
    )


def _sample_request(req_id: int = 42) -> CallRequestSnapshot:
    return CallRequestSnapshot(
        id=req_id,
        call_time=42.25,
        src=0,
        target=11,
        direction=Direction.UP,
        passenger_count=2,
        weight_kg=150.0,
        assigned_elevator_id=None,
        state=CallState.PENDING,
    )


def test_encode_compact_payload_fits_under_2kb_for_8_and_16_elevators() -> None:
    req = _sample_request()
    bldg_8 = _sample_building(8)
    raw_8 = encode_allocation_bytes(req, bldg_8)
    assert len(raw_8) < 1500
    parsed = json.loads(raw_8.decode("utf-8"))
    assert parsed["v"] == WIRE_SCHEMA_VERSION
    assert parsed["req"] == {
        "id": 42,
        "t": 42.25,
        "src": 0,
        "tgt": 11,
        "pax": 2,
        "wt": 150.0,
    }
    assert parsed["bldg"]["min_f"] == -2
    assert parsed["bldg"]["max_f"] == 20
    assert len(parsed["bldg"]["elevs"]) == 8
    first_elev = parsed["bldg"]["elevs"][0]
    assert set(first_elev) == {
        "id",
        "fl",
        "dir",
        "st",
        "vel",
        "pax",
        "cap",
        "wt",
        "cap_w",
        "max_w",
        "stops",
    }

    bldg_16 = _sample_building(16, stops_per_elev=16)
    raw_16 = encode_allocation_bytes(req, bldg_16)
    assert len(raw_16) < MAX_WIRE_PAYLOAD_BYTES
    assert encode_allocation_dict(req, bldg_16)["bldg"]["t"] == 42.25


def test_encode_raises_protocol_error_when_exceeding_max_bytes() -> None:
    with pytest.raises(HardwareProtocolError):
        encode_allocation_bytes(_sample_request(), _sample_building(8), max_bytes=64)


def test_decode_valid_response_with_and_without_override_and_metadata() -> None:
    dec, meta = decode_allocation_response(
        b'{"req_id": 42, "elevator_id": 2, "stop_queue_override": [5, 9], '
        b'"algo": "esp32_smart_dd", "device_us": 310}',
        elevator_count=4,
        expected_request_id=42,
    )
    assert dec == AllocationDecision(elevator_id=2, stop_queue_override=(5, 9))
    assert meta == {"algo": "esp32_smart_dd", "device_us": 310.0}

    dec_min, meta_min = decode_allocation_response(
        {"elevator_id": 0, "stop_queue_override": None},
        elevator_count=4,
    )
    assert dec_min == AllocationDecision(elevator_id=0, stop_queue_override=None)
    assert meta_min == {"algo": None, "device_us": None}


@pytest.mark.parametrize(
    "bad_raw",
    [
        b"{bad json",
        b"[]",
        {"stop_queue_override": None},
        {"elevator_id": True},
        {"elevator_id": 1.0},
        {"elevator_id": -1},
        {"elevator_id": 4},
        {"elevator_id": 1, "stop_queue_override": [1, "bad"]},
        {"elevator_id": 1, "stop_queue_override": [True]},
        {"req_id": 99, "elevator_id": 0},
    ],
)
def test_decode_rejects_malformed_boolean_float_out_of_range_and_mismatched_req_id(
    bad_raw: bytes | dict[str, object],
) -> None:
    with pytest.raises(HardwareProtocolError):
        decode_allocation_response(
            bad_raw,  # type: ignore[arg-type]
            elevator_count=4,
            expected_request_id=42,
        )

