import csv
import json
from pathlib import Path

import pytest

from elevator_sim.core.building import Building
from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import (
    CallEvent,
    CallEventType,
    CallRequest,
    CallState,
    StopEvent,
)


def test_item10_csv_format_chronological_call_and_stop_rows() -> None:
    from elevator_sim.core.recorder import SimulationRecorder

    recorder = SimulationRecorder()
    # Add events intentionally out of chronological order + an internal BOARD event
    recorder.record_stop_event(
        StopEvent(time_s=1.95, elevator_id=2, stop_floor=0, boarded=3, alighted=0, dwell_s=4.2)
    )
    recorder.record_call_event(
        CallEvent(
            event_type=CallEventType.CALL,
            time_s=1.20,
            request_id=2,
            elevator_id=2,
            src=0,
            target=9,
            passenger_count=2,
        )
    )
    recorder.record_call_event(
        CallEvent(
            event_type=CallEventType.BOARD,
            time_s=1.50,
            request_id=1,
            elevator_id=2,
            src=0,
            target=11,
            passenger_count=1,
        )
    )
    recorder.record_call_event(
        CallEvent(
            event_type=CallEventType.CALL,
            time_s=0.45,
            request_id=1,
            elevator_id=2,
            src=0,
            target=11,
            passenger_count=1,
        )
    )

    csv_text = recorder.to_item10_csv_string()
    lines = csv_text.strip().splitlines()
    expected_header = (
        "event_type,time_s,request_id,src,target,passenger_count,"
        "elevator_id,stop_floor,boarded,alighted,dwell_s"
    )
    assert lines == [
        expected_header,
        "CALL,0.45,1,0,11,1,2,,,,",
        "CALL,1.20,2,0,9,2,2,,,,",
        "STOP,1.95,,,,,2,0,3,0,4.20",
    ]


def test_item10_csv_utf8_file_export_and_reset(tmp_path: Path) -> None:
    from elevator_sim.core.recorder import SimulationRecorder

    recorder = SimulationRecorder()
    recorder.record_call_event(
        CallEvent(
            event_type=CallEventType.CALL,
            time_s=0.0,
            request_id=1,
            elevator_id=0,
            src=0,
            target=5,
            passenger_count=1,
        )
    )
    recorder.record_warning("sample warning")

    out_path = tmp_path / "לוג_תוצאות.csv"
    recorder.export_item10_csv(out_path)
    with out_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 1
    assert rows[0]["event_type"] == "CALL"
    assert rows[0]["request_id"] == "1"
    assert rows[0]["elevator_id"] == "0"

    recorder.reset()
    assert recorder.call_events == []
    assert recorder.stop_events == []
    assert recorder.warnings == []
    assert len(recorder.to_item10_csv_string().strip().splitlines()) == 1


