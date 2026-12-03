"""Unit tests for loader fault handling, BLE/ESP32 hardware edge cases, and frontend integrity."""

from __future__ import annotations

import re
import sys
import time
import types
from pathlib import Path

import pytest

from elevator_sim.allocators.base import (
    AlgorithmExecutionError,
    AlgorithmTimeoutError,
    AllocationDecision,
    Allocator,
)
from elevator_sim.allocators.baselines import NearestElevatorAllocator
from elevator_sim.allocators.loader import ProtectedAllocator
from elevator_sim.core import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
    SimulationConfig,
)
from elevator_sim.hardware.ble_transport import _default_ble_client_factory
from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import HardwareTransportError
from elevator_sim.hardware.esp32_allocator import ESP32Allocator
from elevator_sim.hardware.transports import HardwareTransport


def _dummy_building() -> BuildingSnapshot:
    elev = ElevatorSnapshot(
        id=0,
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
    return BuildingSnapshot(
        current_time_s=0.0,
        min_floor=0,
        max_floor=10,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=(elev,),
        active_waiting_count=0,
        config_summary={},
    )


def _dummy_req() -> CallRequestSnapshot:
    return CallRequestSnapshot(
        id=1,
        call_time=0.0,
        src=0,
        target=5,
        direction=Direction.UP,
        passenger_count=1,
        weight_kg=75.0,
        assigned_elevator_id=None,
        state=CallState.PENDING,
    )


def test_guarded_allocator_start_and_tick_fault_branches() -> None:
    class _FaultyHookAlloc(Allocator):
        def __init__(self, mode: str) -> None:
            self.mode = mode

        def on_simulation_start(self, config: SimulationConfig) -> None:
            if self.mode == "start_timeout":
                time.sleep(0.15)
            elif self.mode == "start_err":
                raise RuntimeError("start boom")

        def on_tick(self, building: BuildingSnapshot) -> None:
            if self.mode == "tick_timeout":
                time.sleep(0.15)
            elif self.mode == "tick_err":
                raise RuntimeError("tick boom")

        def allocate(
            self,
            request: CallRequestSnapshot,
            building: BuildingSnapshot,
        ) -> AllocationDecision:
            return AllocationDecision(elevator_id=0)

    cfg = SimulationConfig()
    bldg = _dummy_building()

    # Fallback active (abort_on_error=False): faults are recorded instead of crashing
    for mode in ("start_timeout", "start_err"):
        g = ProtectedAllocator(
            _FaultyHookAlloc(mode),
            timeout_ms=20.0,
            fallback=NearestElevatorAllocator(),
            abort_on_error=False,
        )
        g.on_simulation_start(cfg)
        assert len(g.faults) >= 1

    for mode in ("tick_timeout", "tick_err"):
        g = ProtectedAllocator(
            _FaultyHookAlloc(mode),
            timeout_ms=20.0,
            fallback=NearestElevatorAllocator(),
            abort_on_error=False,
        )
        g.on_tick(bldg)
        assert len(g.faults) >= 1

    # Strict mode (abort_on_error=True): raises
    g_strict_start = ProtectedAllocator(
        _FaultyHookAlloc("start_timeout"),
        timeout_ms=20.0,
        abort_on_error=True,
    )
    with pytest.raises(AlgorithmTimeoutError):
        g_strict_start.on_simulation_start(cfg)

    g_strict_tick = ProtectedAllocator(
        _FaultyHookAlloc("tick_err"),
        timeout_ms=20.0,
        abort_on_error=True,
    )
    with pytest.raises(AlgorithmExecutionError, match="failed in on_tick"):
        g_strict_tick.on_tick(bldg)


@pytest.mark.parametrize("found_device", [True, False])
def test_ble_default_client_factory_with_mocked_bleak(
    monkeypatch: pytest.MonkeyPatch,
    found_device: bool,
) -> None:
    import asyncio

    events: list[str] = []

    class _FakeBleakClient:
        def __init__(self, target: object) -> None:
            self.target = target
            self.is_connected = False

        async def connect(self) -> None:
            self.is_connected = True
            events.append("connect")

        async def disconnect(self) -> None:
            self.is_connected = False
            events.append("disconnect")

        async def start_notify(self, char_uuid: str, cb: object) -> None:
            events.append(f"notify:{char_uuid}")

        async def write_gatt_char(
            self,
            char_uuid: str,
            data: bytes | bytearray,
            response: bool = False,
        ) -> None:
            events.append(f"write:{len(data)}")

    class _FakeBleakScanner:
        @staticmethod
        async def find_device_by_name(name: str, timeout: float = 5.0) -> object | None:
            return {"name": name} if found_device else None

    fake_bleak = types.ModuleType("bleak")
    fake_bleak.BleakClient = _FakeBleakClient  # type: ignore[attr-defined]
    fake_bleak.BleakScanner = _FakeBleakScanner  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "bleak", fake_bleak)

    # Direct address path
    direct = _default_ble_client_factory(address="AA:BB:CC:DD:EE:FF", device_name="ESP32")
    assert isinstance(direct, _FakeBleakClient)

    # Named scan path
    named = _default_ble_client_factory(address="", device_name="ESP32-Elev")

    async def _exercise() -> None:
        if found_device:
            await named.connect()
            assert named.is_connected is True
            await named.start_notify("rx", lambda *_: None)
            await named.write_gatt_char("tx", b"hello")
            await named.disconnect()
            assert named.is_connected is False
        else:
            with pytest.raises(HardwareTransportError, match="not found"):
                await named.connect()

    asyncio.run(_exercise())


