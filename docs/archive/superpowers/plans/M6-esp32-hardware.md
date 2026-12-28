# M6: ESP32 Hardware-in-the-Loop (WiFi / BLE) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended for parallelizable hardware/firmware/UI phases) or `superpowers:executing-plans` (phase-by-phase sequential execution). Steps use checkbox (`- [ ]`) syntax for tracking. Commit and push to `origin/main` at the end of every phase.

**Goal:** Connect a physical (or loopback-emulated) ESP32 microcontroller as a real-time remote `Allocator` over dual transports (**WiFi HTTP** and **BLE Nordic UART Service**), complete with resilient fallback to `SmartDestinationDispatchAllocator`, C++17 PlatformIO firmware (`ArduinoJson` + WiFi/BLE), latency/fallback telemetry, CLI flags, and Web 3D UI integration (`86% → 95%`, Ex3 Items 3 & 11).

**Architecture:** All hardware adapters, transports, wire codecs, and telemetry live in a dedicated sibling package `src/elevator_sim/hardware/`, depending downward **only** on `elevator_sim.core` and `elevator_sim.allocators`. `core/`, `generator/`, and `allocators/` stay 100% pure of socket/HTTP/BLE/serial imports (`test_presets_and_boundaries.py` AST boundary guards stay green). Embedded allocation logic runs on the ESP32 (`firmware/esp32_allocator/`) using pure C++17 static arrays mirroring `SmartDestinationDispatchAllocator`, communicating via a compact NDJSON/HTTP JSON wire contract (`< 2 KB` for 8–16 elevators) with configurable timeout (`250.0 ms` default), automatic `SmartDestinationDispatchAllocator` fallback, and a trip-cooldown circuit breaker so hardware stalls never freeze playback or strand passengers.

**Tech Stack:** Python `>=3.11` (`.venv`), Pydantic v2, `httpx>=0.27` (persistent HTTP keep-alive for WiFi), `bleak>=0.22` (optional `[hardware]` extra for BLE NUS with lazy import and mockable client factory), FastAPI + Vanilla ESM + Three.js (`frontend/`), PlatformIO C++17 (`esp32dev`, `ArduinoJson@^7`, `WiFi`/`WebServer`, `BLEDevice`).

**Spec & Roadmap:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Section 8: ESP32 Hardware Integration Seam; Section 6.7: `Allocator` ABC; Section 7.3: Web API; Ex3 Items 3, 10, 11)
- `docs/MASTER_ROADMAP.md` (Milestone `M6: 86% → 95%`, Ex3 Items 3 & 11, Cross-Cutting Risk Register)
- `docs/M5_REVIEW.md` (M5 exit baseline: `252 passed`, `ruff check src tests scripts` `All checks passed!`)

---

## Global Constraints

- **Downward Layer Isolation Preserved:** `src/elevator_sim/core/`, `src/elevator_sim/generator/`, and `src/elevator_sim/allocators/` MUST keep zero external imports from `{fastapi, uvicorn, starlette, websockets, bleak, serial, socket, http, urllib, requests, httpx}` and zero imports from `elevator_sim.hardware` or `elevator_sim.web`.
- **Hardware Layer Isolation:** `src/elevator_sim/hardware/` MUST import only downward (`stdlib`, `pydantic`, `httpx`, lazy `bleak`, `elevator_sim.core`, `elevator_sim.allocators`) and MUST have zero imports from `elevator_sim.web`, `elevator_sim.cli`, `fastapi`, `uvicorn`, or `starlette`.
- **Web BLE/Serial Driver Isolation:** `src/elevator_sim/web/` MAY import factory/config symbols from `elevator_sim.hardware` (`create_esp32_allocator`, `ESP32Allocator`, `ESP32HardwareConfig`), while `bleak` / `serial` remain lazily imported ONLY inside `src/elevator_sim/hardware/ble_transport.py`.
- **Zero Physical Hardware Required for CI:** Every unit and integration test MUST run offline and deterministically without a physical ESP32 dongle (`WifiHttpTransport` tested against an in-process `http.server` / loopback server; `BleUartTransport` tested with an injected in-memory mock NUS client).
- **Zero Skipped or Relaxed Assertions:** All `pytest` tests pass with zero `@pytest.mark.skip`, zero `xfail`, and strict bounds; `ruff check src tests scripts` passes with zero warnings (`line-length = 100`, `select = ["E", "F", "I", "UP", "B"]`).
- **Windows PowerShell & UTF-8 LF Hygiene:** All `.py`, `.md`, `.ini`, `.h`, `.cpp`, `.html`, `.js`, `.css` files use UTF-8 with `\n` (LF) line endings. All commands execute via `.\.venv\Scripts\` chained with `; if ($LASTEXITCODE -eq 0) { ... }`.

## Review Focus

1. **Payload Byte-Budget Overflow on Large Fleets (`8–16` elevators):** Sending verbose keys or oversized payloads overflows ESP32 static JSON buffers (`2048 B`) or stalls BLE GATT writes -> `encode_allocation_request` enforces compact keys (`v`, `req`, `bldg`, `elevs`, rounded `fl`), verified `< 1400 B` for 8 elevators and `< 2048 B` for 16 elevators.
2. **Invalid / Spoofed / Out-of-Bounds Hardware Responses:** ESP32 returning corrupted JSON, boolean `true`/`false` for `elevator_id`, float `1.0`, out-of-range `elevator_id`, or unsafe `stop_queue_override` MUST fail `decode_allocation_response` with `HardwareProtocolError`, increment `protocol_error_count`, and fall back cleanly to `SmartDestinationDispatchAllocator` when `fallback_on_error=True`.
3. **Synchronous `allocate()` Called Inside FastAPI Async Event Loop:** `BleUartTransport` uses async `bleak` calls, while `SimulationEngine.step()` invokes synchronous `Allocator.allocate()` inside FastAPI's running event loop (`advance_playback` / `handle_kiosk_call`) -> calling `asyncio.run()` would crash with `RuntimeError`. `BleUartTransport` MUST marshal BLE coroutines onto a dedicated daemon `_BleLoopWorker` thread via `asyncio.run_coroutine_threadsafe(...).result(timeout=...)`.
4. **Mid-Simulation Hardware Unplug Stalling 3D Playback:** Unplugging the ESP32 on call 10 of a 111-call wave must not stall for `111 * 250 ms = 27.75 s` nor strand passengers -> `ESP32Allocator` combines per-call `timeout_ms` (`250.0` default) with a configurable circuit breaker (`circuit_breaker_threshold: int = 5`, `circuit_breaker_cooldown_s: float = 5.0`) that bypasses repeated dead calls directly to `SmartDestinationDispatchAllocator` until cooldown probes recovery.
5. **BLE GATT Fragmentation & Stale Buffer Contamination Across Timeouts:** 20-byte MTU notifications split NDJSON frames across multiple RX callbacks, and a timed-out frame arriving late must not be read as the answer to a subsequent request -> `BleUartTransport` clears its RX accumulator per request and correlates response `req_id` when present (or drains stale lines before writing the next request).

---

## Organized M6 File Structure

```text
pyproject.toml                                 # Phase 1: move httpx>=0.27 to deps / [hardware], add bleak>=0.22 extra

