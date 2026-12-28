"""Failure handling in the ESP32 transports, the wire format and the web session."""

import asyncio
import json
import warnings
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from elevator_sim.allocators import (
    AlgorithmExecutionError,
    AlgorithmTimeoutError,
    FCFSAllocator,
)
from elevator_sim.core import CallRequest, SimulationConfig
from elevator_sim.core.building import Building
from elevator_sim.hardware import BleUartTransport, ESP32Allocator, ESP32HardwareConfig
from elevator_sim.hardware import ble_transport as ble_mod
from elevator_sim.hardware.errors import (
    HardwareDependencyError,
    HardwareProtocolError,
    HardwareTimeoutError,
    HardwareTransportError,
)
from elevator_sim.hardware.transports import (
    WifiHttpTransport,
    _decode_json_dict,
    _percentile_sorted,
)
from elevator_sim.hardware.wire import decode_allocation_response
from elevator_sim.web import SimulationSession, create_app
from elevator_sim.web.schemas import ESP32RegisterRequest

# --- WiFi transport --------------------------------------------------------------------------


def _wifi(handler: Any) -> WifiHttpTransport:
    client = httpx.Client(base_url="http://esp32", transport=httpx.MockTransport(handler))
    return WifiHttpTransport(ESP32HardwareConfig(), http_client=client)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(503), HardwareTransportError),
        (httpx.Response(200, text="not json"), HardwareProtocolError),
        (httpx.Response(200, json=[1]), HardwareProtocolError),
    ],
)
def test_wifi_health_rejects_bad_responses(
    response: httpx.Response, error: type[Exception]
) -> None:
    with pytest.raises(error):
        _wifi(lambda _req: response).health_check(1.0)


def test_wifi_connection_errors_become_transport_errors() -> None:
    def _refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    transport = _wifi(_refuse)
    with pytest.raises(HardwareTransportError, match="health probe failed"):
        transport.health_check(1.0)
    with pytest.raises(HardwareTransportError, match="allocate failed"):
        transport.request_allocation(b"{}", 1.0)


def test_frame_decoding_and_percentile() -> None:
    for raw in (b"\xff", b"{", b"[1]"):
        with pytest.raises(HardwareProtocolError):
            _decode_json_dict(raw)
    assert _percentile_sorted([1.0, 2.0, 3.0], 50.0) == 2.0


def test_wire_response_validation() -> None:
    with pytest.raises(HardwareProtocolError, match="elevator_count"):
        decode_allocation_response("{}", elevator_count=0)
    with pytest.raises(HardwareProtocolError, match="UTF-8"):
        decode_allocation_response(b"\xff", elevator_count=2)
    with pytest.raises(HardwareProtocolError, match="stop_queue_override"):
        decode_allocation_response(
            '{"elevator_id": 1, "stop_queue_override": "3"}', elevator_count=2
        )
    decision, _ = decode_allocation_response('{"elevator_id": 1}', elevator_count=2)
    assert decision.elevator_id == 1


# --- BLE transport ---------------------------------------------------------------------------


class _BleClient:
    """In-memory BLE client; set an attribute to an exception to make that call fail."""

    def __init__(self) -> None:
        self.is_connected = False
        self.reply = b'{"status":"ok"}\n'
        self.connect_error: Exception | None = None
        self.write_error: Exception | None = None
        self.disconnect_error: Exception | None = None
        self.notify: Any = None

    async def connect(self) -> None:
        if self.connect_error:
            raise self.connect_error
        self.is_connected = True

    async def disconnect(self) -> None:
        if self.disconnect_error:
            raise self.disconnect_error

    async def start_notify(self, _uuid: str, callback: Any) -> None:
        self.notify = callback

    async def write_gatt_char(self, _uuid: str, _data: bytes, response: bool = False) -> None:
        if self.write_error:
            raise self.write_error
        self.notify(None, bytearray(self.reply))


