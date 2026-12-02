import contextlib
import json
from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient

from elevator_sim.core import SimulationConfig
from elevator_sim.web import SimulationSession, create_app

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"


@contextlib.contextmanager
def _make_client() -> Iterator[TestClient]:
    small_cfg = SimulationConfig.from_json_file(CONFIGS_DIR / "stress_small_2elev.json")
    short_cfg = small_cfg.model_copy(
        update={"traffic": small_cfg.traffic.model_copy(update={"duration_s": 10.0})}
    )
    session = SimulationSession(initial_config=short_cfg)
    app = create_app(session=session)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        session.close()


def test_rest_config_generate_upload_benchmark_and_exports() -> None:
    with _make_client() as client:
        assert client.get("/api/health").json() == {"status": "ok"}

        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        cfg_json = cfg_resp.json()
        assert cfg_json["elevators"]["count"] == 2

        # Invalid config returns 422
        bad_cfg = dict(cfg_json)
        bad_cfg["building"] = dict(cfg_json["building"], min_floor=10, max_floor=5)
        assert client.post("/api/config", json=bad_cfg).status_code == 422

        # Valid config update reinitializes session cleanly
        updated_cfg = dict(cfg_json)
        updated_cfg["simulation"] = dict(cfg_json["simulation"], random_seed=777)
        assert client.post("/api/config", json=updated_cfg).status_code == 200
        assert client.get("/api/config").json()["simulation"]["random_seed"] == 777

        # Generate traffic
        gen_resp = client.post("/api/generate")
        assert gen_resp.status_code == 200
        assert gen_resp.json()["request_count"] > 0

        # Upload Ex3 CSV requests
        csv_bytes = b"time,src,target\n0.5,0,4\n1.5,5,0\n"
        up_reqs = client.post(
            "/api/requests/upload",
            files={"file": ("bench.csv", csv_bytes, "text/csv")},
        )
        assert up_reqs.status_code == 200
        assert up_reqs.json()["request_count"] == 2

        # Invalid requests upload returns 400
        bad_reqs = client.post(
            "/api/requests/upload",
            files={"file": ("bad.csv", b"time,src,target\n0.5,3,3\n", "text/csv")},
        )
        assert bad_reqs.status_code == 400

        # List, upload, and select allocator
        allocs_resp = client.get("/api/allocators")
        assert allocs_resp.status_code == 200
        assert allocs_resp.json()["active_allocator_id"] == "optimal_dd"

        plugin_bytes = (
            b"from elevator_sim.allocators import Allocator\n\n"
            b"class ApiPlugin(Allocator):\n"
            b"    name = 'ApiPlugin'\n"
            b"    def allocate(self, req, bldg):\n"
            b"        return 0\n"
        )
        up_alloc = client.post(
            "/api/allocators/upload",
            files={"file": ("api_plugin.py", plugin_bytes, "text/x-python")},
        )
        assert up_alloc.status_code == 200
        plugin_id = up_alloc.json()["id"]

        bad_alloc = client.post(
            "/api/allocators/upload",
            files={"file": ("broken.py", b"def allocate(:\n", "text/x-python")},
        )
        assert bad_alloc.status_code == 400

        sel_resp = client.post("/api/allocators/select", json={"allocator_id": plugin_id})
        assert sel_resp.status_code == 200
        assert client.post(
            "/api/allocators/select", json={"allocator_id": "missing"}
        ).status_code == 404

        # Run multi-allocator benchmark
        bench_resp = client.post(
            "/api/benchmark",
            json={"allocator_ids": ["fcfs", "smart_dd", plugin_id]},
        )
        assert bench_resp.status_code == 200
        results = bench_resp.json()["results"]
        assert len(results) == 3
        assert all(r["unserved_requests"] == 0 for r in results)

        # Downloads (Item 10 CSV, requests JSON, config JSON)
        log_resp = client.get("/api/export/log")
        assert log_resp.status_code == 200
        assert log_resp.text.startswith("event_type,time_s,")

        req_dl = client.get("/api/export/requests")
        assert req_dl.status_code == 200
        assert json.loads(req_dl.text)["request_count"] == 2

        cfg_dl = client.get("/api/export/config")
        assert cfg_dl.status_code == 200
        assert json.loads(cfg_dl.text)["elevators"]["count"] == 2