src/elevator_sim/hardware/
├── __init__.py                                # Phase 1–2: public hardware exports + factory
├── config.py                                  # Phase 1: ESP32HardwareConfig (Pydantic strict schema)
├── errors.py                                  # Phase 1: HardwareError, HardwareProtocolError, HardwareTransportError, HardwareDependencyError
├── wire.py                                    # Phase 1: compact request/response JSON codec + size guard
├── transports.py                              # Phase 2: HardwareTransport Protocol, HardwareTelemetry, WifiHttpTransport
├── ble_transport.py                           # Phase 2: BleUartTransport (NUS UUIDs, MTU chunker, _BleLoopWorker)
└── esp32_allocator.py                         # Phase 2: ESP32Allocator(Allocator) + circuit breaker + create_esp32_allocator

firmware/esp32_allocator/
├── platformio.ini                             # Phase 3: esp32dev Arduino env + native host test env
├── include/allocator_logic.h                  # Phase 3: pure C++17 compact structs & scoring API
├── src/allocator_logic.cpp                    # Phase 3: SmartDD embedded port (zero heap allocation)
├── src/main.cpp                               # Phase 3: Dual WiFi HTTP (/health, /allocate) + BLE NUS + LED/Serial
├── test/test_native_allocator/test_allocator.cpp # Phase 3: C++ unit test suite (Unity / PlatformIO native)
└── README.md                                  # Phase 3: pinout, WiFi/BLE modes, build & flash guide

src/elevator_sim/
├── cli.py                                     # Phase 4: --esp32-* flags and --allocator esp32 support
└── web/
    ├── __init__.py                            # Phase 4: export ESP32RegisterRequest, ESP32StatusResponse
    ├── schemas.py                             # Phase 4: add "hardware" source + ESP32 REST schemas
    ├── session.py                             # Phase 4: register_esp32_allocator, status, WS telemetry, cleanup
    └── app.py                                 # Phase 4: POST /api/allocators/esp32, GET /api/allocators/esp32/status

frontend/
├── index.html                                 # Phase 4: compact ESP32 Hardware Node card in right drawer
├── css/styles.css                             # Phase 4: styling for hardware connect form & RTT telemetry pill
├── js/scoreboard.js                           # Phase 4: connect/register ESP32, render [hw] badge & telemetry
└── js/main.js                                 # Phase 4: pass WS hardware_telemetry updates to scoreboard

tests/
├── unit/
│   ├── test_presets_and_boundaries.py         # Phase 1 & 4: update AST boundary tests + add test_hardware_isolation
│   ├── test_esp32_wire.py                     # Phase 1: wire schema, byte-size bounds, error cases
│   ├── test_esp32_allocator.py                # Phase 2: WiFi loopback, BLE chunking, fallback, circuit breaker, telemetry
│   └── test_web_session.py                    # Phase 4: register ESP32 session lifecycle & close cleanup
└── integration/
    ├── test_esp32_hil.py                      # Phase 3: live HTTP loopback ESP32 twin + engine + mid-run unplug + Item 10 CSV
    └── test_web_api.py                        # Phase 4: REST /api/allocators/esp32 + benchmark + Chromium E2E check

