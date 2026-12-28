import csv
import io
import json
import threading
import time
import warnings
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from elevator_sim.core.config import SimulationConfig
from elevator_sim.core.engine import SimulationEngine
from elevator_sim.generator import RequestGenerator
from elevator_sim.hardware import (
    NUS_RX_CHAR_UUID,
    NUS_TX_CHAR_UUID,
    BleUartTransport,
    ESP32Allocator,
    ESP32HardwareConfig,
    create_esp32_allocator,
)
from scripts.esp32_emulator import choose_elevator

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


def _start_esp32_http_twin(
    *, fail_after_calls: int | None = None
) -> tuple[ThreadingHTTPServer, int]:
    state = {"calls": 0}
    lock = threading.Lock()

    class _TwinHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = json.dumps(
                    {"status": "ok", "algo": "esp32_optimal_dd", "alloc_count": state["calls"]}
                ).encode("utf-8")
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
            if self.path != "/allocate":
                self.send_response(404)
                self.end_headers()
                return

            with lock:
                state["calls"] += 1
                call_num = state["calls"]

            if fail_after_calls is not None and call_num > fail_after_calls:
                self.send_response(503)
                self.end_headers()
                return

            payload = json.loads(raw.decode("utf-8"))
            chosen_id = choose_elevator(payload)
            reply = json.dumps(
                {
                    "req_id": payload["req"]["id"],
                    "elevator_id": chosen_id,
                    "stop_queue_override": None,
                    "algo": "esp32_optimal_dd",
                    "device_us": 280,
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _TwinHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, int(server.server_address[1])


class _BleDeviceTwinClient:
    def __init__(self) -> None:
        self.connected = False
        self.notify_cb: Callable[[Any, bytearray], None] | None = None
        self._rx_buf = bytearray()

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
        self._rx_buf.extend(data)
        while b"\n" in self._rx_buf:
            line, rest = self._rx_buf.split(b"\n", 1)
            self._rx_buf = bytearray(rest)
            msg = json.loads(line.decode("utf-8"))
            if msg.get("cmd") == "ping":
                out = b'{"status":"ok","algo":"esp32_optimal_dd"}\n'
            else:
                chosen = choose_elevator(msg)
                out = (
                    json.dumps(
                        {
                            "req_id": msg["req"]["id"],
                            "elevator_id": chosen,
                            "stop_queue_override": None,
                            "algo": "esp32_optimal_dd",
                            "device_us": 340,
                        }
                    ).encode("utf-8")
                    + b"\n"
                )
            assert self.notify_cb is not None
            for i in range(0, len(out), 29):
                self.notify_cb(char_uuid, bytearray(out[i : i + 29]))


def _assert_item10_conservation(csv_text: str, total_pax: int, req_count: int) -> None:
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    call_rows = [r for r in rows if r["event_type"] == "CALL"]
    stop_rows = [r for r in rows if r["event_type"] == "STOP"]
    assert len(call_rows) == req_count
    times = [float(r["time_s"]) for r in rows]
    assert times == sorted(times)
    assert sum(int(r["boarded"]) for r in stop_rows) == total_pax
    assert sum(int(r["alighted"]) for r in stop_rows) == total_pax


def test_esp32_http_loopback_end_to_end_completes_heavy_wave_and_item10_csv() -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    cfg_90 = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"duration_s": 90.0})})
    reqs = RequestGenerator(cfg_90).generate()
    total_pax = sum(r.passenger_count for r in reqs)

    server, port = _start_esp32_http_twin()
    alloc = create_esp32_allocator(
        ESP32HardwareConfig(
            transport="wifi_http",
            host="127.0.0.1",
            port=port,
            timeout_ms=500.0,
            fallback_on_error=False,
        )
    )
    try:
        assert alloc.health_check()["status"] == "ok"
        engine = SimulationEngine(cfg_90, alloc, reqs)
        res = engine.run_headless()
        assert res.unserved_requests == 0
        assert res.completed_requests == res.total_requests == len(reqs)
        tel = alloc.get_telemetry()
        assert tel["hardware_hits"] == len(reqs)
        assert tel["fallback_count"] == 0
        assert tel["last_device_algo"] == "esp32_optimal_dd"
        _assert_item10_conservation(engine.recorder.to_item10_csv_string(), total_pax, len(reqs))
    finally:
        alloc.close()
        server.shutdown()
        server.server_close()


