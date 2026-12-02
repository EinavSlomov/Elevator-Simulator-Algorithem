from dataclasses import asdict
from pathlib import Path

import pytest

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
from elevator_sim.core.models import BuildingSnapshot, CallRequestSnapshot, ElevatorState
from elevator_sim.generator import RequestGenerator, load_requests, save_requests

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


class _RoundRobinAllocator:
    name = "RoundRobinBaseline"
    version = "1.0"

    def __init__(self) -> None:
        self._idx = 0

    def on_simulation_start(self, config: SimulationConfig) -> None:
        self._idx = 0

    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> int:
        chosen = self._idx % len(building.elevators)
        self._idx += 1
        return chosen

    def on_tick(self, building: BuildingSnapshot) -> None:
        pass


@pytest.mark.parametrize("profile", list(TrafficProfile))
def test_all_five_profiles_complete_end_to_end_in_simulation_engine(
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
    assert len(reqs) > 0

    engine = SimulationEngine(cfg, _RoundRobinAllocator(), reqs)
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


def test_all_three_repository_presets_complete_cleanly() -> None:
    small_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    small_reqs = RequestGenerator(small_cfg).generate()
    small_engine = SimulationEngine(small_cfg, _RoundRobinAllocator(), small_reqs)
    small_res = small_engine.run_headless()
    assert small_res.unserved_requests == 0
    assert small_res.completed_requests == len(small_reqs)
    assert small_engine.recorder.to_item10_csv_string().startswith("event_type,time_s,")

    default_base = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    default_cfg = default_base.model_copy(
        update={"traffic": default_base.traffic.model_copy(update={"duration_s": 120.0})}
    )
    default_reqs = RequestGenerator(default_cfg).generate()
    default_engine = SimulationEngine(default_cfg, _RoundRobinAllocator(), default_reqs)
    default_res = default_engine.run_headless()
    assert default_res.unserved_requests == 0
    assert default_res.completed_requests == len(default_reqs)

    heavy_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    heavy_reqs = RequestGenerator(heavy_cfg).generate()
    heavy_engine = SimulationEngine(heavy_cfg, _RoundRobinAllocator(), heavy_reqs)
    heavy_res = heavy_engine.run_headless()
    assert heavy_res.unserved_requests == 0
    assert heavy_res.completed_requests == len(heavy_reqs)
    assert heavy_res.capacity_overflow_count > 0


def test_save_reload_parity_produces_identical_simulation_results(tmp_path: Path) -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    raw_reqs = RequestGenerator(cfg).generate()

    csv_path = tmp_path / "bench.csv"
    json_path = tmp_path / "bench.json"
    save_requests(raw_reqs, csv_path, config=cfg)
    save_requests(raw_reqs, json_path, config=cfg)

    csv_reqs = load_requests(csv_path, config=cfg)
    json_reqs = load_requests(json_path, config=cfg)
    assert csv_reqs == raw_reqs
    assert json_reqs == raw_reqs

    raw_engine = SimulationEngine(cfg, _RoundRobinAllocator(), raw_reqs)
    raw_res = raw_engine.run_headless()
    raw_item10 = raw_engine.recorder.to_item10_csv_string()

    csv_engine = SimulationEngine(cfg, _RoundRobinAllocator(), csv_reqs)
    csv_res = csv_engine.run_headless()
    csv_item10 = csv_engine.recorder.to_item10_csv_string()

    json_engine = SimulationEngine(cfg, _RoundRobinAllocator(), json_reqs)
    json_res = json_engine.run_headless()
    json_item10 = json_engine.recorder.to_item10_csv_string()

    raw_dict = {k: v for k, v in asdict(raw_res).items() if k != "compute_time_ms"}
    csv_dict = {k: v for k, v in asdict(csv_res).items() if k != "compute_time_ms"}
    json_dict = {k: v for k, v in asdict(json_res).items() if k != "compute_time_ms"}

    assert csv_dict == raw_dict
    assert json_dict == raw_dict
    assert csv_item10 == raw_item10
    assert json_item10 == raw_item10