docs/
├── M6_HARDWARE_RUNBOOK.md                     # Phase 5: physical flashing, WiFi AP/STA, BLE pairing & troubleshooting
├── M6_REVIEW.md                               # Phase 5: exit-gate verification summary & benchmark metrics
└── MASTER_ROADMAP.md                          # Phase 5: mark M6 -> Done, Total -> 95% Complete
```

---

## Phase Partitioning Overview

| Phase | Band Impact | Deliverable | Primary Tests |
| :---: | :---: | :--- | :--- |
| **Phase 1** | `+2%` (`86% → 88%`) | `hardware/` package scaffold, strict `ESP32HardwareConfig`, error types, compact wire codec (`< 2 KB` budget), `pyproject.toml` deps, AST isolation test | `tests/unit/test_esp32_wire.py`, `tests/unit/test_presets_and_boundaries.py` |
| **Phase 2** | `+2%` (`88% → 90%`) | `WifiHttpTransport`, `BleUartTransport` (NUS + `_BleLoopWorker`), `ESP32Allocator` (timeout, `SmartDD` fallback, circuit breaker, RTT telemetry) | `tests/unit/test_esp32_allocator.py` |
| **Phase 3** | `+2%` (`90% → 92%`) | PlatformIO ESP32 firmware (`allocator_logic.h/.cpp` + `main.cpp` WiFi/BLE + native C++ tests) + local ESP32 HIL twin & full `SimulationEngine` integration tests | `tests/integration/test_esp32_hil.py` (+ `g++`/Unity if available) |
| **Phase 4** | `+2%` (`92% → 94%`) | CLI `--esp32-*` flags + FastAPI `/api/allocators/esp32` + WebSocket `hardware_telemetry` + Three.js Web UI ESP32 control card + live browser E2E check | `tests/unit/test_web_session.py`, `tests/integration/test_web_api.py` |
| **Phase 5** | `+1%` (`94% → 95%`) | `docs/M6_HARDWARE_RUNBOOK.md`, full verification gate (`pytest`, `ruff`, CLI HTTP HIL run, Chromium UI verification), `docs/M6_REVIEW.md`, `MASTER_ROADMAP.md` (`95%`) | Full suite + CLI + Web UI |

---

## Phase 1 (Tasks 1–2): Hardware Config, Errors, Compact Wire Protocol & AST Isolation

### Task 1: Dependencies, Hardware Exceptions & `ESP32HardwareConfig`

**Files:**
- Modify: `pyproject.toml:10-25`
- Create: `src/elevator_sim/hardware/__init__.py`
- Create: `src/elevator_sim/hardware/errors.py`
- Create: `src/elevator_sim/hardware/config.py`
- Test: `tests/unit/test_esp32_wire.py`

**Interfaces:**
- Consumes: `elevator_sim.allocators.base.AllocatorError`, `elevator_sim.core.config.StrictConfigModel`
- Produces:
  - `HardwareError(AllocatorError)`
  - `HardwareTransportError(HardwareError)`
  - `HardwareProtocolError(HardwareError)`
  - `HardwareDependencyError(HardwareError)`
  - `ESP32HardwareConfig(StrictConfigModel)` with fields:
    - `transport: Literal["wifi_http", "ble_uart"] = "wifi_http"`
    - `host: str = Field(default="192.168.4.1", min_length=1)`
    - `port: StrictInt = Field(default=80, ge=1, le=65535)`
    - `ble_device_name: str = Field(default="ElevatorESP32", min_length=1)`
    - `ble_address: str | None = None`
    - `ble_chunk_bytes: StrictInt = Field(default=180, ge=20, le=512)`
    - `timeout_ms: float = Field(default=250.0, gt=0.0, le=10000.0)`
    - `fallback_on_error: bool = True`
    - `connect_on_start: bool = True`
    - `circuit_breaker_threshold: StrictInt = Field(default=5, ge=0)` (`0` disables breaker)
    - `circuit_breaker_cooldown_s: float = Field(default=5.0, ge=0.0)`
    - `health_path: str = Field(default="/health", min_length=1)`
    - `allocate_path: str = Field(default="/allocate", min_length=1)`

- [ ] **Step 1: Write failing config & error hierarchy tests in `tests/unit/test_esp32_wire.py`**

Assert:
1. `issubclass(HardwareError, AllocatorError)` and `HardwareTransportError`, `HardwareProtocolError`, `HardwareDependencyError` all inherit from `HardwareError`.
2. `ESP32HardwareConfig()` defaults match `transport == "wifi_http"`, `host == "192.168.4.1"`, `port == 80`, `timeout_ms == 250.0`, `fallback_on_error is True`, `ble_chunk_bytes == 180`, `circuit_breaker_threshold == 5`, `circuit_breaker_cooldown_s == 5.0`.
3. `ESP32HardwareConfig` rejects unknown keys (`extra="forbid"`), `port=0`, `port=70000`, `timeout_ms=0.0`, `ble_chunk_bytes=10`, and blank `host=""`.

- [ ] **Step 2: Run pytest to verify failure**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_esp32_wire.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'elevator_sim.hardware'`

- [ ] **Step 3: Implement `pyproject.toml`, `errors.py`, `config.py`, and initial `__init__.py`**

1. In `pyproject.toml`: add `"httpx>=0.27"` to `[project].dependencies` (or `[project.optional-dependencies] hardware = ["httpx>=0.27", "bleak>=0.22"]` while keeping `"httpx>=0.27"` in `dev`; recommended: `"httpx>=0.27"` in `dependencies` so `WifiHttpTransport` works out-of-the-box without extras, and add `hardware = ["bleak>=0.22"]`).
2. Implement `errors.py` and `config.py` with exact field types, validators, and docstrings (`StrictConfigModel` base).

