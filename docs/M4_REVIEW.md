# Milestone M4 Code Review & Remediation Checklist (`58% → 78%`)

**Reviewed Range:** `ec23985..c757a03` (M4 Phases 1–6)  
**Spec Reference:** [2026-11-30-smart-elevator-simulator-design.md](./superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)  
**Plan Reference:** [M4-web-3d-gui.md](./superpowers/plans/M4-web-3d-gui.md)  
**Roadmap Reference:** [MASTER_ROADMAP.md](./MASTER_ROADMAP.md)  
**Baseline Verification:** `172 passed` (`pytest`), `All checks passed!` (`ruff check src tests`), live Chromium E2E pass on `http://127.0.0.1:8042/`  
**Verdict:** **M4 Exit Gates met; M4.1 hardening fixes applied (`0` Critical, `3` Important, `2` Minor/Polish)**

> **M4.1 Status (Implemented):** All Important (`I1–I3`) and Minor (`M1–M2`) items below have been implemented, regression-tested, and verified cleanly.

---

## 1. Strengths

1. **Strict Downward Isolation:** AST boundary guards verify `core/`, `generator/`, `allocators/`, and `cli.py` contain zero web or hardware imports, while `web/` remains isolated from hardware drivers (`bleak`, `serial`).
2. **Event-Loop Responsiveness & Isolation (`web/session.py`, `web/app.py`):** 25 Hz `/ws/sim` playback uses bounded physics sub-steps (`_MAX_STEPS_PER_TICK = 60`), supporting up to `50x` playback without starving FastAPI REST handlers; `POST /api/benchmark` runs off-loop via `asyncio.to_thread` on isolated engine clones without mutating the live clock.
3. **100% Offline-Ready 3D Frontend (`frontend/`):** Three.js `v0.170.0` (`three.module.min.js` + `OrbitControls.js`) is vendored locally with `<script type="importmap">`, `scene3d.js` maps shafts directly to `floor * floor_height_m` (supporting negative basement floors), passenger meshes reuse shared geometries/materials, and Chromium E2E checks verified live kiosk calls, plugin uploads, cameras, and multi-algorithm benchmarks with zero console errors.

---

## 2. Important Fixes (`I1–I3`)

### `I1` — Lock-Safe Snapshot Reads on `/api/config` and Export Routes (`web/session.py`, `web/app.py`)
- **Finding:** `/api/config` (`GET`), `/api/export/requests`, and `/api/export/config` read `active_session.config` and `active_session.requests` directly without acquiring `active_session._lock`, unlike `export_item10_csv()`. Under concurrent `POST /api/config` or `/api/requests/upload`, requests export could observe mismatched config/request pairs.
- **Fix:** Added `async def get_config_dict()`, `async def export_requests_dict()`, and `async def export_config_json()` inside `SimulationSession` under `self._lock`, and routed `app.py` handlers through them.

### `I2` — Duplicate WebSocket `"error"` Frames on Failed `kiosk_call` / `step` (`web/session.py`, `web/app.py`)
- **Finding:** On `(AllocatorError, ValueError)`, `SimulationSession.handle_kiosk_call` and `step_seconds` published `{"type": "error", ...}` onto subscriber queues *and* re-raised to `_handle_ws_command` in `app.py`, which sent another `await ws.send_json({"type": "error", ...})` — queuing duplicate error frames on the triggering socket.
- **Fix:** Kept asynchronous `self._publish({"type": "error", ...})` strictly for background `advance_playback` faults, while synchronous WS command exceptions surface once via `_handle_ws_command`.

### `I3` — Defensive `assigned_elevator_id` Check & Off-Loop Plugin Validation (`web/session.py`)
- **Finding:** `int(req.assigned_elevator_id or 0)` silently masked a `None` assignment as Elevator `0`, and `AlgorithmLoader.load_from_file(...)` executed synchronously on the asyncio event loop during `POST /api/allocators/upload`.
- **Fix:** Explicitly guard `req.assigned_elevator_id is None` with `RuntimeError`, and run initial `AlgorithmLoader.load_from_file(...)` inside `await asyncio.to_thread(...)`.

---

## 3. Minor & UI Polish (`M1–M2`)

- **`M1` (`frontend/js/main.js`):** Replaced partial `PRESET_PATCHES` with `CANONICAL_PRESETS` containing full `schema_version`, `doors`, `simulation`, `traffic`, `building`, and `elevators` fields matching `configs/*.json`, so preset buttons restore clean baseline settings even after custom JSON edits.
- **`M2` (`frontend/css/styles.css`, `frontend/js/main.js`, `frontend/js/scene3d.js`):** Capped `#badge-active-allocator` width (`120px` ellipsis), added dynamic `--drawer-top` `ResizeObserver` tracking on `#top-toolbar` (verified `8.8px` clean gap with zero overlap at `1280x800` in Chromium), and widened `resetCamera()` default distance (`Math.max(totalHeight * 1.18, totalWidth * 1.35)`).
