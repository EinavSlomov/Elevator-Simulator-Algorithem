"""Integration and unit tests for Web exports, error paths, __main__, and session edge cases."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import zipfile
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from elevator_sim.allocators.base import AlgorithmExecutionError, AlgorithmLoadError
from elevator_sim.web import __main__ as web_main
from elevator_sim.web import app as web_app_mod
from elevator_sim.web.app import create_app
from elevator_sim.web.session import (
    _MAX_PLUGIN_BYTES,
    _MAX_REQUESTS_UPLOAD_BYTES,
    SimulationSession,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_web_main_cli_parser_and_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def _fake_run(app_target: str, **kwargs: object) -> None:
        captured["app_target"] = app_target
        captured.update(kwargs)

    monkeypatch.setattr(uvicorn, "run", _fake_run)
    rc = web_main.main(["--host", "0.0.0.0", "--port", "9123", "--reload"])
    assert rc == 0
    assert captured == {
        "app_target": "elevator_sim.web.app:create_app",
        "factory": True,
        "host": "0.0.0.0",
        "port": 9123,
        "reload": True,
    }


def test_comparison_bundle_export_and_error_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    app = create_app()
    with TestClient(app) as client:
        # Empty/invalid payload -> 400
        resp_empty = client.post("/api/export/comparison-bundle", json={"runs": []})
        assert resp_empty.status_code == 400
        resp_missing = client.post("/api/export/comparison-bundle", json={})
        assert resp_missing.status_code == 400

        # Valid runs payload -> ZIP containing CSV, JSON, and 3 PNGs
        runs = [
            {
                "simName": "Test Sim",
                "scenarioProfile": "morning_up_peak",
                "allocatorId": "nearest",
                "label": "Dumb (Nearest)",
                "avgTotal": 62.5,
                "avgWait": 31.2,
                "p95Wait": 55.0,
                "emptyDistanceM": 310.0,
                "totalStops": 42,
                "doorReopens": 3,
                "overflows": 1,
                "completed": 20,
                "totalRequests": 20,
            },
            {
                "simName": "Test Sim",
                "scenarioProfile": "morning_up_peak",
                "allocatorId": "optimal_dd",
                "label": "Smart (OptimalDD)",
                "avgTotal": 41.0,
                "avgWait": 18.5,
                "p95Wait": 30.0,
                "emptyDistanceM": 150.0,
                "totalStops": 29,
                "doorReopens": 1,
                "overflows": 0,
                "completed": 20,
                "totalRequests": 20,
            },
        ]
        resp_zip = client.post("/api/export/comparison-bundle", json={"runs": runs})
        assert resp_zip.status_code == 200
        assert resp_zip.headers["content-type"] == "application/zip"

        with zipfile.ZipFile(io.BytesIO(resp_zip.content), "r") as zf:
            names = set(zf.namelist())
            assert {
                "selected_comparison.csv",
                "selected_comparison.json",
                "charts/chart_mean_total_time.png",
                "charts/chart_p95_wait_time.png",
                "charts/chart_empty_distance.png",
            }.issubset(names)

            csv_rows = list(
                csv.DictReader(io.StringIO(zf.read("selected_comparison.csv").decode("utf-8")))
            )
            assert len(csv_rows) == 2
            assert csv_rows[0]["allocatorId"] == "nearest"

            parsed_json = json.loads(zf.read("selected_comparison.json").decode("utf-8"))
            assert parsed_json["schema_version"] == "1.0"
            assert len(parsed_json["runs"]) == 2

            for chart_name in (
                "charts/chart_mean_total_time.png",
                "charts/chart_p95_wait_time.png",
                "charts/chart_empty_distance.png",
            ):
                assert zf.read(chart_name).startswith(PNG_MAGIC)

        # ESP32 status when unregistered
        esp_status = client.get("/api/allocators/esp32/status")
        assert esp_status.status_code == 200
        assert esp_status.json()["registered"] is False

        # Benchmark unknown allocator -> 404
        bench_404 = client.post("/api/benchmark", json={"allocator_ids": ["nonexistent"]})
        assert bench_404.status_code == 404


def test_web_session_validation_and_error_branches() -> None:
    async def _run() -> None:
        session = SimulationSession()
        try:
            # Oversized request upload
            with pytest.raises(ValueError, match="exceeds"):
                await session.load_uploaded_requests(
                    "huge.csv",
                    b"x" * (_MAX_REQUESTS_UPLOAD_BYTES + 1),
                )

            # Oversized / non-.py / invalid UTF-8 plugin uploads
            with pytest.raises(AlgorithmLoadError, match="exceeds"):
                await session.upload_allocator("big.py", b"x" * (_MAX_PLUGIN_BYTES + 1))
            with pytest.raises(AlgorithmLoadError, match=".py extension"):
                await session.upload_allocator("plugin.txt", b"print(1)")
            with pytest.raises(AlgorithmLoadError, match="valid UTF-8"):
                await session.upload_allocator("bad_utf8.py", b"\xff\xfe\xfd")

            # Invalid speeds
            for bad_speed in (True, float("nan"), 0.1, 100.0):
                with pytest.raises(ValueError, match="speed must be finite"):
                    await session.set_speed(bad_speed)  # type: ignore[arg-type]

            # step_seconds & advance_playback when AllocatorError is raised
            def _boom() -> None:
                raise AlgorithmExecutionError("boom")

            session.engine.step = _boom  # type: ignore[method-assign]
            with pytest.raises(AlgorithmExecutionError, match="boom"):
                await session.step_seconds(0.2)
            assert session.is_playing is False
            assert session.last_error == "boom"

            await session.play()
            # Tiny dt -> steps == 0 -> returns False
            assert await session.advance_playback(0.0) is False
            # Normal dt -> hits AllocatorError -> sets is_playing=False and returns True
            assert await session.advance_playback(0.2) is True
            assert session.is_playing is False

            # Finished engine during advance_playback
            await session.play()
            session.engine.is_finished = True
            assert await session.advance_playback(0.2) is True
            assert session.is_playing is False
        finally:
            session.close()

    asyncio.run(_run())


def test_web_app_module_imports() -> None:
    assert hasattr(web_app_mod, "create_app")
