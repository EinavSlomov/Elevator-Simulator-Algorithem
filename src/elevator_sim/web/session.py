"""Thread/async-safe simulation session manager for REST and WebSocket endpoints."""

from __future__ import annotations

import asyncio
import math
import re
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from elevator_sim.allocators import (
    AlgorithmLoader,
    AlgorithmLoadError,
    Allocator,
    AllocatorError,
    get_builtin_allocator,
)
from elevator_sim.core import CallRequest, CallState, SimulationConfig, SimulationEngine
from elevator_sim.generator import RequestGenerator, load_requests, requests_to_json_dict
from elevator_sim.hardware import ESP32HardwareConfig, create_esp32_allocator
from elevator_sim.web.schemas import (
    AllocatorInfo,
    AllocatorListResponse,
    BenchmarkRunResponse,
    ESP32RegisterRequest,
    ESP32StatusResponse,
    GenerateRequestsResponse,
    KioskAssignmentPayload,
)

__all__ = ["SimulationSession"]

_MAX_PLUGIN_BYTES = 256 * 1024
_MAX_REQUESTS_UPLOAD_BYTES = 10 * 1024 * 1024
_MAX_SUB_QUEUE_SIZE = 64
_MAX_STEPS_PER_TICK = 60
_DEFAULT_BUILTIN_SLUGS: tuple[str, ...] = ("optimal_dd", "smart_dd", "scan", "nearest", "fcfs")


@dataclass(slots=True)
class _RegisteredAllocator:
    id: str
    name: str
    version: str
    source: Literal["builtin", "uploaded", "hardware"]
    factory: Callable[[], Allocator]

    def to_info(self) -> AllocatorInfo:
        return AllocatorInfo(
            id=self.id,
            name=self.name,
            version=self.version,
            source=self.source,
        )


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip()).strip("_").lower()
    return slug or "plugin"


def _clone_requests(requests: Sequence[CallRequest]) -> list[CallRequest]:
    return [
        CallRequest(
            id=req.id,
            call_time=req.call_time,
            src=req.src,
            target=req.target,
            passenger_count=req.passenger_count,
            weight_kg=req.weight_kg,
        )
        for req in requests
    ]


def _default_config() -> SimulationConfig:
    default_preset = Path("configs/default_building.json")
    if default_preset.is_file():
        return SimulationConfig.from_json_file(default_preset)
    return SimulationConfig()


