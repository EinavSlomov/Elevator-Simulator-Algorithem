"""Rejected inputs and rare branches in the core, generator, allocators and CLI."""

import inspect
import json
import random
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from elevator_sim.allocators import (
    AlgorithmExecutionError,
    AlgorithmLoader,
    AlgorithmLoadError,
    AlgorithmTimeoutError,
    Allocator,
    OptimalDDAllocator,
    SmartDestinationDispatchAllocator,
)
from elevator_sim.allocators import loader as loader_mod
from elevator_sim.allocators.loader import FunctionAllocatorAdapter, ProtectedAllocator
from elevator_sim.cli import _expand_allocator_specs, _load_config, format_benchmark_table
from elevator_sim.core import (
    BuildingConfig,
    CallRequest,
    Direction,
    DoorsConfig,
    ElevatorsConfig,
    ElevatorState,
    SimulationConfig,
    TrafficProfile,
)
from elevator_sim.core.building import Building
from elevator_sim.core.elevator import Elevator
from elevator_sim.generator import RequestGenerator
from elevator_sim.generator.io import load_requests_csv, load_requests_json
from elevator_sim.generator.scaling import _base_intensity_factor
from elevator_sim.web import __main__ as web_main

# --- plugin loader ---------------------------------------------------------------------------


def _load(tmp_path: Path, code: str) -> Allocator:
    path = tmp_path / "plugin.py"
    path.write_text(code, encoding="utf-8")
    return AlgorithmLoader.load_from_file(path)


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("ALLOCATOR_CLASS = 5\n", "must be a concrete class"),
        (
            "class A:\n    def __init__(self):\n        raise OSError('boom')\n"
            "    def allocate(self, r, b):\n        return 0\n",
            "Failed instantiating A",
        ),
        ("class A:\n    def allocate(self, r, b):\n        return 0\n", "AllocatorProtocol"),
        ("def allocate(r, b, *, extra):\n    return 0\n", "must accept"),
        (
            "def allocate(r, b):\n    return 0\ndef on_simulation_start():\n    pass\n",
            "on_simulation_start hook",
        ),
        ("def allocate(r, b):\n    return 0\ndef on_tick():\n    pass\n", "on_tick hook"),
    ],
)
def test_loader_rejects_malformed_plugins(tmp_path: Path, code: str, message: str) -> None:
    with pytest.raises(AlgorithmLoadError, match=message):
        _load(tmp_path, code)


def test_loader_accepts_varargs_function_and_duck_typed_class(tmp_path: Path) -> None:
    assert _load(tmp_path, "def allocate(*args):\n    return 0\n").allocate(None, None) == 0
    duck = _load(
        tmp_path,
        "class Duck:\n    name = 'Duck'\n    version = '3'\n"
        "    def on_simulation_start(self, c): pass\n    def on_tick(self, b): pass\n"
        "    def allocate(self, r, b):\n        return 1\n",
    )
    assert isinstance(duck, FunctionAllocatorAdapter)
    assert (duck.name, duck.version, duck.allocate(None, None)) == ("Duck", "3", 1)


def test_loader_reports_uninspectable_function_and_missing_import_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _no_signature(_fn: object) -> inspect.Signature:
        raise ValueError("no signature")

    with monkeypatch.context() as patch:
        patch.setattr(loader_mod.inspect, "signature", _no_signature)
        with pytest.raises(AlgorithmLoadError, match="must accept"):
            FunctionAllocatorAdapter(lambda r, b: 0, name="x")
    monkeypatch.setattr(
        loader_mod.importlib.util, "spec_from_file_location", lambda *_a, **_k: None
    )
    with pytest.raises(AlgorithmLoadError, match="import spec"):
        _load(tmp_path, "")


class _Faulty(Allocator):
    def __init__(self, error: Exception) -> None:
        self.error = error

    def on_simulation_start(self, config: SimulationConfig) -> None:
        raise self.error

    def allocate(self, request, building) -> int:
        raise self.error

    def on_tick(self, building) -> None:
        raise self.error