@pytest.fixture
def ble():
    client = _BleClient()
    cfg = ESP32HardwareConfig(transport="ble_uart")
    transport = BleUartTransport(cfg, client_factory=lambda *_a: client)
    yield client, transport
    transport.close()


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (HardwareDependencyError("no bleak"), HardwareDependencyError),
        (HardwareTimeoutError("slow"), HardwareTimeoutError),
        (OSError("radio off"), HardwareTransportError),
    ],
)
def test_ble_connect_failures(ble, raised: Exception, expected: type[Exception]) -> None:
    client, transport = ble
    client.connect_error = raised
    with pytest.raises(expected):
        transport.connect()


def test_ble_exchange_failures(ble, monkeypatch: pytest.MonkeyPatch) -> None:
    client, transport = ble
    with pytest.raises(HardwareTransportError, match="not connected"):
        transport._exchange_ndjson(b"{}", 1.0)

    assert transport.request_allocation(b"{}", 1.0) == b'{"status":"ok"}'  # connects by itself

    client.reply = b"x" * (ble_mod._MAX_RX_FRAME_BYTES + 1) + b"\n"
    with pytest.raises(HardwareProtocolError, match="maximum frame size"):
        transport.request_allocation(b"{}", 1.0)

    # Unterminated garbage is dropped instead of growing without limit
    client.notify(None, bytearray(b"x" * (ble_mod._MAX_RX_FRAME_BYTES + 1)))
    assert not transport._rx_buffer

    client.write_error = OSError("link lost")
    with pytest.raises(HardwareTransportError, match="write failed"):
        transport.request_allocation(b"{}", 1.0)

    client.write_error = None
    client.reply = b"{}\n"
    clock = iter([0.0, 0.0, 5.0])  # writing alone used up the whole budget
    monkeypatch.setattr(ble_mod, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    with pytest.raises(HardwareTimeoutError, match="timed out"):
        transport.request_allocation(b"{}", 1.0)


def test_ble_close_survives_failing_disconnect_and_stopped_worker_refuses_work(ble) -> None:
    client, transport = ble
    transport.connect()
    worker = transport._worker
    client.disconnect_error = OSError("gone")
    transport.close()
    coro = client.disconnect()
    with pytest.raises(HardwareTransportError, match="closed"):
        worker.run(coro, timeout_s=1.0)
    coro.close()


# --- ESP32 allocator -------------------------------------------------------------------------


class _FailingTransport:
    transport_name = "wifi_http"

    def __init__(self, error: Exception) -> None:
        self.error = error

    def connect(self) -> None:
        raise self.error

    def close(self) -> None:
        return None

    def request_allocation(self, _payload: bytes, timeout_s: float) -> bytes:
        raise self.error


def test_esp32_connect_failure_warns_or_raises() -> None:
    cfg = SimulationConfig()
    lenient = ESP32Allocator(transport=_FailingTransport(OSError("down")))
    with pytest.warns(RuntimeWarning, match="fallback"):
        lenient.on_simulation_start(cfg)
    assert "down" in lenient.get_telemetry()["last_error"]
    strict = ESP32Allocator(
        config=ESP32HardwareConfig(fallback_on_error=False),
        transport=_FailingTransport(OSError("down")),
    )
    with pytest.raises(AlgorithmExecutionError, match="Failed to connect"):
        strict.on_simulation_start(cfg)


@pytest.mark.parametrize(
    ("raised", "expected"),
    [(TimeoutError("late"), AlgorithmTimeoutError), (OSError("down"), AlgorithmExecutionError)],
)
def test_esp32_strict_mode_raises(raised: Exception, expected: type[Exception]) -> None:
    alloc = ESP32Allocator(
        config=ESP32HardwareConfig(fallback_on_error=False),
        transport=_FailingTransport(raised),
    )
    snap = Building(SimulationConfig()).to_snapshot(0.0)
    with pytest.raises(expected):
        alloc.allocate(CallRequest(id=1, call_time=0.0, src=0, target=3).to_snapshot(), snap)


def test_esp32_builds_ble_transport_from_config() -> None:
    alloc = ESP32Allocator(config=ESP32HardwareConfig(transport="ble_uart"))
    assert isinstance(alloc._transport, BleUartTransport)
    alloc.close()


# --- web session and API ---------------------------------------------------------------------


@pytest.fixture
def session():
    s = SimulationSession()
    yield s
    s.close()


def test_slow_subscriber_loses_oldest_frames_only(session: SimulationSession) -> None:
    queue = session.subscribe()
    for n in range(queue.maxsize + 2):
        session._publish({"n": n})
    received = [queue.get_nowait()["n"] for _ in range(queue.qsize())]
    assert received == list(range(2, queue.maxsize + 2))


def test_same_plugin_uploaded_twice_gets_unique_ids(session: SimulationSession) -> None:
    async def _upload() -> list[str]:
        code = b"def allocate(request, building):\n    return 0\n"
        return [(await session.upload_allocator("mine.py", code)).id for _ in range(3)]

    assert asyncio.run(_upload()) == ["upload_mine", "upload_mine_2", "upload_mine_3"]


def test_step_after_completion_stops_playback(session: SimulationSession) -> None:
    session.engine.reset([])
    session.engine.is_finished = True
    session.is_playing = True
    asyncio.run(session.step_seconds(1.0))
    assert session.is_playing is False


class _FailsToStart(FCFSAllocator):
    closed = 0

    def on_simulation_start(self, config: SimulationConfig) -> None:
        raise AlgorithmExecutionError("cannot start")

    def close(self) -> None:
        type(self).closed += 1


def test_failed_hardware_registration_rolls_back(session: SimulationSession) -> None:
    request = ESP32RegisterRequest()

    async def _register(factory: Any) -> Any:
        return await session.register_esp32_allocator(request, allocator_factory=factory)

    with pytest.raises(AlgorithmExecutionError):
        asyncio.run(_register(_FailsToStart))
    assert "esp32" not in session._allocators
    assert session.active_allocator_id == "optimal_dd"
    assert _FailsToStart.closed == 2  # the probe and the rejected instance

    assert asyncio.run(_register(FCFSAllocator)).detail == "Registered"
    working = session._allocators["esp32"]
    with pytest.raises(AlgorithmExecutionError):
        asyncio.run(_register(_FailsToStart))
    assert session._allocators["esp32"] is working


def test_api_maps_allocator_failures_to_http_400(
    session: SimulationSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _fail(*_args: Any) -> None:
        raise AlgorithmExecutionError("broken")

    monkeypatch.setattr(session, "register_esp32_allocator", _fail)
    monkeypatch.setattr(session, "run_benchmark", _fail)
    with TestClient(create_app(session=session)) as client:
        assert client.post("/api/allocators/esp32", json={}).status_code == 400
        assert client.post("/api/benchmark").status_code == 400
        blank = client.post("/api/benchmark", json={"allocator_ids": [" "]})
        assert blank.status_code == 422


def test_websocket_cleans_up_on_early_disconnect_and_internal_error(
    session: SimulationSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _gone() -> dict[str, Any]:
        raise WebSocketDisconnect(1001)

    async def _crash(_seconds: float) -> None:
        raise RuntimeError("engine crashed")

    with TestClient(create_app(session=session)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(session, "get_frame_payload", _gone)
            with client.websocket_connect("/ws/sim"):
                pass
        assert not session._subscribers

        monkeypatch.setattr(session, "step_seconds", _crash)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pytest.raises(RuntimeError, match="engine crashed"):
                with client.websocket_connect("/ws/sim") as ws:
                    ws.receive_json()
                    ws.send_text(json.dumps({"cmd": "step"}))
                    ws.receive_json()
                    ws.receive_json()
        assert not session._subscribers