- [ ] **Step 4: Run pytest to confirm Task 1 passes**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_esp32_wire.py -v`
Expected: PASS

---

### Task 2: Compact ESP32 Wire Codec (`wire.py`) & AST Isolation Update

**Files:**
- Create: `src/elevator_sim/hardware/wire.py`
- Modify: `src/elevator_sim/hardware/__init__.py`
- Modify: `tests/unit/test_presets_and_boundaries.py:13-43,306-371` (add `test_hardware_public_exports_and_layer_isolation`)
- Modify: `tests/unit/test_esp32_wire.py`

**Interfaces:**
- Consumes: `CallRequestSnapshot`, `BuildingSnapshot`, `AllocationDecision`, `HardwareProtocolError`
- Produces:
  - `WIRE_SCHEMA_VERSION: str = "1.0"`
  - `MAX_WIRE_PAYLOAD_BYTES: int = 2048`
  - `encode_allocation_dict(request: CallRequestSnapshot, building: BuildingSnapshot) -> dict[str, Any]`
  - `encode_allocation_bytes(request: CallRequestSnapshot, building: BuildingSnapshot, *, max_bytes: int = MAX_WIRE_PAYLOAD_BYTES) -> bytes`
  - `decode_allocation_response(raw: bytes | str | dict[str, Any], *, elevator_count: int, expected_request_id: int | None = None) -> tuple[AllocationDecision, dict[str, Any]]` (returns decision + optional firmware metadata `{"algo": str | None, "device_us": float | None}`)

**Exact Compact JSON Schema:**
- Outbound (PC -> ESP32):
  - `"v": "1.0"`
  - `"req": {"id": request.id, "t": round(request.call_time, 3), "src": request.src, "tgt": request.target, "pax": request.passenger_count, "wt": round(request.weight_kg, 1)}`
  - `"bldg": {"t": round(building.current_time_s, 3), "min_f": building.min_floor, "max_f": building.max_floor, "fh": round(building.floor_height_m, 3), "elevs": [{"id": e.id, "fl": round(e.position_m / building.floor_height_m, 2), "dir": int(e.direction), "st": str(e.state), "pax": e.passenger_count, "cap": e.capacity_passengers, "wt": round(e.current_weight_kg, 1), "cap_w": round(e.capacity_kg, 1), "stops": list(e.stop_queue[:16])}, ...]}`
- Inbound (ESP32 -> PC):
  - Requires dict containing strict `int` (not `bool` / `float`) `"elevator_id"` in `[0, elevator_count - 1]`.
  - Optional `"req_id"`: if `expected_request_id is not None` and `"req_id"` is present in response, must equal `expected_request_id` (else `HardwareProtocolError`, preventing stale BLE frame misrouting).
  - Optional `"stop_queue_override"`: `None` or `list` of strict `int`s -> `tuple[int, ...]` (reject `str`, `bool`, floats, `dict`).
  - Optional `"algo"` (`str`) and `"device_us"` (`int | float >= 0`, not `bool`).

- [ ] **Step 1: Add wire codec tests in `tests/unit/test_esp32_wire.py` and isolation test in `tests/unit/test_presets_and_boundaries.py`**

Tests in `test_esp32_wire.py`:
1. `test_encode_compact_payload_fits_under_2kb_for_8_and_16_elevators`: builds `BuildingSnapshot` with `8` and `16` elevators, asserts `len(encode_allocation_bytes(...)) < 1500` (8E) and `< 2048` (16E), and asserts exact JSON keys (`v, req, bldg, elevs`) parse cleanly.
2. `test_encode_raises_protocol_error_when_exceeding_max_bytes`: calls `encode_allocation_bytes(..., max_bytes=64)` -> raises `HardwareProtocolError`.
3. `test_decode_valid_response_with_and_without_override_and_metadata`: checks `AllocationDecision(elevator_id=2, stop_queue_override=(5, 9))` and metadata `{"algo": "esp32_smart_dd", "device_us": 310.0}`.
4. `test_decode_rejects_malformed_boolean_float_out_of_range_and_mismatched_req_id`: tests invalid JSON `b"{bad"`, boolean `{"elevator_id": True}`, float `{"elevator_id": 1.0}`, out-of-range `{"elevator_id": 4}` for `elevator_count=4`, `{"elevator_id": 0, "stop_queue_override": [1, "bad"]}`, and mismatched `{"req_id": 99, "elevator_id": 0}` with `expected_request_id=42` -> all raise `HardwareProtocolError`.

Tests in `tests/unit/test_presets_and_boundaries.py`:
- Add `test_hardware_public_exports_and_layer_isolation` verifying `src/elevator_sim/hardware/` imports **zero** `{elevator_sim.web, elevator_sim.cli, fastapi, uvicorn, starlette, flask}` modules, and verify `core/`, `generator/`, `allocators/` still pass existing AST checks untouched.

- [ ] **Step 2: Run pytest to verify failures**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_esp32_wire.py tests/unit/test_presets_and_boundaries.py -v`
Expected: FAIL on missing `wire.py` symbols and missing boundary test targets

- [ ] **Step 3: Implement `wire.py`, update `hardware/__init__.py`, and finalize boundary test**

Write compact `json.dumps(payload, separators=(",", ":"))` encoder and strict type-checked decoder in `src/elevator_sim/hardware/wire.py`. Export `ESP32HardwareConfig`, errors, and wire functions in `src/elevator_sim/hardware/__init__.py`.

- [ ] **Step 4: Run full unit check & ruff, normalize LF, commit & push Phase 1**

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; [p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n')) for p in Path('src/elevator_sim/hardware').rglob('*.py')] + [p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n')) for p in [Path('pyproject.toml'), Path('tests/unit/test_esp32_wire.py'), Path('tests/unit/test_presets_and_boundaries.py')]]" ; if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\pytest.exe -v } ; if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\ruff.exe check src tests scripts }
```
```powershell
git add pyproject.toml src/elevator_sim/hardware tests/unit/test_esp32_wire.py tests/unit/test_presets_and_boundaries.py ; if ($LASTEXITCODE -eq 0) { git commit -m "feat(m6): add hardware config, errors, and compact ESP32 wire codec" } ; if ($LASTEXITCODE -eq 0) { git push origin main }
```

---

## Phase 2 (Tasks 3–4): WiFi HTTP / BLE UART Transports & Resilient `ESP32Allocator`

### Task 3: `HardwareTransport` Protocol, Telemetry, `WifiHttpTransport` & `BleUartTransport`

**Files:**
- Create: `src/elevator_sim/hardware/transports.py`
- Create: `src/elevator_sim/hardware/ble_transport.py`
- Test: `tests/unit/test_esp32_allocator.py`

**Interfaces:**
- Consumes: `ESP32HardwareConfig`, `HardwareTransportError`, `HardwareProtocolError`, `HardwareDependencyError`
- Produces:
  - `HardwareTelemetry` (`dataclass` with `total_calls`, `hardware_hits`, `fallback_count`, `timeout_count`, `protocol_error_count`, `transport_error_count`, `circuit_open_skips`, `consecutive_failures`, `circuit_open`, `rtt_samples_ms`, `last_rtt_ms`, `last_error`, `last_device_algo`, `last_device_us`, `connected`, `transport_mode`, plus `record_hit(rtt_ms, algo, device_us)`, `record_fallback(kind, reason)`, `reset()`, `to_dict() -> dict[str, Any]` computing `mean_rtt_ms`, `p95_rtt_ms`, `max_rtt_ms`)
  - `HardwareTransport` (`Protocol`): `transport_name: str`, `connect() -> None`, `close() -> None`, `health_check(timeout_s: float) -> dict[str, Any]`, `request_allocation(payload_bytes: bytes, timeout_s: float) -> bytes`
  - `WifiHttpTransport`: persistent `httpx.Client` (base URL `http://{host}:{port}`), optional custom `http_client: httpx.Client | None = None` for dependency injection, `POST {allocate_path}`, `GET {health_path}`.
  - `BleUartTransport`: NUS UUID constants (`NUS_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"`, `NUS_RX_CHAR_UUID = "6e400002-..."`, `NUS_TX_CHAR_UUID = "6e400003-..."`), `_BleLoopWorker` (background `asyncio` thread), `BleClientLike` Protocol (`connect()`, `disconnect()`, `start_notify(uuid, cb)`, `write_gatt_char(uuid, data, response=...)`, `is_connected` property), optional `client_factory: Callable[[str | None, str], BleClientLike] | None = None`, chunks `payload_bytes + b"\n"` in `chunk_bytes` slices, resets RX buffer before each request, parses until `\n` within `timeout_s`.