def test_protected_allocator_surfaces_faults_and_validates_timeout() -> None:
    cfg = SimulationConfig()
    snap = Building(cfg).to_snapshot(0.0)
    request = CallRequest(id=1, call_time=0.0, src=0, target=3).to_snapshot()
    broken = ProtectedAllocator(_Faulty(OSError("boom")), timeout_ms=500.0)
    with pytest.raises(AlgorithmExecutionError, match="on_simulation_start"):
        broken.on_simulation_start(cfg)
    with pytest.raises(AlgorithmExecutionError, match="raised in allocate"):
        broken.allocate(request, snap)
    slow = ProtectedAllocator(_Faulty(AlgorithmTimeoutError("late")), timeout_ms=500.0)
    with pytest.raises(AlgorithmTimeoutError):
        slow.on_tick(snap)
    with pytest.raises(ValueError, match="finite and > 0"):
        ProtectedAllocator(_Faulty(OSError()), timeout_ms=0.0)


# --- request files ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("item", "message"),
    [
        ({"time": 1, "src": True, "target": 2}, "invalid integer"),
        ({"time": 1, "src": [0], "target": 2}, "invalid integer"),
        ({"time": True, "src": 0, "target": 2}, "invalid number"),
        ({"time": "soon", "src": 0, "target": 2}, "invalid number"),
        ({"time": [1], "src": 0, "target": 2}, "invalid number"),
        ({"time": "inf", "src": 0, "target": 2}, "non-finite"),
        ({"src": 0, "target": 2}, "missing 'call_time' or 'time'"),
        ({"id": 0, "time": 1, "src": 0, "target": 2}, "must be >= 1"),
        ({"time": 1, "src": 0}, "missing required"),
        (7, "must be an object"),
    ],
)
def test_json_requests_reject_bad_items(tmp_path: Path, item: object, message: str) -> None:
    path = tmp_path / "requests.json"
    path.write_text(json.dumps([item]), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_requests_json(path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no header row"),
        ("time,,target\n1,0,2\n", "empty column header"),
        ("time,time,src,target\n1,1,0,2\n", "duplicate column"),
        ("src,target\n0,2\n", "'call_time' or 'time'"),
    ],
)
def test_csv_requests_reject_bad_headers(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "requests.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_requests_csv(path)


def test_request_files_other_edge_cases(tmp_path: Path) -> None:
    scalar = tmp_path / "scalar.json"
    scalar.write_text("5", encoding="utf-8")
    with pytest.raises(ValueError, match="must be a list"):
        load_requests_json(scalar)

    path = tmp_path / "requests.csv"
    path.write_text("call_time,time,src,target\n2,2,0,4\n,,,\n", encoding="utf-8")
    loaded = load_requests_csv(path)
    assert [(r.call_time, r.src, r.target) for r in loaded] == [(2.0, 0, 4)]
    with pytest.raises(ValueError, match="default_avg_weight_kg"):
        load_requests_csv(path, default_avg_weight_kg=0.0)


# --- traffic generator -----------------------------------------------------------------------


def test_generator_guards_impossible_inputs() -> None:
    cfg = SimulationConfig()
    empty = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"duration_s": 0.0})})
    assert RequestGenerator(empty).generate() == []

    generator = RequestGenerator(cfg)
    with pytest.raises(ValueError, match="two distinct floors"):
        generator._pick_distinct_pair(random.Random(1), (0,))
    with pytest.raises(ValueError, match="Unsupported active OD profile"):
        generator._sample_od_pair(random.Random(1), TrafficProfile.STRESS_WAVE)
    with pytest.raises(ValueError, match="Unsupported traffic profile"):
        _base_intensity_factor("unknown", 0.5)  # type: ignore[arg-type]


# --- elevator physics ------------------------------------------------------------------------


def _elevator(floor: int, *, acceleration: float = 1.0) -> Elevator:
    return Elevator(
        0,
        floor,
        ElevatorsConfig(count=1, acceleration_mps2=acceleration),
        BuildingConfig(min_floor=0, max_floor=10),
    )


def test_tiny_move_completes_in_one_acceleration_step() -> None:
    elev = _elevator(1, acceleration=2.0)
    elev.position_m -= 0.04
    elev.set_stop_queue([1])
    elev.state = ElevatorState.ACCELERATING
    elev.step(0.2, 0.0, DoorsConfig())
    assert elev.state is ElevatorState.DOORS_OPENING
    assert elev.position_m == pytest.approx(3.5)


