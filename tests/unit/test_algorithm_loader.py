from pathlib import Path

import pytest

from elevator_sim.allocators import (
    AlgorithmExecutionError,
    AlgorithmLoadError,
    AlgorithmTimeoutError,
    AllocationDecision,
    Allocator,
    AllocatorProtocol,
    FCFSAllocator,
)
from elevator_sim.allocators.loader import (
    AlgorithmLoader,
    FunctionAllocatorAdapter,
    ProtectedAllocator,
)
from elevator_sim.core.config import SimulationConfig, SimulationSettings
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)


def _sample_inputs(fleet_size: int = 2) -> tuple[CallRequestSnapshot, BuildingSnapshot]:
    req = CallRequestSnapshot(
        id=1,
        call_time=1.0,
        src=0,
        target=5,
        direction=Direction.UP,
        passenger_count=1,
        weight_kg=75.0,
        assigned_elevator_id=None,
        state=CallState.PENDING,
    )
    elevs = tuple(
        ElevatorSnapshot(
            id=i,
            position_m=0.0,
            current_floor=0,
            velocity_mps=0.0,
            direction=Direction.IDLE,
            state=ElevatorState.IDLE,
            door_open_ratio=0.0,
            door_timer_s=0.0,
            stop_queue=(),
            onboard_requests=(),
            assigned_waiting_requests=(),
            passenger_count=0,
            current_weight_kg=0.0,
            capacity_passengers=10,
            capacity_kg=800.0,
        )
        for i in range(fleet_size)
    )
    bldg = BuildingSnapshot(
        current_time_s=1.0,
        min_floor=0,
        max_floor=10,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=elevs,
        active_waiting_count=0,
        config_summary={},
    )
    return req, bldg


