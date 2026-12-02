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
from elevator_sim.core import CallRequest, SimulationConfig, SimulationEngine
from elevator_sim.generator import RequestGenerator, load_requests, requests_to_json_dict
from elevator_sim.web.schemas import (
    AllocatorInfo,
    AllocatorListResponse,
    BenchmarkRunResponse,
    GenerateRequestsResponse,
    KioskAssignmentPayload,
)

__all__ = ["SimulationSession"]

_MAX_PLUGIN_BYTES = 256 * 1024
_MAX_REQUESTS_UPLOAD_BYTES = 10 * 1024 * 1024
_MAX_SUB_QUEUE_SIZE = 64
_MAX_STEPS_PER_TICK = 60
_DEFAULT_BUILTIN_SLUGS: tuple[str, ...] = ("smart_dd", "scan", "nearest", "fcfs")


@dataclass(slots=True)
class _RegisteredAllocator:
    id: str
    name: str
    version: str
    source: Literal["builtin", "uploaded"]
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
        self.active_allocator_id: str = "smart_dd"

        self.is_playing: bool = False
        self.speed: float = 1.0
        self.last_error: str | None = None
        self._sim_accumulator_s: float = 0.0
        self._last_stop_event_idx: int = 0
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

        self.engine = SimulationEngine(
            self.config,
            self._allocators[self.active_allocator_id].factory(),
            self.requests,
        )

    def close(self) -> None:
        """Clean up temporary plugin and upload storage."""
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
        return frame

    def _reset_engine_unlocked(
        self,
        *,
        requests: list[CallRequest] | None = None,
        rebuild: bool = False,
    ) -> None:
        if requests is not None:
            self.requests = list(requests)
        self.is_playing = False
        self._sim_accumulator_s = 0.0
        self._last_stop_event_idx = 0
        self.last_error = None
        if rebuild:
            allocator = self._allocators[self.active_allocator_id].factory()
            self.engine = SimulationEngine(self.config, allocator, self.requests)
        else:
            self.engine.reset(self.requests)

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
            self.config = new_config
            self._generator = generator
            self._reset_engine_unlocked(requests=new_requests, rebuild=True)
            self._publish(self._build_frame_unlocked())
            return self.config

    async def generate_requests(self) -> GenerateRequestsResponse:
        async with self._lock:
            self._generator = RequestGenerator(self.config)
            new_requests = self._generator.generate()
            self._reset_engine_unlocked(requests=new_requests, rebuild=False)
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
                self._reset_engine_unlocked(requests=parsed, rebuild=False)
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
            self.active_allocator_id = allocator_id
            self._reset_engine_unlocked(rebuild=True)
            self._publish(self._build_frame_unlocked())
            return entry.to_info()

    async def handle_kiosk_call(
        self,
        src: int,
        target: int,
        passenger_count: int = 1,
    ) -> dict[str, Any]:
        async with self._lock:
            try:
                req = self.engine.inject_live_call(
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
            try:
                for _ in range(n_ticks):
                    if self.engine.is_finished:
                        self.is_playing = False
                        break
                    self.engine.step()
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
            self._reset_engine_unlocked(rebuild=False)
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
            try:
                for _ in range(steps):
                    if self.engine.is_finished:
                        break
                    self.engine.step()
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
                run_reqs = _clone_requests(req_clones)
                res = SimulationEngine(cfg_snapshot, alloc, run_reqs).run_headless()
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