- [ ] **Step 1: Write failing transport unit tests in `tests/unit/test_esp32_allocator.py`**

Tests:
1. `test_wifi_http_transport_round_trip_and_timeout_errors`: spins up an in-process `ThreadingHTTPServer` (`127.0.0.1:0`) handling `GET /health` and `POST /allocate` (plus a `/slow` delay route and `500` error route); tests `health_check`, `request_allocation` bytes return, `TimeoutError` -> `HardwareTransportError`, HTTP `500` -> `HardwareTransportError`, and clean `close()`.
2. `test_ble_uart_transport_chunks_writes_reassembles_fragmented_ndjson_and_runs_inside_async_loop`: uses an in-memory `MockBleClient` splitting TX notifications into `17`-byte slices across multiple chunks, verifies chunked RX write sizes `<= ble_chunk_bytes`, tests `health_check` ping, tests timeout leaving partial bytes in buffer without poisoning the next request, and tests calling `BleUartTransport.request_allocation` from *inside* `asyncio.run(...)` without event-loop `RuntimeError`!
3. `test_ble_uart_transport_missing_bleak_raises_dependency_error`: when `client_factory is None` and `bleak` is unavailable (monkeypatched `import_module` raising `ImportError`), `connect()` raises `HardwareDependencyError`.

- [ ] **Step 2: Run pytest to verify failures**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_esp32_allocator.py -v`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implement `transports.py` and `ble_transport.py`**

Implement `HardwareTelemetry`, `HardwareTransport`, `WifiHttpTransport`, `_BleLoopWorker`, and `BleUartTransport` with explicit thread-safe locks and timeout cleanup. Ensure `bleak` is only imported lazily inside `_default_ble_client_factory()` so `bleak` is never required for import or mock tests.

- [ ] **Step 4: Run transport tests to verify pass**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_esp32_allocator.py -v`
Expected: PASS

---

### Task 4: `ESP32Allocator(Allocator)`, Fallback, Circuit Breaker & Factory

**Files:**
- Create: `src/elevator_sim/hardware/esp32_allocator.py`
- Modify: `src/elevator_sim/hardware/__init__.py`
- Modify: `tests/unit/test_esp32_allocator.py`

**Interfaces:**
- Consumes: `Allocator`, `SmartDestinationDispatchAllocator`, `ESP32HardwareConfig`, `HardwareTransport`, `HardwareTelemetry`, `encode_allocation_bytes`, `decode_allocation_response`, `WifiHttpTransport`, `BleUartTransport`
- Produces:
  - `ESP32Allocator(Allocator)`:
    - `name = "ESP32HardwareAllocator"`, `version = "1.0"`
    - `__init__(self, *, config: ESP32HardwareConfig | None = None, transport: HardwareTransport | None = None, fallback_allocator: Allocator | None = None, clock: Callable[[], float] = time.monotonic) -> None`
    - `on_simulation_start(self, config: SimulationConfig) -> None`
    - `allocate(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> AllocationDecision`
    - `health_check(self) -> dict[str, Any]`
    - `get_telemetry(self) -> dict[str, Any]`
    - `close(self) -> None`
  - `create_esp32_allocator(config: ESP32HardwareConfig | None = None, *, transport: HardwareTransport | None = None) -> ESP32Allocator`

- [ ] **Step 1: Add failing `ESP32Allocator` tests in `tests/unit/test_esp32_allocator.py`**

Tests:
1. `test_esp32_allocator_valid_decision_records_rtt_and_metadata`: mocks transport returning `{"req_id": 1, "elevator_id": 2, "algo": "esp32_dd", "device_us": 450}` -> returns `AllocationDecision(elevator_id=2)`, `hardware_hits == 1`, `fallback_count == 0`, `last_rtt_ms > 0`, `last_device_algo == "esp32_dd"`.
2. `test_esp32_allocator_falls_back_to_smart_dd_on_timeout_protocol_error_and_oob_id`: verifies `TimeoutError`/`HardwareTransportError`, malformed JSON, and `elevator_id = 99` all invoke `SmartDestinationDispatchAllocator`, record exact counters (`timeout_count`, `protocol_error_count`, `fallback_count`), and emit structured `warnings.warn(...)` / `last_error` without raising when `fallback_on_error=True`.
3. `test_esp32_allocator_raises_when_fallback_disabled`: sets `fallback_on_error=False` -> timeout raises `AlgorithmTimeoutError`; bad payload raises `AlgorithmExecutionError`.
4. `test_esp32_allocator_circuit_breaker_opens_and_recovers_after_cooldown`: uses fake monotonic clock + threshold `3`, cooldown `5.0 s`; verifies calls `1..3` hit transport and fail (`fallback_count == 3`), call `4` at `+1.0 s` skips transport immediately (`circuit_open_skips == 1`, transport call count still `3`), call `5` at `+5.5 s` probes transport and succeeds (`circuit_open is False`, `hardware_hits == 1`).