def test_websocket_sim_stream_kiosk_step_play_pause_and_reset() -> None:
    with _make_client() as client:
        with client.websocket_connect("/ws/sim") as ws:
            init_frame = ws.receive_json()
            assert init_frame["type"] == "frame"
            assert init_frame["t"] == 0.0
            assert len(init_frame["elevators"]) == 2

            ws.send_json({"cmd": "kiosk_call", "src": 0, "target": 6, "passenger_count": 1})
            msg1 = ws.receive_json()
            msg2 = ws.receive_json()
            msgs = {msg1["type"]: msg1, msg2["type"]: msg2}
            assert "kiosk_assignment" in msgs
            assert "frame" in msgs
            assert 0 <= msgs["kiosk_assignment"]["assigned_elevator_id"] < 2

            ws.send_json({"cmd": "set_speed", "speed": 10.0})
            speed_frame = ws.receive_json()
            assert speed_frame["speed"] == 10.0

            ws.send_json({"cmd": "step"})
            step_frame = ws.receive_json()
            assert step_frame["t"] > 0.0

            ws.send_json({"cmd": "play"})
            play_frame = ws.receive_json()
            assert play_frame["is_playing"] is True

            ws.send_json({"cmd": "pause"})
            pause_frame = ws.receive_json()
            while pause_frame.get("is_playing") is True:
                pause_frame = ws.receive_json()
            assert pause_frame["is_playing"] is False

            # Invalid WS command surfaces clean error without closing socket
            ws.send_json({"cmd": "kiosk_call", "src": 3, "target": 3})
            err_msg = ws.receive_json()
            assert err_msg["type"] == "error"

            # Out-of-bounds kiosk_call hits session layer; must emit single error (no duplicate)
            ws.send_json({"cmd": "kiosk_call", "src": 999, "target": 0})
            oob_err = ws.receive_json()
            assert oob_err["type"] == "error"

            ws.send_json({"cmd": "reset"})
            reset_frame = ws.receive_json()
            assert reset_frame["type"] == "frame"
            assert reset_frame["t"] == 0.0


def test_static_frontend_and_vendored_three_assets_served() -> None:
    with _make_client() as client:
        index_resp = client.get("/")
        assert index_resp.status_code == 200
        assert "importmap" in index_resp.text
        assert "/vendor/three.module.min.js" in index_resp.text
        assert "/js/main.js" in index_resp.text
        assert "btn-connect-esp32" in index_resp.text

        for asset_path in (
            "/css/styles.css",
            "/js/kiosk.js",
            "/js/scoreboard.js",
            "/js/main.js",
            "/js/scene3d.js",
            "/vendor/three.module.min.js",
            "/vendor/OrbitControls.js",
        ):
            resp = client.get(asset_path)
            assert resp.status_code == 200, f"Expected 200 for {asset_path}"
            assert len(resp.content) > 0

        scoreboard_resp = client.get("/js/scoreboard.js")
        assert "updateHardwareTelemetry" in scoreboard_resp.text
        assert "/api/allocators/esp32" in scoreboard_resp.text

        scene_resp = client.get("/js/scene3d.js")
        assert "createElevatorScene3D" in scene_resp.text

        orbit_resp = client.get("/vendor/OrbitControls.js")
        assert "from 'three';" in orbit_resp.text
        assert "https://" not in orbit_resp.text


def test_esp32_rest_registration_benchmark_and_ws_telemetry() -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
                        "elevator_id": 1,
                        "algo": "esp32_smart_dd",
                        "device_us": 250,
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

    try:
        with _make_client() as client:
            reg = client.post(
                "/api/allocators/esp32",
                json={
                    "transport": "wifi_http",
                    "host": "127.0.0.1",
                    "port": port,
                    "timeout_ms": 500.0,
                    "select_immediately": True,
                },
            )
            assert reg.status_code == 200
            reg_body = reg.json()
            assert reg_body["registered"] is True
            assert reg_body["health_ok"] is True

            status_resp = client.get("/api/allocators/esp32/status")
            assert status_resp.status_code == 200
            assert status_resp.json()["registered"] is True

            with client.websocket_connect("/ws/sim") as ws:
                init_frame = ws.receive_json()
                assert init_frame["active_allocator_id"] == "esp32"
                assert init_frame["hardware_telemetry"] is not None

                ws.send_json({"cmd": "kiosk_call", "src": 0, "target": 6, "passenger_count": 1})
                m1 = ws.receive_json()
                m2 = ws.receive_json()
                frame = m1 if m1["type"] == "frame" else m2
                assert frame["hardware_telemetry"]["hardware_hits"] >= 1

            bench = client.post(
                "/api/benchmark",
                json={"allocator_ids": ["smart_dd", "esp32"]},
            )
            assert bench.status_code == 200
            results = bench.json()["results"]
            assert len(results) == 2
            assert all(r["unserved_requests"] == 0 for r in results)
    finally:
        server.shutdown()
        server.server_close()


def test_export_bundle_zip_contains_all_run_artifacts() -> None:
    import io
    import zipfile

    with _make_client() as client:
        resp = client.get("/api/export/bundle?name=Sim%201%20-%20Morning%20Peak")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/zip"
        assert "Sim_1_-_Morning_Peak_bundle.zip" in resp.headers["content-disposition"]
        with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
            names = set(zf.namelist())
            assert names == {
                "simulation_config.json",
                "requests.json",
                "elevator_item10_log.csv",
            }
            assert json.loads(zf.read("simulation_config.json").decode("utf-8"))["schema_version"]


