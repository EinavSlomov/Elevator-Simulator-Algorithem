import csv
import io
from pathlib import Path

import pytest

from elevator_sim.allocators import (
    AlgorithmLoader,
    FCFSAllocator,
    InvalidStopQueueOverrideWarning,
    NearestElevatorAllocator,
    ProtectedAllocator,
    SCANLookAllocator,
    SmartDestinationDispatchAllocator,
    get_builtin_allocator,
)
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
from elevator_sim.core.models import CallRequest, ElevatorState
from elevator_sim.generator import RequestGenerator

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


@pytest.mark.parametrize("allocator_slug", ["fcfs", "nearest", "scan", "smart_dd"])
@pytest.mark.parametrize("profile", list(TrafficProfile))
def test_all_builtins_complete_all_five_profiles_cleanly(
    allocator_slug: str,
    profile: TrafficProfile,
) -> None:
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=3, capacity_passengers=10, capacity_kg=800.0),
        simulation=SimulationSettings(dt_s=0.05, random_seed=42, drain_timeout_s=600.0),
        traffic=TrafficConfig(
            profile=profile,
            difficulty=TrafficDifficulty.HEAVY,
            duration_s=60.0,
        ),
    )
    reqs = RequestGenerator(cfg).generate()
    allocator = get_builtin_allocator(allocator_slug)

    engine = SimulationEngine(cfg, allocator, reqs)
    res = engine.run_headless()

    assert res.total_requests == len(reqs)
    assert res.unserved_requests == 0
    assert res.completed_requests == len(reqs)
    assert len(engine.recorder.stop_events) == res.total_stops

    for elev in engine.building.elevators:
        assert elev.state is ElevatorState.IDLE
        assert elev.door_open_ratio == 0.0

    total_pax = sum(r.passenger_count for r in reqs)
    assert sum(ev.boarded for ev in engine.recorder.stop_events) == total_pax
    assert sum(ev.alighted for ev in engine.recorder.stop_events) == total_pax

    rows = list(csv.DictReader(io.StringIO(engine.recorder.to_item10_csv_string())))
    call_rows = [row for row in rows if row["event_type"] == "CALL"]
    stop_rows = [row for row in rows if row["event_type"] == "STOP"]
    assert len(call_rows) == len(reqs)
    assert len(stop_rows) == res.total_stops


def test_smart_dd_outperforms_fcfs_and_nearest_on_stress_wave_benchmarks() -> None:
    default_base = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    default_180 = default_base.model_copy(
        update={"traffic": default_base.traffic.model_copy(update={"duration_s": 180.0})}
    )
    for seed in (42, 101):
        reqs = RequestGenerator(default_180).generate(seed=seed)
        fcfs_res = SimulationEngine(default_180, FCFSAllocator(), reqs).run_headless()
        near_res = SimulationEngine(
            default_180, NearestElevatorAllocator(), reqs
        ).run_headless()
        scan_res = SimulationEngine(
            default_180, SCANLookAllocator(), reqs
        ).run_headless()
        smart_res = SimulationEngine(
            default_180, SmartDestinationDispatchAllocator(), reqs
        ).run_headless()
        assert smart_res.unserved_requests == 0
        assert smart_res.avg_total_time_s < fcfs_res.avg_total_time_s
        assert smart_res.avg_total_time_s < near_res.avg_total_time_s
        assert smart_res.avg_total_time_s < scan_res.avg_total_time_s

    small_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    small_reqs = RequestGenerator(small_cfg).generate()
    small_fcfs = SimulationEngine(small_cfg, FCFSAllocator(), small_reqs).run_headless()
    small_near = SimulationEngine(
        small_cfg, NearestElevatorAllocator(), small_reqs
    ).run_headless()
    small_smart = SimulationEngine(
        small_cfg, SmartDestinationDispatchAllocator(), small_reqs
    ).run_headless()
    assert small_smart.unserved_requests == 0
    assert small_smart.avg_total_time_s < small_fcfs.avg_total_time_s
    assert small_smart.avg_total_time_s < small_near.avg_total_time_s

    heavy_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    heavy_reqs = RequestGenerator(heavy_cfg).generate()
    protected_smart = ProtectedAllocator(
        SmartDestinationDispatchAllocator(),
        timeout_ms=None,
        abort_on_error=True,
    )
    heavy_res = SimulationEngine(heavy_cfg, protected_smart, heavy_reqs).run_headless()
    assert heavy_res.unserved_requests == 0
    assert heavy_res.completed_requests == len(heavy_reqs)
    assert len(protected_smart.faults) == 0


def test_external_plugin_override_parity_valid_honored_and_unsafe_falls_back(
    tmp_path: Path,
) -> None:
    plugin_path = tmp_path / "override_plugin.py"
    plugin_path.write_text(
        "from elevator_sim.allocators import AllocationDecision, Allocator\n"
        "from elevator_sim.core.models import ElevatorState\n\n"
        "class OverrideTestPlugin(Allocator):\n"
        "    name = 'OverrideTestPlugin'\n\n"
        "    def allocate(self, request, building):\n"
        "        elev0 = building.elevators[0]\n"
        "        if elev0.state is ElevatorState.IDLE and not elev0.stop_queue:\n"
        "            return AllocationDecision(\n"
        "                elevator_id=0,\n"
        "                stop_queue_override=[request.src, request.target],\n"
        "            )\n"
        "        # Unsafe override omits pending pickup/target obligations when busy\n"
        "        return AllocationDecision(elevator_id=0, stop_queue_override=[9])\n",
        encoding="utf-8",
        newline="\n",
    )

    plugin = AlgorithmLoader.load_from_file(plugin_path, wrap_protected=True)
    cfg = SimulationConfig(
        building=BuildingConfig(min_floor=0, max_floor=10, lobby_floor=0),
        elevators=ElevatorsConfig(count=2, initial_floors=[0, 10]),
        simulation=SimulationSettings(dt_s=0.05, drain_timeout_s=300.0),
    )
    reqs = [
        CallRequest(id=1, call_time=0.0, src=0, target=8),
        CallRequest(id=2, call_time=2.0, src=1, target=6),
        CallRequest(id=3, call_time=3.0, src=4, target=2),
    ]
    engine = SimulationEngine(cfg, plugin, reqs)
    with pytest.warns(InvalidStopQueueOverrideWarning):
        res = engine.run_headless()

    assert res.unserved_requests == 0
    assert res.completed_requests == len(reqs)
    assert res.warnings_count >= 1