- [ ] **Step 2: Run pytest to verify failure**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_esp32_allocator.py -v`
Expected: FAIL (`ImportError: cannot import name 'ESP32Allocator'`)

- [ ] **Step 3: Implement `esp32_allocator.py` and re-export in `hardware/__init__.py`**

Implement `ESP32Allocator` + `create_esp32_allocator` strictly matching interface and circuit-breaker semantics, using `warnings.warn` for hardware fallbacks and forwarding `on_simulation_start(config)` to `_fallback` (`SmartDestinationDispatchAllocator`).

- [ ] **Step 4: Verify all tests + ruff, normalize LF, commit & push Phase 2**

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; [p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n')) for p in Path('src/elevator_sim/hardware').rglob('*.py')] + [Path('tests/unit/test_esp32_allocator.py').write_bytes(Path('tests/unit/test_esp32_allocator.py').read_bytes().replace(b'\r\n', b'\n'))]" ; if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\pytest.exe -v } ; if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\ruff.exe check src tests scripts }
```
```powershell
git add src/elevator_sim/hardware tests/unit/test_esp32_allocator.py ; if ($LASTEXITCODE -eq 0) { git commit -m "feat(m6): add WiFi HTTP, BLE NUS transports and resilient ESP32Allocator" } ; if ($LASTEXITCODE -eq 0) { git push origin main }
```

---

## Phase 3 (Tasks 5–6): ESP32 Dual-Transport C++17 Firmware & Headless HIL Integration

### Task 5: PlatformIO ESP32 Firmware (`firmware/esp32_allocator/`)

**Files:**
- Create: `firmware/esp32_allocator/platformio.ini`
- Create: `firmware/esp32_allocator/include/allocator_logic.h`
- Create: `firmware/esp32_allocator/src/allocator_logic.cpp`
- Create: `firmware/esp32_allocator/src/main.cpp`
- Create: `firmware/esp32_allocator/test/test_native_allocator/test_allocator.cpp`
- Create: `firmware/esp32_allocator/README.md`

**Exact Firmware Constants & Port Contract:**
- `MAX_ELEVATORS = 16`, `MAX_STOPS = 16` (fixed static structs; zero dynamic `std::vector` / `String` inside scoring math).
- `SmartDDParams`: `alpha = 0.65f`, `grouping_bonus_s = 1.5f`, `overload_penalty_s = 120.0f` (matching tuned Python defaults from M5).
- Kinematical defaults when not transmitted (`max_speed_mps = 2.5f`, `accel_mps2 = 1.0f`, `door_cycle_s = 5.3f` for open `1.5` + min_dwell `2.0` + close `1.8`).
- `allocator_logic.h` exposes `int select_best_elevator(const CompactRequest& req, const CompactBuilding& bldg, const SmartDDParams& params)` returning `0..bldg.elevator_count - 1` (fallback `0` if empty).
- `main.cpp`:
  - Supports `#define TRANSPORT_WIFI_HTTP` and/or `#define TRANSPORT_BLE_UART` (PlatformIO envs `[env:esp32_wifi]`, `[env:esp32_ble]`, `[env:esp32_dual]`, plus `[env:native]` for host tests).
  - WiFi mode connects STA (configurable `WIFI_SSID` / `WIFI_PASS` build flags) or starts SoftAP `"ElevatorESP32-Setup"` (`192.168.4.1`, pass `"elevator123"`), serves `GET /health` and `POST /allocate` on port `80`.
  - BLE mode initializes `BLEDevice::init("ElevatorESP32")` with NUS UUIDs (`6E400001-...`, RX `6E400002-...`, TX `6E400003-...`), buffers `\n`-delimited NDJSON up to `2048` bytes, responds `{"req_id":...,"elevator_id":...,"stop_queue_override":null,"algo":"esp32_smart_dd","device_us":...}\n` in chunked notifications (`<= 180` bytes).
  - Parses incoming JSON via `ArduinoJson` `JsonDocument` matching `wire.py` exact keys (`v, req{id,t,src,tgt,pax,wt}, bldg{t,min_f,max_f,fh,elevs[{id,fl,dir,st,pax,cap,wt,cap_w,stops}]}`).

- [ ] **Step 1: Write PlatformIO config (`platformio.ini`), pure C++17 `allocator_logic.h/.cpp`, and `test_allocator.cpp`**

Create pure C++17 scoring module (zero Arduino headers in `allocator_logic.h/.cpp`) + unit tests covering: idle nearest selection, co-directional grouping preference (`grouping_bonus_s`), overloaded weight/pax avoidance (`overload_penalty_s`), and 16-elevator max fleet boundary.

- [ ] **Step 2: Write `main.cpp` and `firmware/esp32_allocator/README.md`**

Implement dual-transport JSON handler (`GET /health`, `POST /allocate`, BLE NUS callback + ping `{"cmd":"ping"}` health response), Serial status telemetry at `115200` baud, and onboard LED (`GPIO 2`) blink per decision.

- [ ] **Step 3: Compile & run C++ unit test locally if `g++` / `pio` is available (else syntax-check with Python/toolchain script)**

Check compiler availability (`Get-Command g++,pio -ErrorAction SilentlyContinue`); if `pio` or `g++` is present, compile and execute `test_allocator.cpp` against `allocator_logic.cpp` and assert exit code `0`.

---

### Task 6: Loopback ESP32 HIL Device Twin & End-to-End `SimulationEngine` Integration Tests

**Files:**
- Create: `tests/integration/test_esp32_hil.py`

**Interfaces:**
- Consumes: `SimulationConfig`, `SimulationEngine`, `RequestGenerator`, `ESP32Allocator`, `ESP32HardwareConfig`, `create_esp32_allocator`, `SmartDestinationDispatchAllocator`
- Tests real `SimulationEngine` runs end-to-end against an in-process HTTP ESP32 device twin (`ThreadingHTTPServer` implementing exact wire schema from `wire.py` and `firmware/esp32_allocator/src/main.cpp`):
  1. `test_esp32_http_loopback_end_to_end_completes_heavy_wave_and_item10_csv`: Runs `configs/default_building.json` (`duration_s=90.0`) via `ESP32Allocator` connected to loopback HTTP ESP32 twin -> `res.unserved_requests == 0`, `res.completed_requests == res.total_requests`, `telemetry["hardware_hits"] == res.total_requests`, `telemetry["fallback_count"] == 0`, Item 10 CSV parses and passes `boarded == alighted == total_pax` conservation!
  2. `test_esp32_mid_run_disconnect_falls_back_with_zero_stranding_and_bounded_runtime`: ESP32 twin intentionally drops connection / stalls after call #15 -> `SimulationEngine` finishes all requests cleanly (`unserved_requests == 0`), `telemetry["fallback_count"] > 0`, `telemetry["hardware_hits"] >= 15`, circuit breaker trips (`telemetry["circuit_open_skips"] > 0`), preventing 250ms-per-call hang!
  3. `test_esp32_ble_in_process_hil_simulation_parity`: Uses mock fragmented BLE NUS device implementing `wire.py` schema over 40-byte chunks -> finishes `SimulationEngine` (`unserved_requests == 0`, `fallback_count == 0`, exact conservation).

