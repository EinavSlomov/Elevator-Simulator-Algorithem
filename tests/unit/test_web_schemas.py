import pytest
from pydantic import ValidationError

from elevator_sim.web.schemas import (
    AllocatorInfo,
    AllocatorListResponse,
    BenchmarkRunRequest,
    BenchmarkRunResponse,
    GenerateRequestsResponse,
    KioskAssignmentPayload,
    KioskCallRequest,
    SelectAllocatorRequest,
    WsCommandMessage,
)


def test_rest_schemas_validate_and_forbid_extra_fields() -> None:
    gen = GenerateRequestsResponse(
        config_hash="abc123",
        request_count=44,
        summary={"profile": "stress_wave"},
        preview_requests=[{"id": 1, "src": 0, "target": 5}],
    )
    assert gen.request_count == 44

    info = AllocatorInfo(
        id="smart_dd",
        name="SmartDestinationDispatchAllocator",
        version="1.0",
        source="builtin",
    )
    lst = AllocatorListResponse(active_allocator_id="smart_dd", allocators=[info])
    assert lst.allocators[0].source == "builtin"

    sel = SelectAllocatorRequest(allocator_id="  smart_dd  ")
    assert sel.allocator_id == "smart_dd"

    with pytest.raises(ValidationError):
        SelectAllocatorRequest(allocator_id="   ")

    with pytest.raises(ValidationError):
        SelectAllocatorRequest(allocator_id="smart_dd", extra_field=1)  # type: ignore[call-arg]

    bench_default = BenchmarkRunRequest()
    assert bench_default.allocator_ids is None
    with pytest.raises(ValidationError):
        BenchmarkRunRequest(allocator_ids=[])

    bench_res = BenchmarkRunResponse(
        config_hash="abc123",
        request_count=10,
        results=[{"algorithm_name": "SmartDestinationDispatchAllocator"}],
    )
    assert len(bench_res.results) == 1


def test_kiosk_and_ws_command_validation_rules() -> None:
    kiosk = KioskCallRequest(src=0, target=12, passenger_count=2)
    assert kiosk.passenger_count == 2

    with pytest.raises(ValidationError):
        KioskCallRequest(src=5, target=5)
    with pytest.raises(ValidationError):
        KioskCallRequest(src=True, target=5)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        KioskCallRequest(src=0, target=5, passenger_count=0)

    assign = KioskAssignmentPayload(
        request_id=7,
        assigned_elevator_id=2,
        src=0,
        target=12,
        passenger_count=2,
    )
    assert assign.type == "kiosk_assignment"

    assert WsCommandMessage(cmd="play").cmd == "play"
    assert WsCommandMessage(cmd="set_speed", speed=10.0).speed == 10.0
    assert WsCommandMessage(cmd="kiosk_call", src=0, target=8, passenger_count=3).src == 0

    for bad_ws in (
        {"cmd": "set_speed"},
        {"cmd": "set_speed", "speed": 0.1},
        {"cmd": "set_speed", "speed": 100.0},
        {"cmd": "set_speed", "speed": float("nan")},
        {"cmd": "kiosk_call", "src": 0},
        {"cmd": "kiosk_call", "src": 4, "target": 4},
        {"cmd": "kiosk_call", "src": 0, "target": 4, "passenger_count": 0},
        {"cmd": "unknown_cmd"},
        {"cmd": "play", "unknown_extra": True},
    ):
        with pytest.raises(ValidationError):
            WsCommandMessage.model_validate(bad_ws)
