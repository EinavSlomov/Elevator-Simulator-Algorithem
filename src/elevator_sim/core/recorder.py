"""Simulation telemetry recorder, benchmark metrics aggregator, and Ex3 Item 10 CSV exporter."""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from elevator_sim.core.building import Building
from elevator_sim.core.models import (
    CallEvent,
    CallEventType,
    CallRequest,
    CallState,
    StopEvent,
)

ITEM10_CSV_HEADER = [
    "event_type",
    "time_s",
    "request_id",
    "src",
    "target",
    "passenger_count",
    "elevator_id",
    "stop_floor",
    "boarded",
    "alighted",
    "dwell_s",
]


def _percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Compute linear-interpolated percentile from pre-sorted values."""
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_values[0])
    pos = (pct / 100.0) * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    frac = pos - lo
    return float(sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo]))


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    """Immutable aggregate performance metrics for one simulation or benchmark run."""

    algorithm_name: str
    algorithm_version: str
    config_hash: str
    random_seed: int
    total_requests: int
    completed_requests: int
    unserved_requests: int
    avg_wait_time_s: float
    p50_wait_time_s: float
    p95_wait_time_s: float
    max_wait_time_s: float
    avg_ride_time_s: float
    p95_ride_time_s: float
    max_ride_time_s: float
    avg_total_time_s: float
    p95_total_time_s: float
    max_total_time_s: float
    throughput_req_per_min: float
    total_distance_m: float
    total_stops: int
    total_door_reopens: int
    capacity_overflow_count: int
    compute_time_ms: float
    warnings_count: int
    in_flight_requests: int = 0
    unserved_boarded_count: int = 0
    empty_distance_m: float = 0.0
    empty_stops: int = 0
    hardware_telemetry: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert benchmark metrics into a JSON-serializable dictionary."""
        return asdict(self)


class SimulationRecorder:
    """Collects call/stop events, warnings, and produces Item 10 logs and metrics."""

    def __init__(self, *, record_boarding_events: bool = True) -> None:
        self.record_boarding_events: bool = record_boarding_events
        self.call_events: list[CallEvent] = []
        self.stop_events: list[StopEvent] = []
        self.warnings: list[str] = []

    def reset(self) -> None:
        """Clear all recorded events and warnings."""
        self.call_events.clear()
        self.stop_events.clear()
        self.warnings.clear()

    def record_call_event(self, event: CallEvent) -> None:
        """Record a call lifecycle event (CALL, and optionally BOARD/ALIGHT)."""
        if not self.record_boarding_events and event.event_type is not CallEventType.CALL:
            return
        self.call_events.append(event)

    def record_stop_event(self, event: StopEvent) -> None:
        """Record an elevator stop-completion event."""
        self.stop_events.append(event)

    def record_warning(self, message: str) -> None:
        """Record a structured warning emitted during simulation."""
        self.warnings.append(message)

    def build_result(
        self,
        building: Building,
        requests: Sequence[CallRequest],
        algorithm_name: str,
        algorithm_version: str,
        sim_duration_s: float,
        compute_time_ms: float,
        hardware_telemetry: dict[str, Any] | None = None,
    ) -> BenchmarkResult:
        """Compute aggregate wait/ride/total metrics and fleet telemetry."""
        completed = [req for req in requests if req.state is CallState.COMPLETED]
        unserved = [req for req in requests if req.state is CallState.UNSERVED]
        in_flight_count = len(requests) - len(completed) - len(unserved)
        unserved_boarded = sum(1 for req in unserved if req.pickup_time is not None)

        wait_times = sorted(
            req.wait_time for req in completed if req.wait_time is not None
        )
        ride_times = sorted(
            req.ride_time for req in completed if req.ride_time is not None
        )
        total_times = sorted(
            req.total_time for req in completed if req.total_time is not None
        )

        avg_wait = sum(wait_times) / len(wait_times) if wait_times else 0.0
        avg_ride = sum(ride_times) / len(ride_times) if ride_times else 0.0
        avg_total = sum(total_times) / len(total_times) if total_times else 0.0
        throughput = (
            (len(completed) / (sim_duration_s / 60.0)) if sim_duration_s > 0.0 else 0.0
        )

        return BenchmarkResult(
            algorithm_name=algorithm_name,
            algorithm_version=algorithm_version,
            config_hash=building.config.config_hash(),
            random_seed=building.config.simulation.random_seed,
            total_requests=len(requests),
            completed_requests=len(completed),
            unserved_requests=len(unserved),
            avg_wait_time_s=avg_wait,
            p50_wait_time_s=_percentile(wait_times, 50.0),
            p95_wait_time_s=_percentile(wait_times, 95.0),
            max_wait_time_s=wait_times[-1] if wait_times else 0.0,
            avg_ride_time_s=avg_ride,
            p95_ride_time_s=_percentile(ride_times, 95.0),
            max_ride_time_s=ride_times[-1] if ride_times else 0.0,
            avg_total_time_s=avg_total,
            p95_total_time_s=_percentile(total_times, 95.0),
            max_total_time_s=total_times[-1] if total_times else 0.0,
            throughput_req_per_min=throughput,
            total_distance_m=sum(e.total_distance_m for e in building.elevators),
            total_stops=sum(e.total_stops for e in building.elevators),
            total_door_reopens=sum(e.total_door_reopens for e in building.elevators),
            capacity_overflow_count=sum(e.capacity_overflow_count for e in building.elevators),
            compute_time_ms=compute_time_ms,
            warnings_count=len(self.warnings),
            in_flight_requests=in_flight_count,
            unserved_boarded_count=unserved_boarded,
            empty_distance_m=sum(e.empty_distance_m for e in building.elevators),
            empty_stops=sum(e.empty_stops for e in building.elevators),
            hardware_telemetry=hardware_telemetry,
        )

    def to_item10_csv_string(self) -> str:
        """Render chronological CALL and STOP events in Ex3 Item 10 CSV format."""
        timeline: list[tuple[float, int, int, list[str]]] = []

        for ev in self.call_events:
            if ev.event_type is not CallEventType.CALL:
                continue
            row = [
                "CALL",
                f"{ev.time_s:.2f}",
                str(ev.request_id),
                str(ev.src),
                str(ev.target),
                str(ev.passenger_count),
                str(ev.elevator_id),
                "",
                "",
                "",
                "",
            ]
            timeline.append((ev.time_s, 0, ev.request_id, row))

        for ev in self.stop_events:
            row = [
                "STOP",
                f"{ev.time_s:.2f}",
                "",
                "",
                "",
                "",
                str(ev.elevator_id),
                str(ev.stop_floor),
                str(ev.boarded),
                str(ev.alighted),
                f"{ev.dwell_s:.2f}",
            ]
            timeline.append((ev.time_s, 1, ev.elevator_id, row))

        timeline.sort(key=lambda item: (item[0], item[1], item[2]))

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(ITEM10_CSV_HEADER)
        for _, _, _, row in timeline:
            writer.writerow(row)
        return buf.getvalue()

    def export_item10_csv(self, path: str | Path) -> None:
        """Write the Item 10 chronological CSV log to a UTF-8 file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_item10_csv_string(), encoding="utf-8", newline="\n")
