"""Regression tests for Phase 2 core infrastructure, physics, and ESP32 telemetry fixes."""

from __future__ import annotations

import math

import pytest

from elevator_sim.allocators import Allocator
from elevator_sim.core import (
    AllocationDecision,
    Building,
    BuildingConfig,
    CallEvent,
    CallEventType,
    CallRequest,
    CallState,
    Direction,
    DoorsConfig,
    Elevator,
    ElevatorsConfig,
    ElevatorState,
    SimulationConfig,
    SimulationEngine,
    SimulationRecorder,
    SimulationSettings,
    TrafficConfig,
    validate_stop_queue_override,
)
from elevator_sim.hardware import ESP32Allocator, ESP32HardwareConfig, decode_allocation_response


def _base_config(
    *, drain_timeout_s: float = 600.0, capacity_passengers: int = 2
) -> SimulationConfig:
    return SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0),
        elevators=ElevatorsConfig(
            count=1,
            capacity_passengers=capacity_passengers,
            capacity_kg=800.0,
            max_speed_mps=2.5,
            acceleration_mps2=1.0,
        ),
        doors=DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5, max_door_reopens=1),
        simulation=SimulationSettings(dt_s=0.05, random_seed=42, drain_timeout_s=drain_timeout_s),
        traffic=TrafficConfig(max_group_size=2, avg_passenger_weight_kg=75.0),
    )


class _DummyFixedAllocator(Allocator):
    name = "DummyFixed"
    version = "1.0"

    def allocate(self, request, building) -> int:
        return 0


def test_c1_override_rejects_current_floor_re_stop_when_full_at_open_door() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(count=1, capacity_passengers=2, capacity_kg=800.0)
    elev = Elevator(0, 0, elev_cfg, bldg_cfg)
    elev.state = ElevatorState.BOARDING
    elev.onboard.append(
        CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=2, weight_kg=150.0)
    )
    overflow_req = CallRequest(
        id=2, call_time=0.1, src=0, target=3, passenger_count=1, weight_kg=75.0
    )

    ok_bad, _ = validate_stop_queue_override(
        elevator=elev,
        new_request=overflow_req,
        override=(0, 5, 3),
        min_floor=0,
        max_floor=10,
    )
    assert not ok_bad

    ok_good, reason = validate_stop_queue_override(
        elevator=elev,
        new_request=overflow_req,
        override=(5, 0, 3),
        min_floor=0,
        max_floor=10,
    )
    assert ok_good, reason


def test_c2_high_speed_overshoot_decelerates_instead_of_snapping() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(
        count=1, capacity_passengers=4, capacity_kg=800.0, max_speed_mps=2.5, acceleration_mps2=1.0
    )
    doors_cfg = DoorsConfig(open_time_s=0.5, close_time_s=0.5, min_dwell_s=0.5)
    elev = Elevator(0, 0, elev_cfg, bldg_cfg, doors_cfg=doors_cfg)

    # Cruising fast past floor 1 (3.5m) placed just 0.05m ahead: must overshoot & reverse, not snap.
    elev.state = ElevatorState.CRUISING
    elev.direction = Direction.UP
    elev.velocity_mps = 2.5
    elev.position_m = 3.45
    elev.set_stop_queue([1])

    elev.step(0.05, 0.0, doors_cfg)
    assert elev.state is not ElevatorState.DOORS_OPENING
    assert elev.position_m > 3.5

    # Eventually decelerates, reverses, and arrives cleanly at floor 1.
    t = 0.05
    for _ in range(200):
        elev.step(0.05, t, doors_cfg)
        t = round(t + 0.05, 9)
        if elev.state is ElevatorState.DOORS_OPENING:
            break
    assert elev.state is ElevatorState.DOORS_OPENING
    assert elev.nearest_floor() == 1
    assert elev.velocity_mps == 0.0


def test_c3_resolve_departure_direction_idle_with_down_onboard() -> None:
    bldg_cfg = BuildingConfig(min_floor=0, max_floor=10, floor_height_m=3.5, lobby_floor=0)
    elev_cfg = ElevatorsConfig(count=1, capacity_passengers=4, capacity_kg=800.0)
    elev = Elevator(0, 5, elev_cfg, bldg_cfg)
    elev.direction = Direction.IDLE
    elev.onboard.append(
        CallRequest(id=1, call_time=0.0, src=8, target=2, passenger_count=1, weight_kg=75.0)
    )
    assert elev._resolve_departure_direction(5) is Direction.DOWN


def test_i1_early_dispatch_tolerance_never_negative_wait_time() -> None:
    cfg = _base_config()
    req = CallRequest(
        id=1,
        call_time=0.05 + 5e-13,
        src=0,
        target=2,
        passenger_count=1,
        weight_kg=75.0,
    )
    engine = SimulationEngine(cfg, _DummyFixedAllocator(), [req])
    result = engine.run_headless()
    assert result.completed_requests == 1
    assert engine.all_requests[0].assignment_time >= engine.all_requests[0].call_time
    assert (engine.all_requests[0].wait_time or 0.0) >= 0.0