def test_esp32_mid_run_disconnect_falls_back_with_zero_stranding_and_bounded_runtime() -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "default_building.json")
    cfg_90 = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"duration_s": 90.0})})
    reqs = RequestGenerator(cfg_90).generate()
    total_pax = sum(r.passenger_count for r in reqs)
    assert len(reqs) > 25

    server, port = _start_esp32_http_twin(fail_after_calls=15)
    alloc = create_esp32_allocator(
        ESP32HardwareConfig(
            transport="wifi_http",
            host="127.0.0.1",
            port=port,
            timeout_ms=100.0,
            fallback_on_error=True,
            circuit_breaker_threshold=3,
            circuit_breaker_cooldown_s=10.0,
        )
    )
    try:
        t0 = time.perf_counter()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            engine = SimulationEngine(cfg_90, alloc, reqs)
            res = engine.run_headless()
        elapsed_s = time.perf_counter() - t0
        assert elapsed_s < 10.0
        assert res.unserved_requests == 0
        assert res.completed_requests == len(reqs)
        tel = alloc.get_telemetry()
        assert tel["hardware_hits"] == 15
        assert tel["fallback_count"] == len(reqs) - 15
        assert tel["circuit_open_skips"] > 0
        _assert_item10_conservation(engine.recorder.to_item10_csv_string(), total_pax, len(reqs))
    finally:
        alloc.close()
        server.shutdown()
        server.server_close()


def test_esp32_ble_in_process_hil_simulation_parity() -> None:
    cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    cfg_60 = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"duration_s": 60.0})})
    reqs = RequestGenerator(cfg_60).generate()
    total_pax = sum(r.passenger_count for r in reqs)

    hw_cfg = ESP32HardwareConfig(
        transport="ble_uart",
        ble_chunk_bytes=48,
        timeout_ms=500.0,
        fallback_on_error=False,
    )
    twin_client = _BleDeviceTwinClient()
    transport = BleUartTransport(hw_cfg, client_factory=lambda _a, _n: twin_client)
    alloc = ESP32Allocator(config=hw_cfg, transport=transport)
    try:
        assert alloc.health_check()["status"] == "ok"
        engine = SimulationEngine(cfg_60, alloc, reqs)
        res = engine.run_headless()
        assert res.unserved_requests == 0
        assert res.completed_requests == len(reqs)
        tel = alloc.get_telemetry()
        assert tel["hardware_hits"] == len(reqs)
        assert tel["fallback_count"] == 0
        _assert_item10_conservation(engine.recorder.to_item10_csv_string(), total_pax, len(reqs))
    finally:
        alloc.close()


def test_cli_resolves_and_runs_esp32_wifi_against_loopback_server(tmp_path: Path) -> None:
    from elevator_sim import cli

    server, port = _start_esp32_http_twin()
    out_json = tmp_path / "bench.json"
    out_logs = tmp_path / "logs"
    try:
        rc = cli.main(
            [
                "--config",
                str(CONFIGS_DIR / "stress_small_2elev.json"),
                "--allocator",
                "smart_dd,esp32",
                "--esp32-transport",
                "wifi_http",
                "--esp32-host",
                "127.0.0.1",
                "--esp32-port",
                str(port),
                "--esp32-timeout-ms",
                "500",
                "--out-json",
                str(out_json),
                "--out-log",
                str(out_logs),
            ]
        )
        assert rc == 0
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        names = [item["algorithm_name"] for item in payload["results"]]
        assert names == ["SmartDestinationDispatchAllocator", "ESP32HardwareAllocator"]
        assert all(item["unserved_requests"] == 0 for item in payload["results"])
        assert (out_logs / "esp32hardwareallocator_item10.csv").is_file()
    finally:
        server.shutdown()
        server.server_close()