class SimulationSession:
    """Single-session coordinator owning live engine, requests, plugins, and subscribers."""

    def __init__(self, initial_config: SimulationConfig | None = None) -> None:
        self._lock = asyncio.Lock()
        self._temp_dir_obj = tempfile.TemporaryDirectory(prefix="elevator_sim_web_")
        self._temp_dir = Path(self._temp_dir_obj.name)

        self.config: SimulationConfig = (
            initial_config if initial_config is not None else _default_config()
        )
        self._generator = RequestGenerator(self.config)
        self.requests: list[CallRequest] = self._generator.generate()

        self._allocators: dict[str, _RegisteredAllocator] = {}
        for slug in _DEFAULT_BUILTIN_SLUGS:
            inst = get_builtin_allocator(slug)
            self._allocators[slug] = _RegisteredAllocator(
                id=slug,
                name=inst.name,
                version=inst.version,
                source="builtin",
                factory=lambda s=slug: get_builtin_allocator(s),
            )
        self.active_allocator_id: str = "optimal_dd"

        self.is_playing: bool = False
        self.speed: float = 1.0
        self.last_error: str | None = None
        self._sim_accumulator_s: float = 0.0
        self._last_stop_event_idx: int = 0
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._esp32_configs: dict[str, ESP32HardwareConfig] = {}
        self._esp32_last_health: dict[str, tuple[bool, str, dict[str, Any] | None]] = {}

        self.engine = SimulationEngine(
            self.config,
            self._allocators[self.active_allocator_id].factory(),
            self.requests,
        )

    def close(self) -> None:
        """Clean up active hardware transports and temporary storage."""
        close_fn = getattr(self.engine.allocator, "close", None)
        if callable(close_fn):
            close_fn()
        self._temp_dir_obj.cleanup()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Register a WebSocket subscriber queue for live frame broadcasts."""
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=_MAX_SUB_QUEUE_SIZE)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a disconnected WebSocket subscriber queue."""
        self._subscribers.discard(q)

    def _publish(self, message: dict[str, Any]) -> None:
        for q in tuple(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                pass

    def _build_frame_unlocked(self) -> dict[str, Any]:
        frame = self.engine.get_ui_frame(is_playing=self.is_playing, speed=self.speed)
        completed_waits = sorted(
            req.wait_time
            for req in self.engine.all_requests
            if req.state is CallState.COMPLETED and req.wait_time is not None
        )
        p95_wait_s = 0.0
        if completed_waits:
            pos = 0.95 * (len(completed_waits) - 1)
            lo = int(pos)
            hi = min(len(completed_waits) - 1, lo + 1)
            p95_wait_s = completed_waits[lo] + (pos - lo) * (
                completed_waits[hi] - completed_waits[lo]
            )
        metrics = frame.get("metrics")
        if isinstance(metrics, dict):
            metrics["p95_wait_s"] = p95_wait_s
            metrics["empty_distance_m"] = sum(
                elev.empty_distance_m for elev in self.engine.building.elevators
            )
        stops = self.engine.recorder.stop_events
        new_stops = stops[self._last_stop_event_idx :]
        self._last_stop_event_idx = len(stops)

        alighting_bursts = [
            {
                "elevator_id": ev.elevator_id,
                "floor": ev.stop_floor,
                "alighted": ev.alighted,
                "t": ev.time_s,
            }
            for ev in new_stops
            if ev.alighted > 0
        ]
        bldg = self.config.building
        frame["type"] = "frame"
        frame["active_allocator_id"] = self.active_allocator_id
        frame["building"] = {
            "name": bldg.name,
            "min_floor": bldg.min_floor,
            "max_floor": bldg.max_floor,
            "lobby_floor": bldg.lobby_floor,
            "floor_height_m": bldg.floor_height_m,
            "elevator_count": self.config.elevators.count,
            "capacity_passengers": self.config.elevators.capacity_passengers,
        }
        frame["alighting_bursts"] = alighting_bursts
        frame["last_error"] = self.last_error
        tel_fn = getattr(self.engine.allocator, "get_telemetry", None)
        frame["hardware_telemetry"] = tel_fn() if callable(tel_fn) else None
        return frame

    def _apply_reset_state_unlocked(
        self,
        *,
        requests: list[CallRequest] | None = None,
    ) -> None:
        if requests is not None:
            self.requests = list(requests)
        self.is_playing = False
        self._sim_accumulator_s = 0.0
        self._last_stop_event_idx = 0
        self.last_error = None

    async def _rebuild_engine_async_unlocked(
        self,
        *,
        allocator_id: str | None = None,
        config: SimulationConfig | None = None,
        generator: RequestGenerator | None = None,
        requests: list[CallRequest] | None = None,
    ) -> None:
        target_id = allocator_id if allocator_id is not None else self.active_allocator_id
        target_cfg = config if config is not None else self.config
        target_reqs = list(requests) if requests is not None else self.requests
        entry = self._allocators[target_id]
        cached_health = self._esp32_last_health.get(target_id)

        def _build() -> SimulationEngine:
            new_alloc = entry.factory()
            try:
                engine = SimulationEngine(target_cfg, new_alloc, target_reqs)
                if cached_health is not None and hasattr(new_alloc, "telemetry"):
                    h_ok, h_detail, _ = cached_health
                    new_alloc.telemetry.connected = bool(h_ok)
                    if not h_ok:
                        new_alloc.telemetry.last_error = h_detail
                return engine
            except Exception:
                close_fn = getattr(new_alloc, "close", None)
                if callable(close_fn):
                    close_fn()
                raise

        new_engine = await asyncio.to_thread(_build)
        old_close = getattr(self.engine.allocator, "close", None)
        if callable(old_close):
            old_close()
        self.active_allocator_id = target_id
        self.config = target_cfg
        if generator is not None:
            self._generator = generator
        self.requests = target_reqs
        self.engine = new_engine
        self._apply_reset_state_unlocked()

    def _build_generate_response_unlocked(self) -> GenerateRequestsResponse:
        preview = [
            {
                "id": req.id,
                "call_time": req.call_time,
                "src": req.src,
                "target": req.target,
                "passenger_count": req.passenger_count,
                "weight_kg": req.weight_kg,
            }
            for req in self.requests[:25]
        ]
        return GenerateRequestsResponse(
            config_hash=self.config.config_hash(),
            request_count=len(self.requests),
            summary=self._generator.summary(),
            preview_requests=preview,
        )

    async def get_frame_payload(self) -> dict[str, Any]:
        async with self._lock:
            return self._build_frame_unlocked()

    async def get_config_dict(self) -> dict[str, Any]:
        async with self._lock:
            return self.config.model_dump()

    async def set_config(self, payload: dict[str, Any]) -> SimulationConfig:
        new_config = SimulationConfig.model_validate(payload)
        generator = RequestGenerator(new_config)
        new_requests = generator.generate()
        async with self._lock:
            await self._rebuild_engine_async_unlocked(
                config=new_config,
                generator=generator,
                requests=new_requests,
            )
            self._publish(self._build_frame_unlocked())
            return self.config

    async def generate_requests(self) -> GenerateRequestsResponse:
        async with self._lock:
            self._generator = RequestGenerator(self.config)
            new_requests = self._generator.generate()
            await asyncio.to_thread(self.engine.reset, new_requests)
            self._apply_reset_state_unlocked(requests=new_requests)
            self._publish(self._build_frame_unlocked())
            return self._build_generate_response_unlocked()

    async def load_uploaded_requests(
        self,
        filename: str,
        raw_bytes: bytes,
    ) -> GenerateRequestsResponse:
        if len(raw_bytes) > _MAX_REQUESTS_UPLOAD_BYTES:
            raise ValueError(
                f"Uploaded request file exceeds {_MAX_REQUESTS_UPLOAD_BYTES} bytes limit"
            )
        suffix = Path(filename).suffix.lower()
        if suffix not in {".csv", ".json"}:
            raise ValueError(
                f"Unsupported request file extension {suffix!r}; expected '.csv' or '.json'"
            )
        text = raw_bytes.decode("utf-8-sig")
        tmp_path = self._temp_dir / f"upload_{uuid4().hex}{suffix}"
        try:
            tmp_path.write_text(text, encoding="utf-8", newline="\n")
            async with self._lock:
                parsed = load_requests(tmp_path, config=self.config)
                await asyncio.to_thread(self.engine.reset, parsed)
                self._apply_reset_state_unlocked(requests=parsed)
                self._publish(self._build_frame_unlocked())
                return self._build_generate_response_unlocked()
        finally:
            tmp_path.unlink(missing_ok=True)

    async def list_allocators(self) -> AllocatorListResponse:
        async with self._lock:
            return AllocatorListResponse(
                active_allocator_id=self.active_allocator_id,
                allocators=[entry.to_info() for entry in self._allocators.values()],
            )

    async def upload_allocator(self, filename: str, raw_bytes: bytes) -> AllocatorInfo:
        if len(raw_bytes) > _MAX_PLUGIN_BYTES:
            raise AlgorithmLoadError(
                f"Plugin file exceeds {_MAX_PLUGIN_BYTES} bytes limit"
            )
        source_name = Path(filename).name
        if Path(source_name).suffix.lower() != ".py":
            raise AlgorithmLoadError(
                f"Plugin file must have .py extension, got {source_name!r}"
            )
        try:
            source_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AlgorithmLoadError(f"Plugin file must be valid UTF-8: {exc}") from exc

        stem_slug = _slugify(Path(source_name).stem)
        dest_path = self._temp_dir / f"plugin_{stem_slug}_{uuid4().hex[:8]}.py"
        dest_path.write_text(source_text, encoding="utf-8", newline="\n")

        timeout_ms = float(self.config.simulation.allocator_timeout_ms)
        try:
            loaded = await asyncio.to_thread(
                AlgorithmLoader.load_from_file,
                dest_path,
                wrap_protected=True,
                timeout_ms=timeout_ms,
                abort_on_error=True,
            )
        except Exception:
            dest_path.unlink(missing_ok=True)
            raise

        async with self._lock:
            base_id = f"upload_{stem_slug}"
            reg_id = base_id
            counter = 2
            while reg_id in self._allocators:
                reg_id = f"{base_id}_{counter}"
                counter += 1

            def _make_plugin(p: Path = dest_path) -> Allocator:
                return AlgorithmLoader.load_from_file(
                    p,
                    wrap_protected=True,
                    timeout_ms=float(self.config.simulation.allocator_timeout_ms),
                    abort_on_error=True,
                )

            entry = _RegisteredAllocator(
                id=reg_id,
                name=loaded.name,
                version=loaded.version,
                source="uploaded",
                factory=_make_plugin,
            )
            self._allocators[reg_id] = entry
            return entry.to_info()

    async def select_allocator(self, allocator_id: str) -> AllocatorInfo:
        async with self._lock:
            entry = self._allocators.get(allocator_id)
            if entry is None:
                raise KeyError(f"Unknown allocator {allocator_id!r}")
            await self._rebuild_engine_async_unlocked(allocator_id=allocator_id)
            self._publish(self._build_frame_unlocked())
            return entry.to_info()

    async def register_esp32_allocator(
        self,
        req: ESP32RegisterRequest,
        *,
        allocator_factory: Callable[[], Allocator] | None = None,
    ) -> ESP32StatusResponse:
        hw_cfg = ESP32HardwareConfig(
            transport=req.transport,
            host=req.host,
            port=req.port,
            ble_device_name=req.ble_device_name,
            ble_address=req.ble_address,
            timeout_ms=req.timeout_ms,
            fallback_on_error=req.fallback_on_error,
            circuit_breaker_threshold=req.circuit_breaker_threshold,
            circuit_breaker_cooldown_s=req.circuit_breaker_cooldown_s,
        )
        factory = (
            allocator_factory
            if allocator_factory is not None
            else (lambda c=hw_cfg: create_esp32_allocator(c))
        )

        def _probe() -> tuple[str, str, bool, str, dict[str, Any] | None]:
            probe_alloc = factory()
            try:
                health_fn = getattr(probe_alloc, "health_check", None)
                if callable(health_fn):
                    try:
                        health_data = health_fn()
                        return (
                            probe_alloc.name,
                            probe_alloc.version,
                            True,
                            "ESP32 health check passed",
                            health_data if isinstance(health_data, dict) else None,
                        )
                    except Exception as exc:
                        return (
                            probe_alloc.name,
                            probe_alloc.version,
                            False,
                            f"ESP32 unreachable ({exc}); fallback active",
                            None,
                        )
                return probe_alloc.name, probe_alloc.version, True, "Registered", None
            finally:
                close_fn = getattr(probe_alloc, "close", None)
                if callable(close_fn):
                    close_fn()

        name, version, health_ok, detail, health_data = await asyncio.to_thread(_probe)
        reg_id = req.allocator_id.strip() or "esp32"

        async with self._lock:
            prev_entry = self._allocators.get(reg_id)
            prev_cfg = self._esp32_configs.get(reg_id)
            prev_health = self._esp32_last_health.get(reg_id)

            self._esp32_configs[reg_id] = hw_cfg
            self._esp32_last_health[reg_id] = (health_ok, detail, health_data)
            self._allocators[reg_id] = _RegisteredAllocator(
                id=reg_id,
                name=name,
                version=version,
                source="hardware",
                factory=factory,
            )
            if req.select_immediately or self.active_allocator_id == reg_id:
                try:
                    await self._rebuild_engine_async_unlocked(allocator_id=reg_id)
                except Exception:
                    if prev_entry is not None:
                        self._allocators[reg_id] = prev_entry
                    else:
                        self._allocators.pop(reg_id, None)
                    if prev_cfg is not None:
                        self._esp32_configs[reg_id] = prev_cfg
                    else:
                        self._esp32_configs.pop(reg_id, None)
                    if prev_health is not None:
                        self._esp32_last_health[reg_id] = prev_health
                    else:
                        self._esp32_last_health.pop(reg_id, None)
                    raise
                self._publish(self._build_frame_unlocked())
            tel_fn = getattr(self.engine.allocator, "get_telemetry", None)
            telemetry = (
                tel_fn()
                if self.active_allocator_id == reg_id and callable(tel_fn)
                else None
            )
            return ESP32StatusResponse(
                registered=True,
                allocator_id=reg_id,
                health_ok=health_ok,
                detail=detail,
                health=health_data,
                telemetry=telemetry,
            )

    async def get_esp32_status(self, allocator_id: str = "esp32") -> ESP32StatusResponse:
        async with self._lock:
            entry = self._allocators.get(allocator_id)
            if entry is None or entry.source != "hardware":
                return ESP32StatusResponse(
                    registered=False,
                    allocator_id=None,
                    health_ok=False,
                    detail="No ESP32 hardware allocator registered.",
                )
            health_ok, detail, health_data = self._esp32_last_health.get(
                allocator_id,
                (False, "Status unknown", None),
            )
            tel_fn = getattr(self.engine.allocator, "get_telemetry", None)
            telemetry = (
                tel_fn()
                if self.active_allocator_id == allocator_id and callable(tel_fn)
                else None
            )
            return ESP32StatusResponse(
                registered=True,
                allocator_id=allocator_id,
                health_ok=health_ok,
                detail=detail,
                health=health_data,
                telemetry=telemetry,
            )

    async def handle_kiosk_call(
        self,
        src: int,
        target: int,
        passenger_count: int = 1,
    ) -> dict[str, Any]:
        async with self._lock:
            try:
                req = await asyncio.to_thread(
                    self.engine.inject_live_call,
                    src=src,
                    target=target,
                    passenger_count=passenger_count,
                )
            except (AllocatorError, ValueError) as exc:
                self.last_error = str(exc)
                raise

            if req.assigned_elevator_id is None:
                raise RuntimeError(
                    f"Live call #{req.id} returned without assigned_elevator_id"
                )
            self.last_error = None
            assignment = KioskAssignmentPayload(
                request_id=req.id,
                assigned_elevator_id=req.assigned_elevator_id,
                src=req.src,
                target=req.target,
                passenger_count=req.passenger_count,
            ).model_dump()
            self._publish(self._build_frame_unlocked())
            return assignment

    async def play(self) -> None:
        async with self._lock:
            if not self.engine.is_finished:
                self.is_playing = True
                self.last_error = None
            self._publish(self._build_frame_unlocked())

    async def pause(self) -> None:
        async with self._lock:
            self.is_playing = False
            self._publish(self._build_frame_unlocked())

    async def set_speed(self, speed: float) -> None:
        if (
            isinstance(speed, bool)
            or not isinstance(speed, (int, float))
            or not math.isfinite(speed)
            or not (0.5 <= speed <= 50.0)
        ):
            raise ValueError(f"speed must be finite in [0.5, 50.0], got {speed!r}")
        async with self._lock:
            self.speed = float(speed)
            self._publish(self._build_frame_unlocked())

    async def step_seconds(self, seconds: float = 1.0) -> None:
        async with self._lock:
            dt_s = self.config.simulation.dt_s
            n_ticks = max(1, round(seconds / dt_s))

            def _do_steps() -> None:
                for _ in range(n_ticks):
                    if self.engine.is_finished:
                        break
                    self.engine.step()

            try:
                await asyncio.to_thread(_do_steps)
            except AllocatorError as exc:
                self.is_playing = False
                self.last_error = str(exc)
                self._publish(self._build_frame_unlocked())
                raise
            if self.engine.is_finished:
                self.is_playing = False
            self._publish(self._build_frame_unlocked())

    async def reset(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self.engine.reset, self.requests)
            self._apply_reset_state_unlocked()
            self._publish(self._build_frame_unlocked())

    async def advance_playback(self, wall_dt_s: float) -> bool:
        async with self._lock:
            if not self.is_playing:
                return False
            if self.engine.is_finished:
                self.is_playing = False
                self._publish(self._build_frame_unlocked())
                return True

            dt_s = self.config.simulation.dt_s
            self._sim_accumulator_s = min(
                self._sim_accumulator_s + max(0.0, wall_dt_s) * self.speed,
                dt_s * _MAX_STEPS_PER_TICK,
            )
            steps = min(
                _MAX_STEPS_PER_TICK,
                int((self._sim_accumulator_s / dt_s) + 1e-9),
            )
            if steps <= 0:
                return False

            self._sim_accumulator_s = max(0.0, self._sim_accumulator_s - steps * dt_s)

            def _do_tick_steps() -> None:
                for _ in range(steps):
                    if self.engine.is_finished:
                        break
                    self.engine.step()

            try:
                await asyncio.to_thread(_do_tick_steps)
            except AllocatorError as exc:
                self.is_playing = False
                self._sim_accumulator_s = 0.0
                self.last_error = str(exc)
                self._publish({"type": "error", "message": str(exc)})
                self._publish(self._build_frame_unlocked())
                return True

            if self.engine.is_finished:
                self.is_playing = False
                self._sim_accumulator_s = 0.0

            self._publish(self._build_frame_unlocked())
            return True

    async def run_benchmark(
        self,
        allocator_ids: Sequence[str] | None = None,
    ) -> BenchmarkRunResponse:
        async with self._lock:
            selected_ids = (
                list(allocator_ids)
                if allocator_ids is not None
                else list(self._allocators.keys())
            )
            entries: list[_RegisteredAllocator] = []
            for alloc_id in selected_ids:
                entry = self._allocators.get(alloc_id)
                if entry is None:
                    raise KeyError(f"Unknown allocator {alloc_id!r}")
                entries.append(entry)

            cfg_snapshot = self.config
            req_clones = _clone_requests(self.requests)

        def _execute_all() -> list[dict[str, Any]]:
            raw_results: list[dict[str, Any]] = []
            for entry in entries:
                alloc = entry.factory()
                try:
                    run_reqs = _clone_requests(req_clones)
                    res = SimulationEngine(cfg_snapshot, alloc, run_reqs).run_headless()
                finally:
                    close_fn = getattr(alloc, "close", None)
                    if callable(close_fn):
                        close_fn()
                row = asdict(res)
                row["allocator_id"] = entry.id
                raw_results.append(row)
            raw_results.sort(key=lambda r: (r["avg_total_time_s"], r["algorithm_name"]))
            return raw_results

        sorted_results = await asyncio.to_thread(_execute_all)
        return BenchmarkRunResponse(
            config_hash=cfg_snapshot.config_hash(),
            request_count=len(req_clones),
            results=sorted_results,
        )

    async def export_item10_csv(self) -> str:
        async with self._lock:
            return self.engine.recorder.to_item10_csv_string()

    async def export_requests_dict(self) -> dict[str, Any]:
        async with self._lock:
            return requests_to_json_dict(self.requests, config=self.config)

    async def export_config_json(self) -> str:
        async with self._lock:
            return self.config.model_dump_json(indent=2) + "\n"
