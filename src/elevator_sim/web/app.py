"""FastAPI REST API, WebSocket simulation streamer, and static frontend host."""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import re
import time
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import (
    Body,
    FastAPI,
    File,
    HTTPException,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from elevator_sim.allocators import AllocatorError
from elevator_sim.charts import render_web_comparison_charts
from elevator_sim.web.schemas import (
    AllocatorInfo,
    AllocatorListResponse,
    BenchmarkRunRequest,
    BenchmarkRunResponse,
    ESP32RegisterRequest,
    ESP32StatusResponse,
    GenerateRequestsResponse,
    SelectAllocatorRequest,
    WsCommandMessage,
)
from elevator_sim.web.session import SimulationSession

__all__ = ["create_app"]

_PLAYBACK_INTERVAL_S = 0.04


async def _handle_ws_command(
    session: SimulationSession,
    ws: WebSocket,
    raw_text: str,
) -> None:
    try:
        cmd_msg = WsCommandMessage.model_validate_json(raw_text)
    except ValidationError as exc:
        await ws.send_json({"type": "error", "message": str(exc)})
        return

    try:
        if cmd_msg.cmd == "play":
            await session.play()
        elif cmd_msg.cmd == "pause":
            await session.pause()
        elif cmd_msg.cmd == "step":
            await session.step_seconds(1.0)
        elif cmd_msg.cmd == "set_speed":
            assert cmd_msg.speed is not None
            await session.set_speed(cmd_msg.speed)
        elif cmd_msg.cmd == "reset":
            await session.reset()
        elif cmd_msg.cmd == "kiosk_call":
            assert cmd_msg.src is not None and cmd_msg.target is not None
            pax = cmd_msg.passenger_count if cmd_msg.passenger_count is not None else 1
            assignment = await session.handle_kiosk_call(
                src=cmd_msg.src,
                target=cmd_msg.target,
                passenger_count=pax,
            )
            await ws.send_json(assignment)
    except (AllocatorError, ValueError) as exc:
        await ws.send_json({"type": "error", "message": str(exc)})


def create_app(
    session: SimulationSession | None = None,
    frontend_dir: Path | None = None,
) -> FastAPI:
    """Build and configure the FastAPI web bridge & static 3D UI server."""
    owns_session = session is None
    active_session = session if session is not None else SimulationSession()
    resolved_frontend = (
        frontend_dir
        if frontend_dir is not None
        else Path(__file__).resolve().parents[3] / "frontend"
    )

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async def _playback_loop() -> None:
            prev_t = time.monotonic()
            while True:
                await asyncio.sleep(_PLAYBACK_INTERVAL_S)
                now_t = time.monotonic()
                dt_wall = max(0.0, now_t - prev_t)
                prev_t = now_t
                await active_session.advance_playback(dt_wall)

        task = asyncio.create_task(_playback_loop())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            if owns_session:
                active_session.close()

    app = FastAPI(
        title="Smart Elevator Destination Dispatch Simulator",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.session = active_session

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return await active_session.get_config_dict()

    @app.post("/api/config")
    async def update_config(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            updated = await active_session.set_config(payload)
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return updated.model_dump()

    @app.post("/api/generate", response_model=GenerateRequestsResponse)
    async def generate_requests() -> GenerateRequestsResponse:
        return await active_session.generate_requests()

    @app.post("/api/requests/upload", response_model=GenerateRequestsResponse)
    async def upload_requests(file: UploadFile = File(...)) -> GenerateRequestsResponse:  # noqa: B008
        raw_bytes = await file.read()
        filename = file.filename or "requests.csv"
        try:
            return await active_session.load_uploaded_requests(filename, raw_bytes)
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/allocators", response_model=AllocatorListResponse)
    async def list_allocators() -> AllocatorListResponse:
        return await active_session.list_allocators()

    @app.post("/api/allocators/upload", response_model=AllocatorInfo)
    async def upload_allocator(file: UploadFile = File(...)) -> AllocatorInfo:  # noqa: B008
        raw_bytes = await file.read()
        filename = file.filename or "plugin.py"
        try:
            return await active_session.upload_allocator(filename, raw_bytes)
        except (AllocatorError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/allocators/select", response_model=AllocatorInfo)
    async def select_allocator(body: SelectAllocatorRequest) -> AllocatorInfo:
        try:
            return await active_session.select_allocator(body.allocator_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/allocators/esp32", response_model=ESP32StatusResponse)
    async def register_esp32(body: ESP32RegisterRequest) -> ESP32StatusResponse:
        try:
            return await active_session.register_esp32_allocator(body)
        except (AllocatorError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/allocators/esp32/status", response_model=ESP32StatusResponse)
    async def get_esp32_status(allocator_id: str = "esp32") -> ESP32StatusResponse:
        return await active_session.get_esp32_status(allocator_id)

    @app.post("/api/benchmark", response_model=BenchmarkRunResponse)
    async def run_benchmark(
        body: BenchmarkRunRequest | None = Body(default=None),  # noqa: B008
    ) -> BenchmarkRunResponse:
        allocator_ids = body.allocator_ids if body is not None else None
        try:
            return await active_session.run_benchmark(allocator_ids)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (AllocatorError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/export/log")
    async def export_log() -> Response:
        csv_text = await active_session.export_item10_csv()
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="elevator_item10_log.csv"'
            },
        )

    @app.get("/api/export/requests")
    async def export_requests() -> Response:
        payload = await active_session.export_requests_dict()
        rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        return Response(
            content=rendered,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="requests.json"'},
        )

    @app.get("/api/export/config")
    async def export_config() -> Response:
        rendered = await active_session.export_config_json()
        return Response(
            content=rendered,
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="simulation_config.json"'
            },
        )

    @app.get("/api/export/bundle")
    async def export_bundle(name: str = "simulation_run") -> Response:
        safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip()).strip("_") or "simulation_run"
        config_json = await active_session.export_config_json()
        requests_payload = await active_session.export_requests_dict()
        requests_json = json.dumps(requests_payload, indent=2, ensure_ascii=False) + "\n"
        item10_csv = await active_session.export_item10_csv()

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("simulation_config.json", config_json.encode("utf-8"))
            zf.writestr("requests.json", requests_json.encode("utf-8"))
            zf.writestr("elevator_item10_log.csv", item10_csv.encode("utf-8"))

        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_slug}_bundle.zip"'
            },
        )

    @app.post("/api/export/comparison-bundle")
    async def export_comparison_bundle(payload: dict[str, Any]) -> Response:
        runs = payload.get("runs")
        if not isinstance(runs, list) or not runs:
            raise HTTPException(status_code=400, detail="runs must be a non-empty list")

        csv_buf = io.StringIO()
        fieldnames = [
            "simName",
            "scenarioProfile",
            "allocatorId",
            "label",
            "avgTotal",
            "avgWait",
            "p95Wait",
            "emptyDistanceM",
            "totalStops",
            "doorReopens",
            "overflows",
            "completed",
            "totalRequests",
        ]
        writer = csv.DictWriter(
            csv_buf,
            fieldnames=fieldnames,
            lineterminator="\n",
            extrasaction="ignore",
        )
        writer.writeheader()
        for r in runs:
            writer.writerow(r)

        json_bytes = (
            json.dumps({"schema_version": "1.0", "runs": runs}, indent=2) + "\n"
        ).encode("utf-8")
        charts_dir = Path.cwd() / "reports" / "results" / "charts"
        chart_files = render_web_comparison_charts(runs, charts_dir=charts_dir)

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("selected_comparison.csv", csv_buf.getvalue().encode("utf-8"))
            zf.writestr("selected_comparison.json", json_bytes)
            for fname, png_bytes in chart_files.items():
                zf.writestr(f"charts/{fname}", png_bytes)

        return Response(
            content=zip_buf.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="comparison_bundle.zip"'
            },
        )

    @app.websocket("/ws/sim")
    async def websocket_sim(ws: WebSocket) -> None:
        await ws.accept()
        sub_q = active_session.subscribe()
        try:
            await ws.send_json(await active_session.get_frame_payload())

            async def _sender() -> None:
                while True:
                    msg = await sub_q.get()
                    await ws.send_json(msg)

            async def _receiver() -> None:
                while True:
                    raw = await ws.receive_text()
                    await _handle_ws_command(active_session, ws, raw)

            sender_task = asyncio.create_task(_sender())
            receiver_task = asyncio.create_task(_receiver())
            done, pending = await asyncio.wait(
                {sender_task, receiver_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await t
            for t in done:
                exc = t.exception()
                if exc is not None and not isinstance(exc, WebSocketDisconnect):
                    raise exc
        except WebSocketDisconnect:
            pass
        finally:
            active_session.unsubscribe(sub_q)

    if resolved_frontend.is_dir():
        for subdir in ("css", "js", "vendor"):
            subpath = resolved_frontend / subdir
            if subpath.is_dir():
                app.mount(f"/{subdir}", StaticFiles(directory=str(subpath)), name=subdir)

        index_file = resolved_frontend / "index.html"
        if index_file.is_file():

            @app.get("/", response_class=FileResponse)
            async def serve_index() -> FileResponse:
                return FileResponse(index_file)

    return app