@pytest.mark.parametrize("custom_override", [False, True])
def test_passenger_blocked_by_reopen_limit_is_served_by_next_door_cycle(
    custom_override: bool,
) -> None:
    doors = DoorsConfig(max_door_reopens=0)
    elev = _elevator(2)
    elev.state = ElevatorState.DOORS_CLOSING
    elev.door_timer_s = 0.01
    late = CallRequest(id=1, call_time=0.0, src=2, target=5)
    elev.assign_call(late)
    if custom_override:
        elev.set_stop_queue([])  # an override that forgets the passenger
    elev.step(0.05, 0.0, doors)
    assert elev.state is ElevatorState.DOORS_OPENING
    for tick in range(2000):
        elev.step(0.05, tick * 0.05, doors)
    assert late.total_time is not None


# --- smart allocators ------------------------------------------------------------------------


def _snapshot(cfg: SimulationConfig):
    return Building(cfg).to_snapshot(100.0)


def test_smart_dd_direction_is_set_by_first_boarding_passenger() -> None:
    snap = _snapshot(SimulationConfig()).elevators[0]
    up = CallRequest(id=1, call_time=0.0, src=0, target=5).to_snapshot()
    onboard: list = []
    waiting = [up]
    boarded, overflows, pax, _ = SmartDestinationDispatchAllocator()._board_at_floor(
        snap, 0, Direction.IDLE, 0, 0.0, onboard, waiting
    )
    assert (boarded, overflows, pax, onboard, waiting) == (1, 0, 1, [up], [])


def test_optimal_dd_sector_rule_ignores_trips_to_the_basement() -> None:
    cfg = SimulationConfig(building=BuildingConfig(min_floor=-2, max_floor=10))
    alloc = OptimalDDAllocator()
    alloc.on_simulation_start(cfg)
    alloc._regime = "up_peak"
    snap = _snapshot(cfg)
    down = CallRequest(id=1, call_time=0.0, src=0, target=-2).to_snapshot()
    assert alloc._sector_adjustment(snap.elevators[0], down, snap) == 0.0


def test_optimal_dd_does_not_park_a_car_already_near_its_target() -> None:
    cfg = SimulationConfig(elevators=ElevatorsConfig(count=2, initial_floors=[0, 14]))
    alloc = OptimalDDAllocator(idle_park_delay_s=0.0)
    alloc.on_simulation_start(cfg)
    snap = _snapshot(cfg)
    alloc._regime = "down_peak"
    alloc._idle_since_s = {0: 0.0, 1: 0.0}
    targets = alloc.get_idle_parking_targets(snap)
    assert targets is not None and 0 in targets
    near = {i: f for i, f in enumerate([targets[0], 14])}
    parked = SimulationConfig(
        elevators=ElevatorsConfig(count=2, initial_floors=list(near.values()))
    )
    alloc._last_park_cmd_s.clear()
    assert 0 not in (alloc.get_idle_parking_targets(_snapshot(parked)) or {})


def test_optimal_dd_turnaround_keeps_default_when_directions_match() -> None:
    cfg = SimulationConfig(elevators=ElevatorsConfig(count=1))
    building = Building(cfg)
    elev = building.elevators[0]
    elev.assign_call(CallRequest(id=1, call_time=99.0, src=2, target=6))
    alloc = OptimalDDAllocator(enable_turnaround_override=True)
    alloc.on_simulation_start(cfg)
    snap = building.to_snapshot(100.0)
    same_way = CallRequest(id=2, call_time=100.0, src=3, target=7).to_snapshot()
    assert alloc._build_early_turnaround_queue(snap.elevators[0], same_way, snap) is None


# --- command line ----------------------------------------------------------------------------


def test_cli_helpers_and_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert format_benchmark_table([]) == "No benchmark results."
    assert _expand_allocator_specs(["scan,,fcfs"]) == ["scan", "fcfs"]
    monkeypatch.chdir(tmp_path)
    assert _load_config(None, None) == SimulationConfig()


@pytest.mark.parametrize("module", ["elevator_sim.cli", "elevator_sim.web.__main__"])
def test_modules_run_as_scripts(
    module: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "--help"])
    monkeypatch.delitem(sys.modules, module)
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module(module, run_name="__main__")
    assert exc_info.value.code == 0
    assert "usage" in capsys.readouterr().out


def test_pick_port_returns_requested_port_when_host_cannot_bind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Unbindable:
        def __enter__(self):
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def bind(self, _address: object) -> None:
            raise OSError("cannot bind")

    fake = SimpleNamespace(AF_INET=0, SOCK_STREAM=0, socket=lambda *_a: _Unbindable())
    monkeypatch.setattr(web_main, "socket", fake)
    assert web_main.pick_port("127.0.0.1", 8123) == 8123