def test_esp32_allocator_without_fallback_raises_on_transport_error() -> None:
    class _BrokenTransport(HardwareTransport):
        def health_check(self, timeout_s: float = 1.0) -> dict[str, object]:
            raise HardwareTransportError("offline")

        def allocate(self, payload: dict[str, object], timeout_s: float = 1.0) -> dict[str, object]:
            raise HardwareTransportError("offline")

        def close(self) -> None:
            pass

    cfg = ESP32HardwareConfig(
        transport="wifi_http",
        host="127.0.0.1",
        port=80,
        fallback_on_error=False,
        health_path="health",
    )
    assert cfg.health_path == "/health"
    alloc = ESP32Allocator(config=cfg, transport=_BrokenTransport())
    with pytest.raises(HardwareTransportError, match="offline"):
        alloc.health_check()
    with pytest.raises(AlgorithmExecutionError):
        alloc.allocate(_dummy_req(), _dummy_building())


def test_frontend_dom_ids_and_module_imports_are_consistent() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    frontend_dir = repo_root / "frontend"
    index_html = (frontend_dir / "index.html").read_text(encoding="utf-8")

    html_ids = set(re.findall(r'\bid="([^"]+)"', index_html))
    assert html_ids, "Expected DOM element IDs in frontend/index.html"

    # Verify all relative script/css references in index.html exist
    for attr_val in re.findall(r'(?:src|href)="((?:css|js|vendor)/[^"]+)"', index_html):
        assert (frontend_dir / attr_val).is_file(), f"Missing frontend asset: {attr_val}"

    # Verify every document.getElementById("...") in frontend/js/*.js exists in index.html
    js_dir = frontend_dir / "js"
    for js_file in sorted(js_dir.glob("*.js")):
        src = js_file.read_text(encoding="utf-8")
        for dom_id in re.findall(r'document\.getElementById\("([^"]+)"\)', src):
            assert dom_id in html_ids, (
                f"{js_file.name} references missing DOM id={dom_id!r} not found in index.html"
            )
        # Verify relative ES module imports resolve to existing files
        for imp_path in re.findall(r'from\s+"(\.[^"]+)"', src):
            resolved = (js_file.parent / imp_path).resolve()
            assert resolved.is_file(), f"{js_file.name} imports missing module: {imp_path}"

    # Verify key API endpoints & storage keys in scoreboard.js and kiosk.js
    scoreboard_js = (js_dir / "scoreboard.js").read_text(encoding="utf-8")
    for token in (
        "elevator_sim_saved_runs_v1",
        "/api/benchmark",
        "/api/export/comparison-bundle",
        "/api/allocators/esp32",
    ):
        assert token in scoreboard_js

    kiosk_js = (js_dir / "kiosk.js").read_text(encoding="utf-8")
    assert "Origin and destination floors must differ." in kiosk_js
