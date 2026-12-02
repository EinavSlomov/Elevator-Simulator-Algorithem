import asyncio
from pathlib import Path

import pytest

from elevator_sim.allocators import AlgorithmLoadError
from elevator_sim.core import SimulationConfig
from elevator_sim.generator import RequestGenerator, requests_to_csv_string
from elevator_sim.web.session import SimulationSession

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


def test_session_config_generate_and_requests_upload_lifecycle() -> None:
    async def _run() -> None:
        session = SimulationSession()
        try:
            frame0 = await session.get_frame_payload()
            assert frame0["t"] == 0.0
            assert frame0["active_allocator_id"] == "optimal_dd"
            assert frame0["building"]["elevator_count"] == session.config.elevators.count

            small_cfg = SimulationConfig.from_json_file(
                CONFIGS_DIR / "stress_small_2elev.json"
            )
            await session.set_config(small_cfg.model_dump())
            frame1 = await session.get_frame_payload()
            assert frame1["building"]["elevator_count"] == 2
            assert frame1["building"]["max_floor"] == 9
            assert frame1["t"] == 0.0

            gen_resp = await session.generate_requests()
            assert gen_resp.config_hash == small_cfg.config_hash()
            assert gen_resp.request_count == len(session.requests)

            # Upload compact Ex3 CSV stream
            csv_text = "time,src,target\n0.5,0,4\n2.0,6,0\n"
            up_resp = await session.load_uploaded_requests(
                "custom.csv", csv_text.encode("utf-8")
            )
            assert up_resp.request_count == 2

            with pytest.raises(ValueError):
                await session.load_uploaded_requests("bad.txt", b"hello")
        finally:
            session.close()

    asyncio.run(_run())


def test_session_allocator_upload_select_and_benchmark_isolation() -> None:
    async def _run() -> None:
        session = SimulationSession(
            initial_config=SimulationConfig.from_json_file(
                CONFIGS_DIR / "stress_small_2elev.json"
            )
        )
        try:
            good_plugin = (
                b"from elevator_sim.allocators import Allocator\n\n"
                b"class SessionPlugin(Allocator):\n"
                b"    name = 'SessionPlugin'\n"
                b"    version = '1.0'\n"
                b"    def allocate(self, req, bldg):\n"
                b"        return req.id % len(bldg.elevators)\n"
            )
            info = await session.upload_allocator("session_plugin.py", good_plugin)
            assert info.source == "uploaded"
            assert info.name == "SessionPlugin"

            bad_plugin = b"def allocate(req:\n    return 0\n"
            with pytest.raises(AlgorithmLoadError):
                await session.upload_allocator("broken.py", bad_plugin)

            selected = await session.select_allocator(info.id)
            assert selected.id == info.id
            assert session.active_allocator_id == info.id

            with pytest.raises(KeyError):
                await session.select_allocator("missing_id")

            # Advance live playback slightly, then run benchmark without corrupting live clock
            await session.step_seconds(1.0)
            t_live_before = (await session.get_frame_payload())["t"]
            assert t_live_before == pytest.approx(1.0, abs=1e-6)

            bench = await session.run_benchmark(["fcfs", "smart_dd", info.id])
            assert bench.request_count == len(session.requests)
            assert len(bench.results) == 3
            assert all(r["unserved_requests"] == 0 for r in bench.results)
            mean_totals = [r["avg_total_time_s"] for r in bench.results]
            assert mean_totals == sorted(mean_totals)

            assert (await session.get_frame_payload())["t"] == pytest.approx(
                t_live_before, abs=1e-6
            )
        finally:
            session.close()

    asyncio.run(_run())