- [ ] **Step 1: Write `tests/integration/test_esp32_hil.py`**
- [ ] **Step 2: Run `.\.venv\Scripts\pytest.exe tests/integration/test_esp32_hil.py -v`**
Expected: `3 passed` (all zero stranding, zero hangs)
- [ ] **Step 3: Run full `pytest -v` and `ruff check src tests scripts`, normalize LF, commit & push Phase 3**

```powershell
git add firmware/esp32_allocator tests/integration/test_esp32_hil.py ; if ($LASTEXITCODE -eq 0) { git commit -m "feat(m6): add ESP32 WiFi/BLE firmware and headless HIL integration tests" } ; if ($LASTEXITCODE -eq 0) { git push origin main }
```

---

## Phase 4 (Tasks 7–9): CLI, FastAPI Web Bridge & Interactive 3D Web UI Hardware Integration

### Task 7: CLI ESP32 Support (`src/elevator_sim/cli.py`)

**Files:**
- Modify: `src/elevator_sim/cli.py`
- Modify: `tests/unit/test_presets_and_boundaries.py` (`test_cli_has_zero_web_or_hardware_imports`: permit `"elevator_sim.hardware"` internal prefix while STILL forbidding `bleak`, `serial`, `httpx`, `socket`, `urllib`, `http`, `websockets` directly in `cli.py`)
- Modify: `tests/integration/test_esp32_hil.py` (add `test_cli_resolves_and_runs_esp32_wifi_against_loopback_server`)

**CLI Flags Added to `build_arg_parser()`:**
- `--esp32-transport` (`choices=["wifi_http", "ble_uart"]`, default `"wifi_http"`)
- `--esp32-host` (default `"192.168.4.1"`)
- `--esp32-port` (type `int`, default `80`)
- `--esp32-ble-name` (default `"ElevatorESP32"`)
- `--esp32-timeout-ms` (type `float`, default `250.0`)
- `--no-esp32-fallback` (`action="store_true"`)
- Support `"esp32"` inside `--allocator` (e.g. `--allocator esp32` or `--allocator smart_dd,esp32` or `--allocator all,esp32`), closing hardware transports in a `finally:` block after `run_benchmark_suite`!

- [ ] **Step 1: Write failing CLI ESP32 integration test in `tests/integration/test_esp32_hil.py`**

Starts loopback HTTP ESP32 twin on ephemeral port, runs `cli.main(["--config", "configs/stress_small_2elev.json", "--allocator", "smart_dd,esp32", "--esp32-transport", "wifi_http", "--esp32-host", "127.0.0.1", "--esp32-port", str(port), "--out-json", str(out_json)])` -> verifies exit code `0`, JSON contains 2 results (`SmartDestinationDispatchAllocator` and `ESP32HardwareAllocator`) both with `unserved_requests == 0`!

- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Update `src/elevator_sim/cli.py` and `tests/unit/test_presets_and_boundaries.py`**
- [ ] **Step 4: Run `.\.venv\Scripts\pytest.exe tests/integration/test_esp32_hil.py tests/unit/test_presets_and_boundaries.py -v` -> verify PASS**

---

### Task 8: FastAPI Web Schemas, `SimulationSession` & REST/WS Endpoints (`src/elevator_sim/web/`)

**Files:**
- Modify: `src/elevator_sim/web/schemas.py`
- Modify: `src/elevator_sim/web/__init__.py`
- Modify: `src/elevator_sim/web/session.py`
- Modify: `src/elevator_sim/web/app.py`
- Modify: `tests/unit/test_web_session.py`
- Modify: `tests/integration/test_web_api.py`

**Interfaces:**
- `AllocatorInfo.source: Literal["builtin", "uploaded", "hardware"]`
- `ESP32RegisterRequest(_StrictApiModel)`:
  - `allocator_id: str = Field(default="esp32", min_length=1)`
  - `transport: Literal["wifi_http", "ble_uart"] = "wifi_http"`
  - `host: str = Field(default="192.168.4.1", min_length=1)`
  - `port: StrictInt = Field(default=80, ge=1, le=65535)`
  - `ble_device_name: str = Field(default="ElevatorESP32", min_length=1)`
  - `ble_address: str | None = None`
  - `timeout_ms: float = Field(default=250.0, gt=0.0, le=10000.0)`
  - `fallback_on_error: bool = True`
  - `circuit_breaker_threshold: StrictInt = Field(default=5, ge=0)`
  - `circuit_breaker_cooldown_s: float = Field(default=5.0, ge=0.0)`
  - `select_immediately: bool = True`
- `ESP32StatusResponse(_StrictApiModel)`:
  - `registered: bool`
  - `allocator_id: str | None`
  - `health_ok: bool`
  - `detail: str`
  - `health: dict[str, Any] | None = None`
  - `telemetry: dict[str, Any] | None = None`
- `SimulationSession`:
  - `register_esp32_allocator(self, req: ESP32RegisterRequest, *, allocator_factory: Callable[[], Allocator] | None = None) -> ESP32StatusResponse` — closes any prior registered hardware allocator under `allocator_id`, probes `health_check()` off the event loop via `asyncio.to_thread` (never raising 500 on offline ESP32 if `fallback_on_error=True`; instead sets `health_ok=False, detail=...`), registers `source="hardware"` entry, optionally switches active allocator and resets engine.
  - `get_esp32_status(self, allocator_id: str = "esp32") -> ESP32StatusResponse`
  - `_build_frame_unlocked()`: adds `"hardware_telemetry": alloc.get_telemetry()` if active engine allocator has `get_telemetry`, else `None`.
  - `close()`: closes all managed hardware allocators cleanly (`close()`).
