import asyncio
import json
import threading
import time
import warnings
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from elevator_sim.allocators import AlgorithmExecutionError, AlgorithmTimeoutError
from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.models import (
    BuildingSnapshot,
    CallRequestSnapshot,
    CallState,
    Direction,
    ElevatorSnapshot,
    ElevatorState,
)
from elevator_sim.hardware.ble_transport import NUS_RX_CHAR_UUID, NUS_TX_CHAR_UUID, BleUartTransport
from elevator_sim.hardware.config import ESP32HardwareConfig
from elevator_sim.hardware.errors import (
    HardwareDependencyError,
    HardwareTimeoutError,
    HardwareTransportError,
)
from elevator_sim.hardware.esp32_allocator import ESP32Allocator, create_esp32_allocator
from elevator_sim.hardware.transports import HardwareTelemetry, WifiHttpTransport


def _start_test_http_server() -> tuple[ThreadingHTTPServer, int]:
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = b'{"status":"ok","algo":"esp32_smart_dd"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            if self.path == "/slow":
                time.sleep(0.25)
                body = b'{"elevator_id":0}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/error500":
                self.send_response(500)
                self.end_headers()
                return
            if self.path == "/allocate":
                req = json.loads(raw.decode("utf-8"))
                resp = json.dumps(
                    {"req_id": req["req"]["id"], "elevator_id": 1, "algo": "loopback"}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, int(server.server_address[1])


class _MockBleClient:
    def __init__(self, *, slow_on_second: bool = False) -> None:
        self.connected = False
        self.notify_cb: Callable[[Any, bytearray], None] | None = None
        self.writes: list[bytes] = []
        self._rx_accum = bytearray()
        self._slow_on_second = slow_on_second
        self._req_count = 0

    @property
    def is_connected(self) -> bool:
        return self.connected

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def start_notify(
        self,
        char_uuid: str,
        callback: Callable[[Any, bytearray], None],
    ) -> None:
        assert char_uuid == NUS_TX_CHAR_UUID
        self.notify_cb = callback

    async def write_gatt_char(
        self,
        char_uuid: str,
        data: bytes | bytearray,
        response: bool = False,
    ) -> None:
        assert char_uuid == NUS_RX_CHAR_UUID
        self.writes.append(bytes(data))
        self._rx_accum.extend(data)
        while b"\n" in self._rx_accum:
            line, rest = self._rx_accum.split(b"\n", 1)
            self._rx_accum = bytearray(rest)
            self._req_count += 1
            msg = json.loads(line.decode("utf-8"))
            if msg.get("cmd") == "ping":
                reply = b'{"status":"ok","algo":"mock_ble"}\n'
            elif self._slow_on_second and self._req_count == 2:
                # Delay past caller timeout and only emit a partial fragment
                await asyncio.sleep(0.15)
                if self.notify_cb is not None:
                    self.notify_cb(char_uuid, bytearray(b'{"stale":'))
                return
            else:
                req_id = msg["req"]["id"]
                reply = json.dumps({"req_id": req_id, "elevator_id": 2}).encode("utf-8") + b"\n"

            assert self.notify_cb is not None
            for idx in range(0, len(reply), 11):
                self.notify_cb(char_uuid, bytearray(reply[idx : idx + 11]))


def test_hardware_telemetry_metrics() -> None:
    tel = HardwareTelemetry(transport_mode="wifi_http")
    tel.connected = True
    tel.record_hit(12.0, algo="esp32", device_us=300.0)
    tel.record_hit(24.0, algo="esp32", device_us=450.0)
    tel.record_fallback("timeout", "timed out")
    snap = tel.to_dict()
    assert snap["total_calls"] == 3
    assert snap["hardware_hits"] == 2
    assert snap["fallback_count"] == 1
    assert snap["timeout_count"] == 1
    assert snap["mean_rtt_ms"] == pytest.approx(18.0)
    assert snap["max_rtt_ms"] == pytest.approx(24.0)
    assert snap["last_error"] == "timed out"


def test_wifi_http_transport_round_trip_and_timeout_errors() -> None:
    server, port = _start_test_http_server()
    try:
        cfg = ESP32HardwareConfig(host="127.0.0.1", port=port, timeout_ms=200.0)
        transport = WifiHttpTransport(cfg)
        transport.connect()
        try:
            health = transport.health_check(timeout_s=1.0)
            assert health["status"] == "ok"
            resp_bytes = transport.request_allocation(b'{"req":{"id":7}}', timeout_s=1.0)
            assert json.loads(resp_bytes.decode("utf-8"))["elevator_id"] == 1
        finally:
            transport.close()

        slow_cfg = ESP32HardwareConfig(
            host="127.0.0.1", port=port, allocate_path="/slow", timeout_ms=50.0
        )
        slow_transport = WifiHttpTransport(slow_cfg)
        slow_transport.connect()
        try:
            with pytest.raises(HardwareTransportError) as exc_info:
                slow_transport.request_allocation(b'{"req":{"id":8}}', timeout_s=0.05)
            assert isinstance(exc_info.value, TimeoutError)
        finally:
            slow_transport.close()

        err_cfg = ESP32HardwareConfig(
            host="127.0.0.1", port=port, allocate_path="/error500", timeout_ms=200.0
        )
        err_transport = WifiHttpTransport(err_cfg)
        err_transport.connect()
        try:
            with pytest.raises(HardwareTransportError):
                err_transport.request_allocation(b'{"req":{"id":9}}', timeout_s=0.5)
        finally:
            err_transport.close()
    finally:
        server.shutdown()
        server.server_close()


def test_ble_uart_transport_chunks_reassembles_and_runs_inside_async_loop() -> None:
    mock_client = _MockBleClient(slow_on_second=True)
    cfg = ESP32HardwareConfig(transport="ble_uart", ble_chunk_bytes=24, timeout_ms=60.0)
    transport = BleUartTransport(cfg, client_factory=lambda _addr, _name: mock_client)
    transport.connect()
    try:
        assert transport.health_check(timeout_s=0.5)["status"] == "ok"
        assert all(len(chunk) <= 24 for chunk in mock_client.writes)

        # Call synchronously from inside an active asyncio event loop without crashing
        async def _inside_loop() -> bytes:
            payload = (
                b'{"v":"1.0","req":{"id":10,"t":1.0,"src":0,"tgt":5,"pax":1,"wt":75.0},'
                b'"bldg":{"t":1.0,"min_f":0,"max_f":10,"fh":3.5,"elevs":[]}}'
            )
            with pytest.raises(HardwareTransportError):
                transport.request_allocation(payload, timeout_s=0.04)
            await asyncio.sleep(0.18)
            return transport.request_allocation(
                b'{"v":"1.0","req":{"id":11,"t":2.0,"src":0,"tgt":6,"pax":1,"wt":75.0}}',
                timeout_s=0.5,
            )

        raw = asyncio.run(_inside_loop())
        decoded = json.loads(raw.decode("utf-8"))
        assert decoded["req_id"] == 11
        assert decoded["elevator_id"] == 2
    finally:
        transport.close()


def test_ble_uart_transport_missing_bleak_raises_dependency_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib

    real_import = importlib.import_module

    def _fake_import(name: str, package: str | None = None) -> Any:
        if name == "bleak":
            raise ImportError("bleak not installed")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", _fake_import)
    cfg = ESP32HardwareConfig(transport="ble_uart")
    transport = BleUartTransport(cfg)
    try:
        with pytest.raises(HardwareDependencyError):
            transport.connect()
    finally:
        transport.close()


class _ScriptedTransport:
    transport_name = "scripted"

    def __init__(self, handler: Callable[[bytes, float], bytes]) -> None:
        self._handler = handler
        self.call_count = 0
        self.connected = False

    def connect(self) -> None:
        self.connected = True

    def close(self) -> None:
        self.connected = False

    def health_check(self, timeout_s: float) -> dict[str, Any]:
        return {"status": "ok"}

    def request_allocation(self, payload_bytes: bytes, timeout_s: float) -> bytes:
        self.call_count += 1
        return self._handler(payload_bytes, timeout_s)


def _sample_snapshot_pair(req_id: int = 1) -> tuple[CallRequestSnapshot, BuildingSnapshot]:
    elevs = tuple(
        ElevatorSnapshot(
            id=idx,
            position_m=float(idx * 3.5),
            current_floor=idx,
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
        for idx in range(4)
    )
    req = CallRequestSnapshot(
        id=req_id,
        call_time=1.0,
        src=0,
        target=8,
        direction=Direction.UP,
        passenger_count=1,
        weight_kg=75.0,
        assigned_elevator_id=None,
        state=CallState.PENDING,
    )
    bldg = BuildingSnapshot(
        current_time_s=1.0,
        min_floor=0,
        max_floor=10,
        lobby_floor=0,
        floor_height_m=3.5,
        elevators=elevs,
        active_waiting_count=1,
        config_summary={},
    )
    return req, bldg


def test_esp32_allocator_valid_decision_records_rtt_and_metadata() -> None:
    def _ok(payload: bytes, _timeout: float) -> bytes:
        req = json.loads(payload.decode("utf-8"))
        return json.dumps(
            {
                "req_id": req["req"]["id"],
                "elevator_id": 2,
                "algo": "esp32_dd",
                "device_us": 450,
            }
        ).encode("utf-8")

    alloc = create_esp32_allocator(
        ESP32HardwareConfig(connect_on_start=True),
        transport=_ScriptedTransport(_ok),
    )
    alloc.on_simulation_start(SimulationConfig())
    req, bldg = _sample_snapshot_pair(req_id=1)
    dec = alloc.allocate(req, bldg)
    assert dec.elevator_id == 2
    tel = alloc.get_telemetry()
    assert tel["hardware_hits"] == 1
    assert tel["fallback_count"] == 0
    assert tel["last_rtt_ms"] >= 0.0
    assert tel["last_device_algo"] == "esp32_dd"
    assert tel["last_device_us"] == 450.0


def test_esp32_allocator_falls_back_on_timeout_protocol_and_oob_id() -> None:
    mode = {"step": 0}

    def _flaky(_payload: bytes, _timeout: float) -> bytes:
        mode["step"] += 1
        if mode["step"] == 1:
            raise HardwareTimeoutError("timed out")
        if mode["step"] == 2:
            return b"{corrupt"
        return b'{"elevator_id": 99}'

    alloc = ESP32Allocator(
        config=ESP32HardwareConfig(fallback_on_error=True, circuit_breaker_threshold=0),
        transport=_ScriptedTransport(_flaky),
    )
    alloc.on_simulation_start(SimulationConfig())
    with pytest.warns(RuntimeWarning):
        for i in (1, 2, 3):
            req, bldg = _sample_snapshot_pair(req_id=i)
            dec = alloc.allocate(req, bldg)
            assert 0 <= dec.elevator_id < 4

    tel = alloc.get_telemetry()
    assert tel["hardware_hits"] == 0
    assert tel["fallback_count"] == 3
    assert tel["timeout_count"] == 1
    assert tel["protocol_error_count"] == 2


def test_esp32_allocator_raises_when_fallback_disabled() -> None:
    def _timeout(_payload: bytes, _timeout: float) -> bytes:
        raise HardwareTimeoutError("boom timeout")

    alloc_to = ESP32Allocator(
        config=ESP32HardwareConfig(fallback_on_error=False),
        transport=_ScriptedTransport(_timeout),
    )
    alloc_to.on_simulation_start(SimulationConfig())
    req, bldg = _sample_snapshot_pair(req_id=1)
    with pytest.raises(AlgorithmTimeoutError):
        alloc_to.allocate(req, bldg)

    alloc_proto = ESP32Allocator(
        config=ESP32HardwareConfig(fallback_on_error=False),
        transport=_ScriptedTransport(lambda _p, _t: b"not-json"),
    )
    alloc_proto.on_simulation_start(SimulationConfig())
    with pytest.raises(AlgorithmExecutionError):
        alloc_proto.allocate(req, bldg)


def test_esp32_allocator_circuit_breaker_opens_and_recovers_after_cooldown() -> None:
    fake_now = [10.0]
    fail_flag = [True]

    def _toggle(payload: bytes, _timeout: float) -> bytes:
        if fail_flag[0]:
            raise HardwareTransportError("offline")
        req = json.loads(payload.decode("utf-8"))
        return json.dumps({"req_id": req["req"]["id"], "elevator_id": 1}).encode("utf-8")

    transport = _ScriptedTransport(_toggle)
    alloc = ESP32Allocator(
        config=ESP32HardwareConfig(
            fallback_on_error=True,
            circuit_breaker_threshold=3,
            circuit_breaker_cooldown_s=5.0,
        ),
        transport=transport,
        clock=lambda: fake_now[0],
    )
    alloc.on_simulation_start(SimulationConfig())

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for idx in (1, 2, 3):
            req, bldg = _sample_snapshot_pair(req_id=idx)
            alloc.allocate(req, bldg)
    assert transport.call_count == 3
    assert alloc.get_telemetry()["circuit_open"] is True

    # Within cooldown window: should skip transport completely
    fake_now[0] = 11.0
    req4, bldg4 = _sample_snapshot_pair(req_id=4)
    alloc.allocate(req4, bldg4)
    assert transport.call_count == 3
    assert alloc.get_telemetry()["circuit_open_skips"] == 1

    # Past cooldown window and device healthy again: probes and resets circuit
    fake_now[0] = 15.5
    fail_flag[0] = False
    req5, bldg5 = _sample_snapshot_pair(req_id=5)
    dec5 = alloc.allocate(req5, bldg5)
    assert dec5.elevator_id == 1
    assert transport.call_count == 4
    tel = alloc.get_telemetry()
    assert tel["circuit_open"] is False
    assert tel["hardware_hits"] == 1


def test_wifi_transport_connect_does_not_mark_telemetry_connected_without_hit() -> None:
    cfg = ESP32HardwareConfig(transport="wifi_http", host="127.0.0.1", port=65432)
    alloc = create_esp32_allocator(cfg)
    try:
        alloc.on_simulation_start(SimulationConfig())
        assert alloc.get_telemetry()["connected"] is False
    finally:
        alloc.close()


def test_ble_uart_shared_deadline_across_write_and_notify() -> None:
    class _SlowWriteAndReplyClient(_MockBleClient):
        async def write_gatt_char(
            self,
            char_uuid: str,
            data: bytes | bytearray,
            response: bool = False,
        ) -> None:
            self.writes.append(bytes(data))
            await asyncio.sleep(0.06)
            # Total 0.06 + 0.06 = 0.12s > 0.09s shared timeout
            if self.notify_cb is not None and b"\n" in data:
                async def _delayed() -> None:
                    await asyncio.sleep(0.06)
                    assert self.notify_cb is not None
                    self.notify_cb(char_uuid, bytearray(b'{"req_id":1,"elevator_id":0}\n'))

                asyncio.create_task(_delayed())

    cfg = ESP32HardwareConfig(transport="ble_uart", ble_chunk_bytes=256, timeout_ms=90.0)
    transport = BleUartTransport(cfg, client_factory=lambda _a, _n: _SlowWriteAndReplyClient())
    transport.connect()
    try:
        with pytest.raises(HardwareTimeoutError):
            transport.request_allocation(b'{"req":{"id":1}}', timeout_s=0.09)
    finally:
        transport.close()

