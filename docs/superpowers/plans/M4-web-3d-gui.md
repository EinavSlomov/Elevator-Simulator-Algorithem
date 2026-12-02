# M4: FastAPI Web Bridge & Interactive 3D Web GUI — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native) or superpowers:subagent-driven-development to implement this plan phase-by-phase. Steps use checkbox (`- [ ]`) syntax for tracking. Commit and push to `origin/main` at the end of every phase.

**Goal:** Deliver a real-time FastAPI REST/WebSocket simulation bridge (`src/elevator_sim/web/`) paired with an interactive Three.js 3D cutaway simulator (`frontend/`) supporting smooth `position_m` cabin animation, dual-sliding dynamic doors, color-coded passenger flows, free camera (`OrbitControls` + presets + Reset Camera), live Destination Dispatch Kiosk, `.py` algorithm upload, instant multi-algorithm benchmark scoreboard, and Item 10 CSV / JSON exports for Milestone M4 (`58% → 78%`).

**Architecture:** `src/elevator_sim/web/` consumes `elevator_sim.core`, `elevator_sim.generator`, and `elevator_sim.allocators` strictly from above—leaving `core/`, `generator/`, `allocators/`, and `cli.py` 100% pure and isolated. A single `asyncio.Lock`-guarded `SimulationSession` manages simulation stepping at ~25 Hz (`dt_wall * speed`, capped per tick to preserve responsiveness up to `50x`) independently of fixed-dt physics (`dt_s = 0.05s`), while `frontend/` uses pure ES modules + locally vendored Three.js (zero Node build step, zero runtime CDN dependency).

**Tech Stack:** Python 3.12 (`>=3.11`), FastAPI (`>=0.111`), Uvicorn (`>=0.30`), `python-multipart` (`>=0.0.9`), `httpx` (`>=0.27`), Vanilla JS (ES Modules), vendored Three.js + `OrbitControls`, HTML5/CSS3, `pytest`, `ruff`.

**Spec, Roadmap & M3 Baseline:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Sections 5, 6.8, 7, 9.7, 10; Ex3 Item 8)
- `docs/MASTER_ROADMAP.md` (Milestone M4, `58% → 78%`)
- `docs/M3_REVIEW.md` (M3.1 verified baseline: `163 passed`, `ruff check src tests` `All checks passed!`)

---

## Global Constraints