- REST endpoints (`app.py`):
  - `POST /api/allocators/esp32` (`response_model=ESP32StatusResponse`)
  - `GET /api/allocators/esp32/status` (`response_model=ESP32StatusResponse`)

- [ ] **Step 1: Add failing session & FastAPI API tests (`test_web_session.py`, `test_web_api.py`)**

Tests:
1. Session lifecycle: `register_esp32_allocator` against loopback HTTP ESP32 twin -> lists `[hw]` entry in `list_allocators()`, `select_allocator("esp32")`, runs `handle_kiosk_call` + `step_seconds`, verifies `frame["hardware_telemetry"]["hardware_hits"] >= 1`, verifies `close()` cleans up transport.
2. REST API `/api/allocators/esp32` + `/api/allocators/esp32/status` + `/api/benchmark` with `allocator_ids=["smart_dd", "esp32"]` -> `200 OK`, both results have `unserved_requests == 0`, and `/api/export/log` exports valid Item 10 CSV.

- [ ] **Step 2: Run targeted web tests to verify failure**
- [ ] **Step 3: Implement schemas, session methods, and FastAPI routes cleanly**
- [ ] **Step 4: Run targeted web tests to verify pass**

---

### Task 9: 3D Web UI ESP32 Control Panel (`frontend/`) & Chromium Verification

**Files:**
- Modify: `frontend/index.html:282-335`
- Modify: `frontend/css/styles.css`
- Modify: `frontend/js/scoreboard.js`
- Modify: `frontend/js/main.js`
- Modify: `tests/integration/test_web_api.py` (assert `/`, `/js/scoreboard.js` expose `btn-connect-esp32`)

**UI Elements (`frontend/index.html` inside Algorithm & Scoreboard card):**
- Compact sub-card `#esp32-panel`:
  - `#esp32-transport` (`wifi_http` / `ble_uart`)
  - `#esp32-host` (default `192.168.4.1`), `#esp32-port` (default `80`), `#esp32-ble-name` (default `ElevatorESP32`), `#esp32-timeout-ms` (default `250`)
  - `#btn-connect-esp32` ("Connect ESP32")
  - `#esp32-status-pill` (`Disconnected` / `Connected` / `Fallback Mode`) + live counters `#esp32-telemetry-line` (`RTT: -- ms | Hits: 0 | Fallbacks: 0`)
- Behavior (`scoreboard.js` & `main.js`):
  - Selecting `[hw]` source in `#select-allocator` tags option `[hw]` and switches active allocator seamlessly.
  - Clicking `#btn-connect-esp32` POSTs `/api/allocators/esp32`, updates `#esp32-status-pill` & `#esp32-telemetry-line`, calls `refreshAllocators()` + `onAllocatorChanged(...)`.
  - Every incoming WebSocket `frame` with `frame.hardware_telemetry` updates `#esp32-telemetry-line` live in 3D playback!

- [ ] **Step 1: Add UI DOM elements, styles, and JS controller bindings**
- [ ] **Step 2: Update `tests/integration/test_web_api.py` static asset checks**
- [ ] **Step 3: Run full `pytest -v` and `ruff check src tests scripts`, start local `uvicorn` + loopback HTTP ESP32 twin and verify via `browser` subagent (`Model: "flash"`, `0` console errors, connect ESP32, run live 3D steps + Kiosk + Benchmark)**
- [ ] **Step 4: Normalize LF, commit & push Phase 4**

```powershell
git add src/elevator_sim/cli.py src/elevator_sim/web frontend tests/unit/test_presets_and_boundaries.py tests/unit/test_web_session.py tests/integration/test_web_api.py tests/integration/test_esp32_hil.py ; if ($LASTEXITCODE -eq 0) { git commit -m "feat(m6): integrate ESP32 allocator into CLI, FastAPI bridge, and 3D Web UI" } ; if ($LASTEXITCODE -eq 0) { git push origin main }
```

---

## Phase 5 (Task 10): Hardware Verification Runbook, `M6_REVIEW.md` & Roadmap Closure (`95%`)

**Files:**
- Create: `docs/M6_HARDWARE_RUNBOOK.md` (step-by-step physical ESP32 build/flash with PlatformIO, WiFi STA/SoftAP setup, Windows/Linux BLE pairing as `ElevatorESP32`, CLI benchmark command, 3D Web UI walkthrough, latency/fallback troubleshooting)
- Create: `docs/M6_REVIEW.md` (Section 8 & Ex3 Items 3/11 compliance audit, wire payload byte counts, loopback WiFi & fragmented BLE HIL latency/conservation metrics, AST isolation verdict)
- Modify: `docs/MASTER_ROADMAP.md` (mark **M6** `Done`, Total `86% Complete` → `95% Complete`)

- [ ] **Step 1: Run final verification gate**
  - `.\.venv\Scripts\pytest.exe -v` (`100%` pass, `0` skipped, `0` failures)
  - `.\.venv\Scripts\ruff.exe check src tests scripts` (`All checks passed!`)
  - CLI end-to-end smoke check (`elevator-sim --config configs/default_building.json --allocator all`) + loopback HTTP HIL smoke check
- [ ] **Step 2: Write `docs/M6_HARDWARE_RUNBOOK.md` and `docs/M6_REVIEW.md`**
- [ ] **Step 3: Update `docs/MASTER_ROADMAP.md` (`M6` → `Done`, Total → `95% Complete`)**
- [ ] **Step 4: Normalize LF across new/edited docs, verify clean `git status`, commit & push Phase 5**

```powershell
git add docs/M6_HARDWARE_RUNBOOK.md docs/M6_REVIEW.md docs/MASTER_ROADMAP.md ; if ($LASTEXITCODE -eq 0) { git commit -m "docs(m6): add hardware runbook, M6 review, and advance roadmap to 95%" } ; if ($LASTEXITCODE -eq 0) { git push origin main }
```
