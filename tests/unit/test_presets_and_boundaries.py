import ast
from pathlib import Path

from elevator_sim.core.config import SimulationConfig, TrafficDifficulty, TrafficProfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS_DIR = REPO_ROOT / "configs"
CORE_DIR = REPO_ROOT / "src" / "elevator_sim" / "core"
FORBIDDEN_CORE_IMPORTS = {
    "fastapi",
    "uvicorn",
    "starlette",
    "websockets",
    "bleak",
    "serial",
    "socket",
    "http",
    "urllib",
    "requests",
    "httpx",
}
FORBIDDEN_INTERNAL_PREFIXES = (
    "elevator_sim.web",
    "elevator_sim.cli",
    "elevator_sim.allocators",
    "elevator_sim.generator",
)


def test_all_preset_configs_load_cleanly() -> None:
    default_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    assert default_cfg.schema_version == "1.0"
    assert default_cfg.building.name == "Ariel Smart Tower"
    assert default_cfg.building.min_floor == 0
    assert default_cfg.building.max_floor == 14
    assert default_cfg.elevators.count == 4
    assert default_cfg.resolved_initial_floors() == (0, 0, 7, 14)
    assert default_cfg.traffic.profile == TrafficProfile.STRESS_WAVE
    assert default_cfg.traffic.difficulty == TrafficDifficulty.HEAVY

    small_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    assert small_cfg.schema_version == "1.0"
    assert small_cfg.elevators.count == 2
    assert small_cfg.building.min_floor == 0
    assert small_cfg.building.max_floor == 9
    assert small_cfg.resolved_initial_floors() == (0, 9)
    assert small_cfg.traffic.difficulty == TrafficDifficulty.NORMAL
    assert small_cfg.simulation.random_seed == 101

    heavy_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_heavy_6elev.json")
    assert heavy_cfg.schema_version == "1.0"
    assert heavy_cfg.elevators.count == 6
    assert heavy_cfg.building.min_floor == -2
    assert heavy_cfg.building.max_floor == 20
    assert heavy_cfg.elevators.capacity_passengers == 12
    assert heavy_cfg.resolved_initial_floors() == (0, 0, 0, 0, 0, 0)
    assert heavy_cfg.traffic.difficulty == TrafficDifficulty.EXTREME
    assert heavy_cfg.simulation.random_seed == 2026


def test_preset_hash_deterministic_across_reloads(tmp_path: Path) -> None:
    original = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    copy_path = tmp_path / "default_copy.json"
    original.to_json_file(copy_path)
    reloaded = SimulationConfig.from_json_file(copy_path)

    assert reloaded == original
    assert reloaded.config_hash() == original.config_hash()


def test_core_public_exports() -> None:
    import elevator_sim
    import elevator_sim.core as core
    from elevator_sim.core import (
        AllocationDecision,
        AllocatorProtocol,
        BenchmarkResult,
        Building,
        BuildingConfig,
        BuildingSnapshot,
        CallEvent,
        CallEventType,
        CallRequest,
        CallRequestSnapshot,
        CallState,
        Direction,
        DoorsConfig,
        Elevator,
        ElevatorsConfig,
        ElevatorSnapshot,
        ElevatorState,
        InvalidStopQueueOverrideWarning,
        SimulationConfig,
        SimulationEngine,
        SimulationRecorder,
        SimulationSettings,
        StopEvent,
        TrafficConfig,
        TrafficDifficulty,
        TrafficProfile,
    )

    expected_core_exports = {
        "AllocationDecision",
        "AllocatorProtocol",
        "BenchmarkResult",
        "Building",
        "BuildingConfig",
        "BuildingSnapshot",
        "CallEvent",
        "CallEventType",
        "CallRequest",
        "CallRequestSnapshot",
        "CallState",
        "Direction",
        "DoorsConfig",
        "Elevator",
        "ElevatorsConfig",
        "ElevatorSnapshot",
        "ElevatorState",
        "InvalidStopQueueOverrideWarning",
        "SimulationConfig",
        "SimulationEngine",
        "SimulationRecorder",
        "SimulationSettings",
        "StopEvent",
        "TrafficConfig",
        "TrafficDifficulty",
        "TrafficProfile",
    }
    assert expected_core_exports.issubset(set(core.__all__))
    assert {"__version__", "SimulationConfig"}.issubset(set(elevator_sim.__all__))
    assert elevator_sim.SimulationConfig is SimulationConfig
    assert all(
        obj is not None
        for obj in (
            AllocationDecision,
            AllocatorProtocol,
            BenchmarkResult,
            Building,
            BuildingConfig,
            BuildingSnapshot,
            CallEvent,
            CallEventType,
            CallRequest,
            CallRequestSnapshot,
            CallState,
            Direction,
            DoorsConfig,
            Elevator,
            ElevatorsConfig,
            ElevatorSnapshot,
            ElevatorState,
            InvalidStopQueueOverrideWarning,
            SimulationConfig,
            SimulationEngine,
            SimulationRecorder,
            SimulationSettings,
            StopEvent,
            TrafficConfig,
            TrafficDifficulty,
            TrafficProfile,
        )
    )


def test_core_has_zero_web_or_hardware_imports() -> None:
    py_files = sorted(CORE_DIR.rglob("*.py"))
    assert py_files, "Expected Python modules in src/elevator_sim/core/"

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top_level = alias.name.split(".")[0]
                    assert top_level not in FORBIDDEN_CORE_IMPORTS, (
                        f"Forbidden import '{alias.name}' in {py_file}"
                    )
                    assert not alias.name.startswith(FORBIDDEN_INTERNAL_PREFIXES), (
                        f"Forbidden upward import '{alias.name}' in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                top_level = node.module.split(".")[0]
                assert top_level not in FORBIDDEN_CORE_IMPORTS, (
                    f"Forbidden import '{node.module}' in {py_file}"
                )
                assert not node.module.startswith(FORBIDDEN_INTERNAL_PREFIXES), (
                    f"Forbidden upward import '{node.module}' in {py_file}"
                )


def test_repo_hygiene_markers_present() -> None:
    assert (REPO_ROOT / "src" / "elevator_sim" / "py.typed").is_file()
    assert (REPO_ROOT / ".gitattributes").is_file()