def test_session_playback_50x_step_kiosk_reset_and_csv_export() -> None:
    async def _run() -> None:
        cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
        # Short synthetic stream for quick end-to-end playback drain check
        short_cfg = cfg.model_copy(
            update={"traffic": cfg.traffic.model_copy(update={"duration_s": 5.0})}
        )
        reqs = RequestGenerator(short_cfg).generate(seed=101)
        assert requests_to_csv_string(reqs)

        session = SimulationSession(initial_config=short_cfg)
        sub_q = session.subscribe()
        try:
            kiosk = await session.handle_kiosk_call(src=0, target=7, passenger_count=2)
            assert kiosk["type"] == "kiosk_assignment"
            assert 0 <= kiosk["assigned_elevator_id"] < 2

            await session.set_speed(50.0)
            await session.play()
            for _ in range(100):
                await session.advance_playback(0.04)
                if not session.is_playing:
                    break
            assert session.engine.is_finished
            assert not session.is_playing

            csv_log = await session.export_item10_csv()
            assert csv_log.startswith("event_type,time_s,")
            assert "CALL," in csv_log
            assert "STOP," in csv_log

            req_json = await session.export_requests_dict()
            assert req_json["request_count"] == len(session.requests)
            cfg_json = await session.export_config_json()
            assert '"random_seed"' in cfg_json

            # Session-level ValueError must not emit duplicate error frames onto sub_q
            while not sub_q.empty():
                sub_q.get_nowait()
            with pytest.raises(ValueError):
                await session.handle_kiosk_call(src=999, target=0, passenger_count=1)
            assert sub_q.empty()

            await session.reset()
            reset_frame = await session.get_frame_payload()
            assert reset_frame["t"] == 0.0
            assert not sub_q.empty()
        finally:
            session.unsubscribe(sub_q)
            session.close()

    asyncio.run(_run())


def test_session_register_esp32_allocator_and_telemetry_lifecycle() -> None:
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from elevator_sim.web.schemas import ESP32RegisterRequest

    class _Twin(BaseHTTPRequestHandler):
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
            n = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n)
            if self.path == "/allocate":
                req = json.loads(raw.decode("utf-8"))
                out = json.dumps(
                    {
                        "req_id": req["req"]["id"],
                        "elevator_id": 0,
                        "algo": "esp32_smart_dd",
                        "device_us": 220,
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Twin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = int(server.server_address[1])

    async def _run() -> None:
        cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
        short_cfg = cfg.model_copy(
            update={"traffic": cfg.traffic.model_copy(update={"duration_s": 5.0})}
        )
        session = SimulationSession(initial_config=short_cfg)
        try:
            status = await session.register_esp32_allocator(
                ESP32RegisterRequest(
                    transport="wifi_http",
                    host="127.0.0.1",
                    port=port,
                    timeout_ms=500.0,
                    select_immediately=True,
                )
            )
            assert status.registered is True
            assert status.allocator_id == "esp32"
            assert status.health_ok is True

            listing = await session.list_allocators()
            hw_entries = [item for item in listing.allocators if item.id == "esp32"]
            assert len(hw_entries) == 1
            assert hw_entries[0].source == "hardware"
            assert listing.active_allocator_id == "esp32"

            kiosk = await session.handle_kiosk_call(src=0, target=7, passenger_count=1)
            assert kiosk["assigned_elevator_id"] == 0
            frame = await session.get_frame_payload()
            assert frame["hardware_telemetry"] is not None
            assert frame["hardware_telemetry"]["hardware_hits"] >= 1

            # Failed strict registration preserves existing active engine and allocator
            with pytest.raises(ValueError, match="bad hw init"):
                await session.register_esp32_allocator(
                    ESP32RegisterRequest(
                        allocator_id="bad_esp32",
                        transport="wifi_http",
                        host="127.0.0.1",
                        port=65432,
                        timeout_ms=50.0,
                        fallback_on_error=False,
                        select_immediately=True,
                    ),
                    allocator_factory=lambda: (_ for _ in ()).throw(ValueError("bad hw init")),
                )
            assert (await session.list_allocators()).active_allocator_id == "esp32"

            # Offline fallback registration reports connected=False until a hit succeeds
            offline = await session.register_esp32_allocator(
                ESP32RegisterRequest(
                    allocator_id="esp32",
                    transport="wifi_http",
                    host="127.0.0.1",
                    port=65432,
                    timeout_ms=50.0,
                    fallback_on_error=True,
                    select_immediately=True,
                )
            )
            assert offline.health_ok is False
            assert offline.telemetry is not None
            assert offline.telemetry["connected"] is False
        finally:
            session.close()
            server.shutdown()
            server.server_close()

    asyncio.run(_run())