def test_i3_inject_live_call_after_drain_timeout_raises() -> None:
    class _NeverDeliverAllocator(Allocator):
        name = "Noop"
        version = "1.0"

        def allocate(self, request, building) -> AllocationDecision:
            return AllocationDecision(elevator_id=0, stop_queue_override=(10,))

    cfg = _base_config(drain_timeout_s=1.0)
    req = CallRequest(id=1, call_time=0.0, src=0, target=5, passenger_count=1, weight_kg=75.0)
    engine = SimulationEngine(cfg, _NeverDeliverAllocator(), [req])
    result = engine.run_headless()
    assert engine.is_finished
    assert result.unserved_requests == 1

    with pytest.raises(RuntimeError, match="drain timeout"):
        engine.inject_live_call(0, 3)


def test_i4_and_empty_movements_in_recorder() -> None:
    cfg = _base_config()
    bldg = Building(cfg)
    elev = bldg.get_elevator(0)
    # Move elevator empty from floor 0 to floor 2 (7.0 m), 1 empty stop.
    elev.set_stop_queue([2])
    t = 0.0
    for _ in range(300):
        elev.step(0.05, t, cfg.doors)
        t = round(t + 0.05, 9)
        if elev.state is ElevatorState.DOORS_OPENING:
            break
    assert elev.empty_distance_m == pytest.approx(7.0, abs=0.05)
    assert elev.empty_stops == 1

    rec = SimulationRecorder(record_boarding_events=False)
    rec.record_call_event(
        CallEvent(
            event_type=CallEventType.BOARD,
            time_s=1.0,
            request_id=1,
            elevator_id=0,
            src=0,
            target=2,
            passenger_count=1,
        )
    )
    assert rec.call_events == []  # O2: boarding events skipped when disabled

    in_flight = CallRequest(id=1, call_time=0.0, src=0, target=2, passenger_count=1, weight_kg=75.0)
    boarded_unserved = CallRequest(
        id=2,
        call_time=0.0,
        src=0,
        target=3,
        passenger_count=1,
        weight_kg=75.0,
        assigned_elevator_id=0,
        assignment_time=0.0,
        pickup_time=1.0,
        state=CallState.UNSERVED,
    )
    res = rec.build_result(
        building=bldg,
        requests=[in_flight, boarded_unserved],
        algorithm_name="Test",
        algorithm_version="1.0",
        sim_duration_s=10.0,
        compute_time_ms=1.0,
    )
    assert res.in_flight_requests == 1
    assert res.unserved_boarded_count == 1
    assert res.empty_distance_m == pytest.approx(7.0, abs=0.05)
    assert res.empty_stops == 1


def test_i5_dt_and_floor_height_validation() -> None:
    with pytest.raises(ValueError):
        BuildingConfig(min_floor=0, max_floor=5, floor_height_m=0.5, lobby_floor=0)

    bldg_cfg = BuildingConfig(min_floor=0, max_floor=5, floor_height_m=3.5, lobby_floor=0)
    elev = Elevator(0, 0, ElevatorsConfig(count=1), bldg_cfg)
    doors_cfg = DoorsConfig()
    for bad_dt in (0.0, -0.05, math.nan, math.inf, True):
        with pytest.raises(ValueError):
            elev.step(bad_dt, 0.0, doors_cfg)  # type: ignore[arg-type]


def test_i6_call_request_state_validation() -> None:
    with pytest.raises(ValueError):
        CallRequest(
            id=1,
            call_time=0.0,
            src=0,
            target=2,
            passenger_count=1,
            weight_kg=75.0,
            state="INVALID_STATE",  # type: ignore[arg-type]
        )


def test_esp32_heap_free_backward_compat_and_benchmark_telemetry() -> None:
    # Missing heap_free (older firmware) -> gracefully omitted / None
    _, meta_old = decode_allocation_response(
        b'{"req_id": 1, "elevator_id": 0, "algo": "esp32_smart_dd", "device_us": 120}',
        elevator_count=2,
        expected_request_id=1,
    )
    assert meta_old == {"algo": "esp32_smart_dd", "device_us": 120.0}

    # Invalid heap_free (bool/negative/string) -> ignored without raising
    _, meta_bad = decode_allocation_response(
        b'{"req_id": 1, "elevator_id": 0, "heap_free": true}',
        elevator_count=2,
    )
    assert "heap_free" not in meta_bad

    # Valid heap_free -> parsed and tracked in HardwareTelemetry & BenchmarkResult
    class _FakeTransport:
        transport_name = "wifi_http"

        def connect(self) -> None:
            pass

        def close(self) -> None:
            pass

        def health_check(self, timeout_s: float = 1.0) -> dict[str, object]:
            return {"status": "ok"}

        def request_allocation(self, payload_bytes: bytes, timeout_s: float) -> bytes:
            return (
                b'{"elevator_id": 0, "algo": "esp32_smart_dd", '
                b'"device_us": 95, "heap_free": 210000}'
            )

    hw_cfg = ESP32HardwareConfig(connect_on_start=False)
    alloc = ESP32Allocator(config=hw_cfg, transport=_FakeTransport())
    cfg = _base_config()
    req = CallRequest(id=1, call_time=0.0, src=0, target=2, passenger_count=1, weight_kg=75.0)
    engine = SimulationEngine(cfg, alloc, [req])
    result = engine.run_headless()
    assert result.hardware_telemetry is not None
    assert result.hardware_telemetry["last_heap_free"] == 210000
    assert result.hardware_telemetry["min_heap_free"] == 210000
    assert result.hardware_telemetry["last_device_us"] == 95.0