def test_loader_loads_concrete_allocator_subclass_and_respects_explicit_allocator_class(
    tmp_path: Path,
) -> None:
    single_plugin = tmp_path / "single_plugin.py"
    single_plugin.write_text(
        "from elevator_sim.allocators import AllocationDecision, Allocator\n\n"
        "class MyCustomSolver(Allocator):\n"
        "    name = 'CustomSolver'\n"
        "    version = '1.2'\n\n"
        "    def allocate(self, request, building):\n"
        "        return AllocationDecision(elevator_id=1)\n",
        encoding="utf-8",
        newline="\n",
    )
    alloc = AlgorithmLoader.load_from_file(single_plugin)
    assert isinstance(alloc, Allocator)
    assert isinstance(alloc, AllocatorProtocol)
    assert alloc.name == "CustomSolver"
    req, bldg = _sample_inputs()
    assert alloc.allocate(req, bldg) == AllocationDecision(elevator_id=1)

    ambiguous_plugin = tmp_path / "ambiguous.py"
    ambiguous_plugin.write_text(
        "from elevator_sim.allocators import Allocator\n\n"
        "class SolverA(Allocator):\n"
        "    def allocate(self, request, building): return 0\n\n"
        "class SolverB(Allocator):\n"
        "    def allocate(self, request, building): return 1\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(AlgorithmLoadError, match="ALLOCATOR_CLASS"):
        AlgorithmLoader.load_from_file(ambiguous_plugin)

    disambiguated_plugin = tmp_path / "disambiguated.py"
    disambiguated_plugin.write_text(
        "from elevator_sim.allocators import Allocator\n\n"
        "class SolverA(Allocator):\n"
        "    def allocate(self, request, building): return 0\n\n"
        "class SolverB(Allocator):\n"
        "    name = 'PickedB'\n"
        "    def allocate(self, request, building): return 1\n\n"
        "ALLOCATOR_CLASS = SolverB\n",
        encoding="utf-8",
        newline="\n",
    )
    picked = AlgorithmLoader.load_from_file(disambiguated_plugin)
    assert picked.name == "PickedB"
    assert picked.allocate(req, bldg) == 1


def test_loader_adapts_standalone_allocate_function_with_optional_hooks(
    tmp_path: Path,
) -> None:
    fn_plugin = tmp_path / "simple_dispatch.py"
    fn_plugin.write_text(
        "ticks = 0\n"
        "started = False\n\n"
        "def on_simulation_start(config):\n"
        "    global started\n"
        "    started = True\n\n"
        "def on_tick(building):\n"
        "    global ticks\n"
        "    ticks += 1\n\n"
        "def allocate(request, building):\n"
        "    return len(building.elevators) - 1\n",
        encoding="utf-8",
        newline="\n",
    )
    alloc = AlgorithmLoader.load_from_file(fn_plugin)
    assert isinstance(alloc, FunctionAllocatorAdapter)
    assert alloc.name == "simple_dispatch"
    req, bldg = _sample_inputs(fleet_size=3)
    alloc.on_simulation_start(SimulationConfig())
    assert alloc.allocate(req, bldg) == 2
    alloc.on_tick(bldg)

    bad_arity = tmp_path / "bad_sig.py"
    bad_arity.write_text(
        "def allocate(request):\n"
        "    return 0\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(AlgorithmLoadError):
        AlgorithmLoader.load_from_file(bad_arity)


def test_loader_isolates_same_filename_plugins_and_rejects_broken_files(
    tmp_path: Path,
) -> None:
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "algo.py").write_text(
        "def allocate(request, building):\n    return 0\n",
        encoding="utf-8",
        newline="\n",
    )
    (dir_b / "algo.py").write_text(
        "def allocate(request, building):\n    return 1\n",
        encoding="utf-8",
        newline="\n",
    )
    req, bldg = _sample_inputs()
    alloc_a = AlgorithmLoader.load_from_file(dir_a / "algo.py")
    alloc_b = AlgorithmLoader.load_from_file(dir_b / "algo.py")
    assert alloc_a.allocate(req, bldg) == 0
    assert alloc_b.allocate(req, bldg) == 1

    syntax_err = tmp_path / "syntax_bad.py"
    syntax_err.write_text("def allocate(request, building:\n    return 0\n", encoding="utf-8")
    with pytest.raises(AlgorithmLoadError):
        AlgorithmLoader.load_from_file(syntax_err)

    empty_mod = tmp_path / "empty.py"
    empty_mod.write_text("X = 42\n", encoding="utf-8")
    with pytest.raises(AlgorithmLoadError):
        AlgorithmLoader.load_from_file(empty_mod)

    non_py = tmp_path / "not_python.txt"
    non_py.write_text("def allocate(r, b): return 0\n", encoding="utf-8")
    with pytest.raises(AlgorithmLoadError):
        AlgorithmLoader.load_from_file(non_py)

    with pytest.raises(AlgorithmLoadError):
        AlgorithmLoader.load_from_file(tmp_path / "missing.py")


def test_protected_allocator_validates_returns_enforces_timeout_and_supports_fallback(
    tmp_path: Path,
) -> None:
    req, bldg = _sample_inputs(fleet_size=2)
    cfg = SimulationConfig(simulation=SimulationSettings(allocator_timeout_ms=25.0))

    bad_range = tmp_path / "out_of_range.py"
    bad_range.write_text("def allocate(r, b): return 99\n", encoding="utf-8")
    prot_range = AlgorithmLoader.load_from_file(bad_range, wrap_protected=True)
    prot_range.on_simulation_start(cfg)
    with pytest.raises(AlgorithmExecutionError):
        prot_range.allocate(req, bldg)
    assert len(prot_range.faults) == 1  # type: ignore[attr-defined]

    bad_type = tmp_path / "bad_type.py"
    bad_type.write_text("def allocate(r, b): return 'zero'\n", encoding="utf-8")
    prot_type = AlgorithmLoader.load_from_file(bad_type, wrap_protected=True)
    with pytest.raises(AlgorithmExecutionError):
        prot_type.allocate(req, bldg)

    raiser = tmp_path / "raiser.py"
    raiser.write_text("def allocate(r, b): raise RuntimeError('boom')\n", encoding="utf-8")
    fallback_alloc = FCFSAllocator()
    prot_fb = AlgorithmLoader.load_from_file(
        raiser,
        wrap_protected=True,
        fallback=fallback_alloc,
        abort_on_error=False,
    )
    prot_fb.on_simulation_start(cfg)
    assert prot_fb.allocate(req, bldg) == AllocationDecision(elevator_id=0)
    assert prot_fb.allocate(req, bldg) == AllocationDecision(elevator_id=1)
    assert len(prot_fb.faults) == 2  # type: ignore[attr-defined]

    slow_plugin = tmp_path / "slow.py"
    slow_plugin.write_text(
        "import threading\n"
        "def allocate(r, b):\n"
        "    threading.Event().wait(0.3)\n"
        "    return 0\n",
        encoding="utf-8",
        newline="\n",
    )
    prot_slow = AlgorithmLoader.load_from_file(
        slow_plugin,
        wrap_protected=True,
        timeout_ms=20.0,
    )
    assert isinstance(prot_slow, ProtectedAllocator)
    with pytest.raises(AlgorithmTimeoutError):
        prot_slow.allocate(req, bldg)
    assert len(prot_slow.faults) == 1

    # I1: reset (on_simulation_start) clears stale faults & max_observed_ms
    prot_fb.max_observed_ms = 999.0
    prot_fb.on_simulation_start(cfg)
    assert prot_fb.faults == []
    assert prot_fb.max_observed_ms < 5.0


def test_loader_rejects_ignored_protection_kwargs_and_handles_null_class_and_int_name(
    tmp_path: Path,
) -> None:
    req, bldg = _sample_inputs(fleet_size=2)
    plugin_null = tmp_path / "placeholder_attr.py"
    plugin_null.write_text(
        "from elevator_sim.allocators import Allocator\n\n"
        "ALLOCATOR_CLASS = None\n\n"
        "class NumericNamePlugin(Allocator):\n"
        "    name = 42  # type: ignore[assignment]\n"
        "    version = 2  # type: ignore[assignment]\n\n"
        "    def allocate(self, request, building):\n"
        "        return 0\n",
        encoding="utf-8",
        newline="\n",
    )

    with pytest.raises(ValueError):
        AlgorithmLoader.load_from_file(plugin_null, timeout_ms=10.0)
    with pytest.raises(ValueError):
        AlgorithmLoader.load_from_file(plugin_null, abort_on_error=False)

    loaded = AlgorithmLoader.load_from_file(plugin_null, wrap_protected=True)
    assert isinstance(loaded.name, str)
    assert isinstance(loaded.version, str)
    assert loaded.allocate(req, bldg) == AllocationDecision(elevator_id=0)
