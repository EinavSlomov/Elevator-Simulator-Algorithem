import ast
import sys
from pathlib import Path

from elevator_sim.core.config import SimulationConfig, TrafficDifficulty, TrafficProfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS_DIR = REPO_ROOT / "configs"
CORE_DIR = REPO_ROOT / "src" / "elevator_sim" / "core"
GENERATOR_DIR = REPO_ROOT / "src" / "elevator_sim" / "generator"
ALLOCATORS_DIR = REPO_ROOT / "src" / "elevator_sim" / "allocators"
CLI_FILE = REPO_ROOT / "src" / "elevator_sim" / "cli.py"
FORBIDDEN_EXTERNAL_IMPORTS = {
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
FORBIDDEN_CORE_INTERNAL_PREFIXES = (
    "elevator_sim.web",
    "elevator_sim.cli",
    "elevator_sim.allocators",
    "elevator_sim.generator",
    "elevator_sim.hardware",
)
FORBIDDEN_GENERATOR_INTERNAL_PREFIXES = (
    "elevator_sim.web",
    "elevator_sim.cli",
    "elevator_sim.allocators",
    "elevator_sim.hardware",
)
FORBIDDEN_ALLOCATORS_INTERNAL_PREFIXES = (
    "elevator_sim.web",
    "elevator_sim.cli",
    "elevator_sim.generator",
    "elevator_sim.hardware",
)
FORBIDDEN_CLI_INTERNAL_PREFIXES = ("elevator_sim.web",)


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


def _assert_directory_imports_isolated(
    path: Path,
    forbidden_internal_prefixes: tuple[str, ...],
    allowed_internal_prefixes: tuple[str, ...],
    *,
    allowed_top_level: set[str] | None = None,
) -> None:
    py_files = [path] if path.is_file() else sorted(path.rglob("*.py"))
    assert py_files, f"Expected Python modules in {path}"

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                assert node.level <= 1, (
                    f"Forbidden upward relative import (level={node.level}) in {py_file}"
                )
                if not node.module:
                    continue
                names = [node.module]
            else:
                continue

            for mod_name in names:
                top_level = mod_name.split(".")[0]
                assert top_level not in FORBIDDEN_EXTERNAL_IMPORTS, (
                    f"Forbidden import '{mod_name}' in {py_file}"
                )
                assert not mod_name.startswith(forbidden_internal_prefixes), (
                    f"Forbidden upward import '{mod_name}' in {py_file}"
                )
                if mod_name == "elevator_sim" or mod_name.startswith("elevator_sim."):
                    assert mod_name in allowed_internal_prefixes or any(
                        mod_name.startswith(f"{prefix}.")
                        for prefix in allowed_internal_prefixes
                    ), f"Disallowed internal import '{mod_name}' in {py_file}"
                if allowed_top_level is not None:
                    assert top_level in allowed_top_level, (
                        f"Disallowed non-stdlib/non-core import '{mod_name}' in {py_file}"
                    )


def test_core_has_zero_web_or_hardware_imports() -> None:
    _assert_directory_imports_isolated(
        CORE_DIR,
        FORBIDDEN_CORE_INTERNAL_PREFIXES,
        ("elevator_sim.core",),
    )


def test_generator_public_exports() -> None:
    import elevator_sim.generator as generator

    expected_exports = {
        "REQUEST_CSV_HEADER",
        "RequestGenerator",
        "FleetScalingMetrics",
        "compute_fleet_scaling",
        "estimate_round_trip_time_s",
        "requests_to_csv_string",
        "save_requests_csv",
        "load_requests_csv",
        "requests_to_json_dict",
        "save_requests_json",
        "load_requests_json",
        "save_requests",
        "load_requests",
    }
    assert expected_exports.issubset(set(generator.__all__))
    for name in expected_exports:
        assert getattr(generator, name) is not None


def test_generator_has_zero_web_hardware_or_upward_imports() -> None:
    allowed = set(sys.stdlib_module_names) | {"elevator_sim"}
    _assert_directory_imports_isolated(
        GENERATOR_DIR,
        FORBIDDEN_GENERATOR_INTERNAL_PREFIXES,
        ("elevator_sim.core", "elevator_sim.generator"),
        allowed_top_level=allowed,
    )


def test_allocators_public_exports() -> None:
    import elevator_sim.allocators as allocators

    expected_exports = {
        "AlgorithmExecutionError",
        "AlgorithmLoadError",
        "AlgorithmLoader",
        "AlgorithmTimeoutError",
        "AllocationDecision",
        "Allocator",
        "AllocatorError",
        "AllocatorProtocol",
        "BUILTIN_ALLOCATORS",
        "FCFSAllocator",
        "FunctionAllocatorAdapter",
        "InvalidStopQueueOverrideWarning",
        "NearestElevatorAllocator",
        "ProtectedAllocator",
        "SCANLookAllocator",
        "SmartDestinationDispatchAllocator",
        "get_builtin_allocator",
        "normalize_allocation_decision",
        "validate_stop_queue_override",
    }
    assert expected_exports.issubset(set(allocators.__all__))
    for name in expected_exports:
        assert getattr(allocators, name) is not None


def test_allocators_has_zero_web_hardware_or_upward_imports() -> None:
    allowed = set(sys.stdlib_module_names) | {"elevator_sim"}
    _assert_directory_imports_isolated(
        ALLOCATORS_DIR,
        FORBIDDEN_ALLOCATORS_INTERNAL_PREFIXES,
        ("elevator_sim.core", "elevator_sim.allocators"),
        allowed_top_level=allowed,
    )


def test_cli_has_zero_web_or_hardware_imports() -> None:
    allowed = set(sys.stdlib_module_names) | {"elevator_sim"}
    _assert_directory_imports_isolated(
        CLI_FILE,
        FORBIDDEN_CLI_INTERNAL_PREFIXES,
        (
            "elevator_sim.core",
            "elevator_sim.generator",
            "elevator_sim.allocators",
            "elevator_sim.hardware",
        ),
        allowed_top_level=allowed,
    )


def test_sample_requests_example_matches_small_preset() -> None:
    from elevator_sim.generator import RequestGenerator, load_requests, requests_to_csv_string

    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    expected_reqs = RequestGenerator(cfg).generate()
    sample_path = REPO_ROOT / "examples" / "sample_requests.csv"

    loaded = load_requests(sample_path, config=cfg)
    assert loaded == expected_reqs
    assert sample_path.read_text(encoding="utf-8") == requests_to_csv_string(expected_reqs)


def test_repo_hygiene_markers_present() -> None:
    assert (REPO_ROOT / "src" / "elevator_sim" / "py.typed").is_file()
    assert (REPO_ROOT / ".gitattributes").is_file()


def test_web_public_exports_and_hardware_isolation() -> None:
    import elevator_sim.web as web

    expected_web_exports = {
        "AllocatorInfo",
        "AllocatorListResponse",
        "BenchmarkRunRequest",
        "BenchmarkRunResponse",
        "ESP32RegisterRequest",
        "ESP32StatusResponse",
        "GenerateRequestsResponse",
        "KioskAssignmentPayload",
        "KioskCallRequest",
        "SelectAllocatorRequest",
        "SimulationSession",
        "WsCommandMessage",
        "create_app",
    }
    assert expected_web_exports.issubset(set(web.__all__))
    for name in expected_web_exports:
        assert getattr(web, name) is not None

    web_dir = REPO_ROOT / "src" / "elevator_sim" / "web"
    for py_file in sorted(web_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            else:
                continue
            for mod_name in names:
                top_level = mod_name.split(".")[0]
                assert top_level not in {"bleak", "serial"}, (
                    f"Web layer must stay free of hardware drivers, found '{mod_name}' in {py_file}"
                )


def test_hardware_public_exports_and_layer_isolation() -> None:
    import elevator_sim.hardware as hardware

    expected_hw_exports = {
        "BleClientLike",
        "BleUartTransport",
        "ESP32Allocator",
        "ESP32HardwareConfig",
        "HardwareDependencyError",
        "HardwareError",
        "HardwareProtocolError",
        "HardwareTelemetry",
        "HardwareTimeoutError",
        "HardwareTransport",
        "HardwareTransportError",
        "MAX_WIRE_PAYLOAD_BYTES",
        "NUS_RX_CHAR_UUID",
        "NUS_SERVICE_UUID",
        "NUS_TX_CHAR_UUID",
        "WIRE_SCHEMA_VERSION",
        "WifiHttpTransport",
        "create_esp32_allocator",
        "decode_allocation_response",
        "encode_allocation_bytes",
        "encode_allocation_dict",
    }
    assert expected_hw_exports.issubset(set(hardware.__all__))
    for name in expected_hw_exports:
        assert getattr(hardware, name) is not None

    hw_dir = REPO_ROOT / "src" / "elevator_sim" / "hardware"
    forbidden = {"elevator_sim.web", "elevator_sim.cli", "fastapi", "uvicorn", "starlette", "flask"}
    for py_file in sorted(hw_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.level <= 1, (
                    f"Forbidden upward relative import (level={node.level}) in {py_file}"
                )
                names = [node.module]
            else:
                continue
            for mod_name in names:
                top_level = mod_name.split(".")[0]
                assert top_level not in forbidden and not mod_name.startswith(
                    ("elevator_sim.web", "elevator_sim.cli")
                ), (
                    f"Hardware layer must stay free of web/CLI imports, "
                    f"found '{mod_name}' in {py_file}"
                )