- **Downward Layer Isolation Preserved (Invariant #1):** `core/`, `generator/`, `allocators/`, and `cli.py` must remain 100% untouched by web imports (`fastapi`, `uvicorn`, `starlette`, `websockets`) and must never import `elevator_sim.web` (enforced by AST boundary tests).
- **Thread/Async Safety & Non-Blocking Benchmarks:** Live WS playback uses a single `asyncio.Lock` inside `SimulationSession` with bounded per-frame physics sub-steps (`max_steps_per_tick`) so `50x` playback or slow external `.py` plugins never starve FastAPI REST handlers or WebSocket heartbeats. Multi-algorithm `POST /api/benchmark` runs off the async event loop (`asyncio.to_thread`) on independent `SimulationEngine` instances without mutating live playback state.
- **Offline-First Static Frontend (`frontend/vendor/`):** Vendor exact ES module files for `three` and `OrbitControls` under `frontend/vendor/` wired via `<script type="importmap">`, ensuring 100% offline classroom/demo execution without npm or external internet access.
- **Windows UTF-8 & LF Hygiene:** All Python/HTML/CSS/JS files are UTF-8 with `\n` endings. All Python/pytest/ruff commands execute via `.venv\Scripts\`.

## Review Focus

1. **Zero Drift Between `SimulationEngine.get_ui_frame()` and WebSocket Protocol:** `core/engine.py` already implements `get_ui_frame(is_playing, speed)`. `SimulationSession` extends frames strictly at the `web/` boundary (attaching `building` topology summary and lightweight `alighting` delta visual hints derived from `recorder.stop_events` cursors) without modifying `core/engine.py`.
2. **State Consistency Across Reset / Config / Allocator Switch / Upload:** Switching config (`POST /api/config`), generating requests (`POST /api/generate`), uploading requests (`POST /api/requests/upload`), selecting an allocator (`POST /api/allocators/select`), or sending WS `reset` must pause active playback cleanly (or re-anchor cleanly), reset `t=0`, clear stale UI event cursors, and immediately broadcast an updated `frame` to connected `/ws/sim` clients.
3. **Safe External `.py` Uploads & Size/Error Guards:** `POST /api/allocators/upload` validates `.py` extension, enforces a max file size (`256 KB`), writes to a unique session-managed temp path, validates via `AlgorithmLoader.load_from_file(..., wrap_protected=True, abort_on_error=True)`, and returns HTTP `400` JSON diagnostics (`detail`) on any syntax, discovery, or validation failure without leaving broken entries in the registry.
4. **3D Scene Auto-Scaling & Visual Smoothness (`scene3d.js`):** Must cleanly rebuild shaft geometry, floor slabs, negative basement labels (`-2..-1`), lobby highlight (`lobby_floor`), and camera bounds whenever `building` topology (`min_floor`, `max_floor`, `elevator_count`, `capacity_passengers`) changes via config reload, while using cached/pooled passenger geometries so 6-elevator `extreme` surges maintain smooth FPS without GPU memory leaks.
5. **High-Speed (`50x`) & Error Containment on Live Playback:** If an uploaded `.py` plugin throws or exceeds `allocator_timeout_ms` mid-simulation, `SimulationSession` catches `AllocatorError`, automatically pauses playback, logs a fault error payload to `/ws/sim` clients, and keeps the server alive cleanly.

---

## Organized M4 File Structure

```text
pyproject.toml                        # Phase 1: Add httpx>=0.27 & elevator-sim-web script
src/elevator_sim/web/
├── __init__.py                       # Phase 1 -> 3: Public create_app & run_server exports
├── schemas.py                        # Phase 1: Strict Pydantic REST/WS request & response DTOs
├── session.py                        # Phase 2: Async SimulationSession controller & plugin store
├── app.py                            # Phase 3: FastAPI REST routes, /ws/sim, static mounts
└── __main__.py                       # Phase 3: `python -m elevator_sim.web` uvicorn entrypoint

frontend/
├── index.html                        # Phase 4: Layout, importmap, toolbar, drawers & HUD
├── css/
│   └── styles.css                    # Phase 4: Responsive dark engineering UI + animations
├── vendor/
│   ├── three.module.min.js           # Phase 4: Vendored Three.js ES module (offline-ready)
│   └── OrbitControls.js              # Phase 4: Vendored Three.js OrbitControls ES module
└── js/
    ├── main.js                       # Phase 4: WebSocket + REST client, toolbar, config drawer
    ├── kiosk.js                      # Phase 4: Destination Dispatch Kiosk & assignment banner
    ├── scoreboard.js                 # Phase 4: .py upload & instant benchmark scoreboard
    └── scene3d.js                    # Phase 5: Dynamic 3D cutaway building, doors, pax, cameras

tests/
├── unit/
│   ├── test_web_schemas.py           # Phase 1: Strict Pydantic API schema validation
│   ├── test_web_session.py           # Phase 2: Async SimulationSession lifecycle, kiosk, benchmark
│   └── test_presets_and_boundaries.py# Phase 6: Verified zero web imports in core/gen/alloc/cli
└── integration/
    └── test_web_api.py               # Phase 3 & 6: Full REST, WS /ws/sim, upload & static serving

docs/MASTER_ROADMAP.md                # Phase 6: Update M4 -> Done, Total -> 78% Complete
```

---

## Implementation & Testing Methodology

1. **Backend-First Contract Verification (Phases 1–3):** Build and TDD-test all Pydantic schemas (`schemas.py`), async state orchestration (`session.py`), and FastAPI/WebSocket endpoints (`app.py`) via `TestClient` + `asyncio` before wiring frontend JS so the wire protocol is 100% frozen and machine-verified.
2. **Offline Three.js Vendoring (Phase 4):** Download exact matching ESM releases of `three.module.min.js` and `OrbitControls.js` (rewriting any bare `'three'` import if needed to match `<script type="importmap">`) into `frontend/vendor/` and test that `GET /vendor/three.module.min.js` and `GET /vendor/OrbitControls.js` serve HTTP 200 with zero external requests.
3. **Browser & End-to-End Integration Check (Phase 6):** Verify served HTML/JS/CSS syntax, API endpoints, WebSocket streaming, live kiosk calls, `.py` uploads, benchmark table execution, and Item 10 CSV download in an actual browser or FastAPI + JS module integrity check.

---

## Phase Partitioning

| Phase | Band Impact | Deliverable | Primary Verification File |
| :---: | :---: | :--- | :--- |
| **Phase 1** | `+2%` | Install `[web]` deps (`fastapi`, `uvicorn`, `python-multipart`, `httpx`, `websockets`), `pyproject.toml`, `web/schemas.py` | `tests/unit/test_web_schemas.py` |
| **Phase 2** | `+5%` | Async `SimulationSession` controller (`play`/`pause`/`step`/`reset`, `kiosk_call`, uploads, `benchmark`, exports) | `tests/unit/test_web_session.py` |
| **Phase 3** | `+4%` | FastAPI `create_app()`, all REST routes (`/api/*`), `/ws/sim` broadcaster/command handler, `python -m elevator_sim.web` | `tests/integration/test_web_api.py` |
| **Phase 4** | `+4%` | Vendored Three.js ES modules, `frontend/index.html`, `styles.css`, `main.js`, `kiosk.js`, `scoreboard.js` | `tests/integration/test_web_api.py` (asset routes) |
| **Phase 5** | `+3%` | `frontend/js/scene3d.js`: cutaway shafts, dual-sliding doors, status trims, pooled 3D passengers, Orbit/WASD/presets | Browser + Three.js verification |
| **Phase 6** | `+2%` | End-to-end live browser/UI verification, AST isolation guards, `docs/MASTER_ROADMAP.md` (`78% Complete`) | Full `pytest` + `ruff` + live UI check |

---

## Phase 1 (Task 1): Web Dependencies, Schemas & Package Skeleton (`web/schemas.py`)

**Files:**
- Modify: `pyproject.toml` (add `"httpx>=0.27"` to `dev`/`web`, add `elevator-sim-web = "elevator_sim.web.__main__:main"`)
- Install in `.venv`: `.\.venv\Scripts\pip.exe install -e ".[dev,web]"`
- Create: `src/elevator_sim/web/__init__.py`
- Create: `src/elevator_sim/web/schemas.py`
- Create: `tests/unit/test_web_schemas.py`

**Interfaces (`web/schemas.py` — strict Pydantic `BaseModel` with `ConfigDict(extra="forbid")`):**
- `GenerateRequestsResponse`: `(config_hash, request_count, summary, preview_requests)`
- `AllocatorInfo`: `(id, name, version, source)` *(source: `"builtin" | "uploaded"`)*
- `AllocatorListResponse`: `(active_allocator_id, allocators: list[AllocatorInfo])`
- `SelectAllocatorRequest`: `(allocator_id: str = Field(min_length=1))`
- `BenchmarkRunRequest`: `(allocator_ids: list[str] | None = None)` *(if None, runs all registered allocators; rejects empty explicit list)*
- `BenchmarkRunResponse`: `(config_hash, request_count, results: list[dict[str, Any]])`
- `KioskCallRequest`: `(src: StrictInt, target: StrictInt, passenger_count: StrictInt = Field(default=1, ge=1))`
- `WsCommandMessage`: `(cmd: Literal["play", "pause", "step", "set_speed", "reset", "kiosk_call"], speed: float | None = None, src: StrictInt | None = None, target: StrictInt | None = None, passenger_count: StrictInt | None = None)` *(with cross-field checks: `set_speed` requires `0.5 <= speed <= 50.0`; `kiosk_call` requires `src`, `target`, optional `passenger_count >= 1`)*
- `KioskAssignmentPayload`: `(type: Literal["kiosk_assignment"] = "kiosk_assignment", request_id: int, assigned_elevator_id: int, src: int, target: int, passenger_count: int)`

- [ ] **Step 1:** Update `pyproject.toml` and install `.[dev,web]` in `.venv`; verify `fastapi`, `uvicorn`, `multipart`, `httpx`, `websockets` import cleanly.
- [ ] **Step 2:** Write failing tests in `tests/unit/test_web_schemas.py` covering valid payloads, `extra="forbid"`, speed bounds `[0.5, 50.0]`, and `WsCommandMessage` cross-field constraints (TDD Red).
- [ ] **Step 3:** Implement `src/elevator_sim/web/schemas.py` and initial `src/elevator_sim/web/__init__.py`.
- [ ] **Step 4:** Run `.\.venv\Scripts\pytest.exe -v` & `.\.venv\Scripts\ruff.exe check src tests`, commit & push Phase 1.

---

## Phase 2 (Task 2): Thread-Safe Async `SimulationSession` Controller (`web/session.py`)

**Files:**
- Create: `src/elevator_sim/web/session.py`
- Create: `tests/unit/test_web_session.py`

**Interfaces (`SimulationSession`):**
- Manages:
  - `config: SimulationConfig` (loaded from `configs/default_building.json` if present, else `SimulationConfig()`)
  - `requests: list[CallRequest]` (initially generated via `RequestGenerator(config).generate()`)
  - `allocator_registry`: ordered dict mapping `allocator_id` (`fcfs`, `nearest`, `scan`, `smart_dd`, plus uploaded plugin IDs `upload_<slug>_<n>`) -> factory / metadata + temp `.py` directory cleaned on teardown (`close()`)
  - `active_allocator_id: str` (defaults `"smart_dd"`)
  - `engine: SimulationEngine`
  - Playback state: `is_playing: bool`, `speed: float = 1.0`, `last_error: str | None = None`
  - Subscriber WS queues: `subscribe() -> asyncio.Queue[dict[str, Any]]`, `unsubscribe(q)`
  - Delta tracking cursor `_last_stop_event_idx: int` to extract newly completed alightings (`[{"elevator_id", "floor", "alighted", "t"}]`) since last broadcast frame for smooth 3D passenger exit animations!
- Key async/sync methods:
  - `async def get_frame_payload(self) -> dict[str, Any]` *(wraps `engine.get_ui_frame(is_playing, speed)` + `building` topology `{min_floor, max_floor, lobby_floor, floor_height_m, elevator_count, capacity_passengers}` + `alighting_bursts` + `active_allocator_id` + `last_error`)*
  - `async def set_config(self, payload: dict[str, Any]) -> SimulationConfig` *(validates via `SimulationConfig.model_validate`, regenerates requests cleanly, resets engine & broadcasts frame)*
  - `async def generate_requests(self) -> GenerateRequestsResponse` *(regenerates from active config, reloads engine at `t=0`, broadcasts)*
  - `async def load_uploaded_requests(self, filename: str, raw_bytes: bytes) -> dict[str, Any]` *(validates `.csv`/`.json` via temp file + `load_requests(..., config=self.config)`, resets engine, broadcasts)*
  - `async def upload_allocator(self, filename: str, raw_bytes: bytes) -> AllocatorInfo` *(validates `.py`, size `<= 256 KB`, loads cleanly via `AlgorithmLoader.load_from_file(..., wrap_protected=True)`, registers unique ID + path)*
  - `async def select_allocator(self, allocator_id: str) -> AllocatorInfo` *(re-instantiates / swaps allocator cleanly, resets engine at `t=0`, broadcasts)*
  - `async def handle_kiosk_call(self, src: int, target: int, passenger_count: int = 1) -> dict[str, Any]` *(calls `engine.inject_live_call`, broadcasts frame, returns `KioskAssignmentPayload`)*
  - `async def play(self)` / `pause(self)` / `set_speed(speed)` / `step_seconds(seconds: float = 1.0)` / `reset(self)`
  - `async def advance_playback(self, wall_dt_s: float) -> bool` *(advances physics when `is_playing`; uses time accumulator + bounded sub-steps per call e.g. `<= 60` ticks/frame so `50x` never freezes event loop; catches `AllocatorError` and sets `is_playing=False` + error broadcast cleanly)*
  - `async def run_benchmark(self, allocator_ids: Sequence[str] | None = None) -> BenchmarkRunResponse` *(snapshots current `(config, requests)` under lock, runs headless simulations off-loop via `asyncio.to_thread`, caches Item 10 CSV logs or sorts results by `avg_total_time_s`)*
  - `async def export_item10_csv(self) -> str`

- [ ] **Step 1:** Write failing unit tests in `tests/unit/test_web_session.py` (config update + reset, generate, CSV request upload, `.py` plugin upload valid & invalid, select, kiosk live allocation, step +1s & reset, `50x` playback advance cleanly finishing without blocking, parallel benchmark vs live isolation).
- [ ] **Step 2:** Verify TDD Red failure.
- [ ] **Step 3:** Implement `src/elevator_sim/web/session.py`.
- [ ] **Step 4:** Run full `pytest -v` & `ruff check src tests`, commit & push Phase 2.

---

## Phase 3 (Task 3): FastAPI REST Routes, `/ws/sim` WebSocket & Entrypoint (`web/app.py`, `web/__main__.py`)

**Files:**
- Create: `src/elevator_sim/web/app.py`
- Create: `src/elevator_sim/web/__main__.py`
- Modify: `src/elevator_sim/web/__init__.py` (export `create_app`, `SimulationSession`)
- Create: `tests/integration/test_web_api.py`

**Interfaces (`web/app.py`):**
- `create_app(session: SimulationSession | None = None, frontend_dir: Path | None = None) -> FastAPI`:
  - Lifespan starts background 25 Hz playback loop task driving `session.advance_playback(dt)` & broadcasting frames to active `/ws/sim` subscribers, cancelling cleanly + closing `session` on shutdown.
  - Endpoints:
    - `GET /api/health` -> `{"status": "ok"}`
    - `GET /api/config` -> `session.config.model_dump()`
    - `POST /api/config` -> `422` / `400` on invalid config; updates & returns config JSON
    - `POST /api/generate` -> returns `GenerateRequestsResponse`
    - `POST /api/requests/upload` (multipart `file: UploadFile`) -> `400` on bad CSV/JSON or bounds violation
    - `GET /api/export/requests` & `GET /api/export/config` -> `application/json` attachment download
    - `GET /api/allocators` -> `AllocatorListResponse`
    - `POST /api/allocators/upload` (multipart `file: UploadFile`) -> `400` on bad `.py` plugin, registers & returns `AllocatorInfo`
    - `POST /api/allocators/select` -> `404` on unknown ID, switches active allocator & resets
    - `POST /api/benchmark` -> runs selected or all allocators, returns sorted `BenchmarkRunResponse`
    - `GET /api/export/log` -> `text/csv; charset=utf-8` download (`Content-Disposition: attachment; filename="elevator_item10_log.csv"`)
    - `WebSocket /ws/sim`: sends initial `frame` on connect, loops receiving JSON commands (`play`, `pause`, `step`, `set_speed`, `reset`, `kiosk_call`) while forwarding broadcast `frame`/`error` messages concurrently (`asyncio.gather` reader + writer tasks with clean disconnect cleanup).
    - Static mounts: serves `frontend/index.html` at `GET /` and mounts `/css`, `/js`, `/vendor` cleanly when `frontend_dir` exists.

- [ ] **Step 1:** Write failing REST + WebSocket tests in `tests/integration/test_web_api.py` using FastAPI `TestClient` (all `/api/*` happy paths + error codes `400`/`404`/`422`, `/ws/sim` connect -> initial frame -> `kiosk_call` -> `kiosk_assignment` + updated frame -> `step` -> `play`/`pause`/`reset`).
- [ ] **Step 2:** Verify TDD Red failure.
- [ ] **Step 3:** Implement `src/elevator_sim/web/app.py`, `src/elevator_sim/web/__main__.py`, and finalize `src/elevator_sim/web/__init__.py`.
- [ ] **Step 4:** Run full `pytest -v` & `ruff check src tests`, commit & push Phase 3.

---

## Phase 4 (Task 4): Offline Three.js Assets, Dashboard Layout & Interactive Panels (`frontend/`)

**Files:**
- Create: `frontend/vendor/three.module.min.js` & `frontend/vendor/OrbitControls.js` *(official Three.js ES modules saved locally, offline-verified)*
- Create: `frontend/index.html`
- Create: `frontend/css/styles.css`
- Create: `frontend/js/kiosk.js`
- Create: `frontend/js/scoreboard.js`
- Create: `frontend/js/main.js`
- Modify: `tests/integration/test_web_api.py` *(verify `GET /`, `/css/styles.css`, `/js/main.js`, `/js/kiosk.js`, `/js/scoreboard.js`, `/vendor/three.module.min.js`, `/vendor/OrbitControls.js` all return HTTP 200)*

**Design & Feature Scope:**
- **Dashboard Layout (`index.html`, `styles.css`):** Crisp full-viewport 3D canvas background/stage with floating glassmorphic top toolbar (`Play/Pause`, `Step +1s`, Speed `0.5x..50x`, `Reset Sim`, `Reset Camera`, camera presets `Overview / Lobby / Follow E#k`, clock `t = ...s`, active allocator badge), collapsible left drawer (Destination Dispatch Kiosk + Config/Traffic Generator + Request Upload), collapsible right drawer (Algorithm `.py` Uploader + Instant Benchmark Scoreboard + Live Metrics HUD + Event Ticker + Item 10 CSV & Config/Requests JSON Downloads).
- **`kiosk.js`:** Builds dynamic `From` / `To` floor dropdowns matching `[min_floor..max_floor]`, group size selector (`1..capacity_passengers`), disables `From == To` cleanly, sends WS `kiosk_call`, displays glowing color-coded assignment banner (`Assigned: Go to Elevator #k`) synchronized with the cabin color palette.
- **`scoreboard.js`:** Handles `.py` file selection + upload to `POST /api/allocators/upload` (showing clear error callout on `400`), switches active allocator (`POST /api/allocators/select`), triggers `POST /api/benchmark` across all registered allocators, and renders sorted scoreboard rows with best-value highlights.
- **`main.js`:** Auto-reconnecting `/ws/sim` client dispatching incoming frames to `scene3d`, `kiosk`, metrics HUD, and recent event feed; binds preset loader (`default_building`, `stress_small_2elev`, `stress_heavy_6elev`), JSON config editor + **Generate & Load**, `.csv`/`.json` request upload, and CSV/JSON exports.

- [ ] **Step 1:** Vendor `three.module.min.js` + `OrbitControls.js` into `frontend/vendor/`, create `frontend/index.html`, `styles.css`, `kiosk.js`, `scoreboard.js`, and `main.js` (with clean placeholder hook if `scene3d.js` is next, or minimal stub until Phase 5).
- [ ] **Step 2:** Add HTTP 200 static asset route assertions to `tests/integration/test_web_api.py`.
- [ ] **Step 3:** Run full `pytest -v` & `ruff check src tests`, commit & push Phase 4.

---

## Phase 5 (Task 5): Three.js 3D Building, Dual-Sliding Doors, Pooled Passengers & Camera Presets (`frontend/js/scene3d.js`)

**Files:**
- Create: `frontend/js/scene3d.js`
- Modify: `frontend/js/main.js` (wire `ElevatorScene3D` frame updates & camera preset controls cleanly if stubbed)
- Modify: `tests/integration/test_web_api.py` (verify `GET /js/scene3d.js` returns HTTP 200)

**3D Visualization Specification (`scene3d.js` — Spec Section 7.1):**
- **Dynamic Building Builder (`rebuildBuilding(buildingMeta)`):**
  - Rebuilds cleanly whenever `(min_floor, max_floor, lobby_floor, floor_height_m, elevator_count)` changes, properly disposing old Three.js geometries/materials/textures.
  - Floor slabs (`min_floor..max_floor`) with crisp canvas-texture floor badges (`B2`, `B1`, `L0`, `1`..`N`), distinct lobby highlight plane (`lobby_floor`), and structural cutaway shaft rails/pillars for each elevator `0..M-1`.
- **Glass-Fronted Cabins, Dual Sliding Doors & Overhead Badges:**
  - Smooth visual interpolation toward `elevator.position_m`, floor-level status lighting & emissive trim matching `state` + `door_obstructed` + full-capacity alerts (`IDLE`=slate, Moving=cyan/blue, `DOORS_OPENING`/`BOARDING`=green, Obstructed=pulsing amber, Full `pax >= cap`=red trim).
  - Left & right sliding door panels animating smoothly across `[0..door_open_ratio]`.
  - Dynamic canvas-texture sprite above each car (`E0 | 4/10 ↑`).
- **Color-Coded 3D Passenger Flow:**
  - Consistent distinct color palette per elevator (`E0..E7` wrapping cleanly).
  - Pooled passenger capsule/head meshes: waiting passengers arranged neatly in shaft-aligned waiting lanes on floor `req.src` colored to their assigned elevator; riding passengers visible inside the glass cabin; short alighting exit animation triggered by `alighting_bursts`.
- **Camera & Navigation Controls:**
  - `OrbitControls` with damping (left-drag orbit, right-drag pan, scroll zoom) + `WASD`/Arrow keyboard panning.
  - Smooth camera presets: `resetCamera()` (optimal 3/4 framed view computed from total height & building width), `setLobbyView()`, and `followElevator(elevId | null)`.

- [ ] **Step 1:** Implement `frontend/js/scene3d.js` and complete `main.js` integration.
- [ ] **Step 2:** Add `GET /js/scene3d.js` check in `tests/integration/test_web_api.py` and verify `pytest -v` & `ruff check src tests`.
- [ ] **Step 3:** Commit & push Phase 5.

---

## Phase 6 (Task 6): End-to-End Live UI Verification, AST Boundaries & Roadmap Closure (`78%`)

**Files:**
- Modify: `tests/unit/test_presets_and_boundaries.py` (assert `web/` boundary separation & verify `core/`, `generator/`, `allocators/`, `cli.py` remain free of web/hardware imports; verify `elevator_sim.web.__all__`)
- Modify: `docs/MASTER_ROADMAP.md` (update `M4` status `Not Started` → `Done`, Total `58% Complete` → `78% Complete`)

**Verification Scope:**
- [ ] **Step 1:** Extend `tests/unit/test_presets_and_boundaries.py` with `test_web_public_exports` and ensure `core/`, `generator/`, `allocators/`, `cli.py` AST boundary checks pass with zero downward leakage.
- [ ] **Step 2:** Start live `uvicorn elevator_sim.web.app:create_app --factory` background server on localhost, open `/` in the **browser** subagent (`Model: "flash"` per guidelines) and visually verify:
  1. 3D building cutaway, elevator cabins, floor labels, and waiting/moving animations render with zero console errors.
  2. Clicking **Play / Pause / Step +1s / Reset Sim / Reset Camera** and camera presets work.
  3. Submitting a live **Destination Dispatch Kiosk** request shows `"Assigned: Go to Elevator #..."`.
  4. Clicking **Run Instant Benchmark** populates the multi-algorithm scoreboard table with `SmartDestinationDispatchAllocator` leading baselines.
  5. Uploading `examples/sample_external_allocator.py` registers it cleanly.
- [ ] **Step 3:** Stop server cleanly, update `docs/MASTER_ROADMAP.md` (`M4` → `Done`, `78% Complete`), run full `.\.venv\Scripts\pytest.exe -v` & `.\.venv\Scripts\ruff.exe check src tests` (100% pass, zero skipped assertions).
- [ ] **Step 4:** Commit & push Phase 6 (`git status` clean).