def test_benchmark_result_metrics_and_percentiles() -> None:
    from elevator_sim.core.recorder import SimulationRecorder

    cfg = SimulationConfig()
    bldg = Building(cfg)
    bldg.elevators[0].total_distance_m = 40.0
    bldg.elevators[0].total_stops = 3
    bldg.elevators[0].total_door_reopens = 1
    bldg.elevators[1].total_distance_m = 25.0
    bldg.elevators[1].total_stops = 2
    bldg.elevators[1].capacity_overflow_count = 2

    # Completed wait times: [2.0, 4.0, 6.0, 8.0, 10.0] -> avg=6.0, p50=6.0, p95=9.6, max=10.0
    # Completed ride times: [10.0, 10.0, 10.0, 10.0, 10.0] -> avg=10.0
    # Completed total times: [12.0, 14.0, 16.0, 18.0, 20.0] -> avg=16.0, p95=19.6, max=20.0
    requests = [
        CallRequest(
            id=i + 1,
            call_time=0.0,
            src=0,
            target=5,
            assigned_elevator_id=0,
            assignment_time=0.0,
            pickup_time=2.0 * (i + 1),
            dropoff_time=2.0 * (i + 1) + 10.0,
            state=CallState.COMPLETED,
        )
        for i in range(5)
    ]
    requests.append(
        CallRequest(
            id=6,
            call_time=1.0,
            src=1,
            target=8,
            assigned_elevator_id=1,
            assignment_time=1.0,
            state=CallState.UNSERVED,
        )
    )

    recorder = SimulationRecorder()
    recorder.record_warning("override fallback")
    result = recorder.build_result(
        building=bldg,
        requests=requests,
        algorithm_name="DummyAlgo",
        algorithm_version="1.2",
        sim_duration_s=30.0,
        compute_time_ms=12.5,
    )

    assert result.algorithm_name == "DummyAlgo"
    assert result.algorithm_version == "1.2"
    assert result.config_hash == cfg.config_hash()
    assert result.random_seed == cfg.simulation.random_seed
    assert result.total_requests == 6
    assert result.completed_requests == 5
    assert result.unserved_requests == 1
    assert result.avg_wait_time_s == pytest.approx(6.0)
    assert result.p50_wait_time_s == pytest.approx(6.0)
    assert result.p95_wait_time_s == pytest.approx(9.6)
    assert result.max_wait_time_s == pytest.approx(10.0)
    assert result.avg_ride_time_s == pytest.approx(10.0)
    assert result.p95_ride_time_s == pytest.approx(10.0)
    assert result.max_ride_time_s == pytest.approx(10.0)
    assert result.avg_total_time_s == pytest.approx(16.0)
    assert result.p95_total_time_s == pytest.approx(19.6)
    assert result.max_total_time_s == pytest.approx(20.0)
    assert result.throughput_req_per_min == pytest.approx(10.0)
    assert result.total_distance_m == pytest.approx(65.0)
    assert result.total_stops == 5
    assert result.total_door_reopens == 1
    assert result.capacity_overflow_count == 2
    assert result.compute_time_ms == pytest.approx(12.5)
    assert result.warnings_count == 1

    serialized = json.dumps(result.to_dict())
    assert '"DummyAlgo"' in serialized


def test_benchmark_result_handles_empty_requests_safely() -> None:
    from elevator_sim.core.recorder import SimulationRecorder

    bldg = Building(SimulationConfig())
    recorder = SimulationRecorder()

    empty_res = recorder.build_result(
        building=bldg,
        requests=[],
        algorithm_name="Empty",
        algorithm_version="1.0",
        sim_duration_s=0.0,
        compute_time_ms=0.1,
    )
    assert empty_res.total_requests == 0
    assert empty_res.completed_requests == 0
    assert empty_res.avg_wait_time_s == 0.0
    assert empty_res.p95_ride_time_s == 0.0
    assert empty_res.max_ride_time_s == 0.0
    assert empty_res.p95_total_time_s == 0.0
    assert empty_res.throughput_req_per_min == 0.0


def test_ride_time_percentiles_and_lf_csv_export(tmp_path: Path) -> None:
    from elevator_sim.core.recorder import SimulationRecorder

    bldg = Building(SimulationConfig())
    requests = [
        CallRequest(
            id=i + 1,
            call_time=0.0,
            src=0,
            target=5,
            assigned_elevator_id=0,
            assignment_time=0.0,
            pickup_time=1.0,
            dropoff_time=1.0 + 2.0 * (i + 1),
            state=CallState.COMPLETED,
        )
        for i in range(5)
    ]
    recorder = SimulationRecorder()
    recorder.record_call_event(
        CallEvent(
            event_type=CallEventType.CALL,
            time_s=0.0,
            request_id=1,
            elevator_id=0,
            src=0,
            target=5,
            passenger_count=1,
        )
    )
    res = recorder.build_result(
        building=bldg,
        requests=requests,
        algorithm_name="RideStats",
        algorithm_version="1.0",
        sim_duration_s=20.0,
        compute_time_ms=1.0,
    )
    # Ride times: [2.0, 4.0, 6.0, 8.0, 10.0] -> avg=6.0, p95=9.6, max=10.0
    assert res.avg_ride_time_s == pytest.approx(6.0)
    assert res.p95_ride_time_s == pytest.approx(9.6)
    assert res.max_ride_time_s == pytest.approx(10.0)

    out_path = tmp_path / "lf_check.csv"
    recorder.export_item10_csv(out_path)
    raw = out_path.read_bytes()
    assert b"\r\n" not in raw
    assert b"\n" in raw
