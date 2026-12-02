import csv
import io

import pytest

from elevator_sim.allocators import get_builtin_allocator
from elevator_sim.core.config import (
    BuildingConfig,
    ElevatorsConfig,
    SimulationConfig,
    SimulationSettings,
    TrafficConfig,
    TrafficDifficulty,
    TrafficProfile,
)
from elevator_sim.core.engine import SimulationEngine
from elevator_sim.core.recorder import ITEM10_CSV_HEADER
from elevator_sim.generator import RequestGenerator


@pytest.mark.parametrize("allocator_slug", ["fcfs", "nearest", "scan", "smart_dd"])
@pytest.mark.parametrize("profile", list(TrafficProfile))
def test_item10_csv_full_conservation_and_chronology_across_profiles_and_allocators(
    allocator_slug: str,
    profile: TrafficProfile,
) -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=-1, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=3, capacity_passengers=8, capacity_kg=700.0),
        simulation=SimulationSettings(dt_s=0.05, random_seed=77, drain_timeout_s=600.0),
        traffic=TrafficConfig(
            profile=profile,
            difficulty=TrafficDifficulty.HEAVY,
            duration_s=45.0,
        ),
    )
    requests = RequestGenerator(cfg).generate()
    engine = SimulationEngine(cfg, get_builtin_allocator(allocator_slug), requests)
    res = engine.run_headless()
    assert res.unserved_requests == 0

    csv_text = engine.recorder.to_item10_csv_string()
    assert "\r" not in csv_text
    reader = csv.reader(io.StringIO(csv_text))
    header = next(reader)
    assert header == ITEM10_CSV_HEADER

    dict_reader = csv.DictReader(io.StringIO(csv_text))
    prev_t = -1.0
    assigned_pax_by_elev = {i: 0 for i in range(cfg.elevators.count)}
    boarded_by_elev = {i: 0 for i in range(cfg.elevators.count)}
    alighted_by_elev = {i: 0 for i in range(cfg.elevators.count)}
    onboard_by_elev = {i: 0 for i in range(cfg.elevators.count)}

    call_ids: list[int] = []
    stop_count = 0

    for row in dict_reader:
        t_val = float(row["time_s"])
        assert t_val >= prev_t - 1e-9
        prev_t = t_val

        elev_id = int(row["elevator_id"])
        assert 0 <= elev_id < cfg.elevators.count

        if row["event_type"] == "CALL":
            req_id = int(row["request_id"])
            src = int(row["src"])
            target = int(row["target"])
            pax = int(row["passenger_count"])

            assert src != target
            assert cfg.building.min_floor <= src <= cfg.building.max_floor
            assert cfg.building.min_floor <= target <= cfg.building.max_floor
            assert pax >= 1
            assert row["stop_floor"] == ""
            assert row["boarded"] == ""
            assert row["alighted"] == ""
            assert row["dwell_s"] == ""

            call_ids.append(req_id)
            assigned_pax_by_elev[elev_id] += pax

        elif row["event_type"] == "STOP":
            stop_floor = int(row["stop_floor"])
            boarded = int(row["boarded"])
            alighted = int(row["alighted"])
            dwell_s = float(row["dwell_s"])

            assert cfg.building.min_floor <= stop_floor <= cfg.building.max_floor
            assert boarded >= 0
            assert alighted >= 0
            assert dwell_s >= 0.0
            assert row["request_id"] == ""
            assert row["src"] == ""
            assert row["target"] == ""
            assert row["passenger_count"] == ""

            onboard_by_elev[elev_id] = onboard_by_elev[elev_id] - alighted + boarded
            assert 0 <= onboard_by_elev[elev_id] <= cfg.elevators.capacity_passengers
            boarded_by_elev[elev_id] += boarded
            alighted_by_elev[elev_id] += alighted
            stop_count += 1
        else:
            pytest.fail(f"Unexpected CSV event_type: {row['event_type']!r}")

    assert len(call_ids) == len(requests)
    assert set(call_ids) == {req.id for req in requests}
    assert stop_count == res.total_stops

    total_expected_pax = sum(req.passenger_count for req in requests)
    assert sum(assigned_pax_by_elev.values()) == total_expected_pax
    assert sum(boarded_by_elev.values()) == total_expected_pax
    assert sum(alighted_by_elev.values()) == total_expected_pax

    for elev_id in range(cfg.elevators.count):
        assert onboard_by_elev[elev_id] == 0
        assert boarded_by_elev[elev_id] == assigned_pax_by_elev[elev_id]
        assert alighted_by_elev[elev_id] == assigned_pax_by_elev[elev_id]
