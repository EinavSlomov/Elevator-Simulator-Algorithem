# M6 Review: ESP32 Hardware-in-the-Loop Integration (WiFi / BLE)

**Milestone:** M6 (`86% → 95%`, Ex3 Items 3 & 11)  
**Date:** 2026-12-02  
**Plan:** [M6-esp32-hardware.md](superpowers/plans/M6-esp32-hardware.md)  
**Runbook:** [M6_HARDWARE_RUNBOOK.md](../ESP32_HARDWARE.md)

## 1. Summary & Exit Gate Verdict

Milestone M6 delivers full dual-transport Hardware-in-the-Loop (HIL) Destination Dispatch integration (Ex3 Items 3 & 11) while keeping all downward packages (`core/`, `generator/`, `allocators/`) 100% isolated from hardware/network drivers:

- **Full Test Suite (`pytest -v`):** **284 passed** in `43.43 s` (`0` failed, `0` skipped; single external `StarletteDeprecationWarning` from `fastapi/testclient.py`).
- **Static Analysis (`ruff check src tests scripts`):** **All checks passed!**
- **Live Chromium 3D Web UI E2E Verification (`http://127.0.0.1:8048` + loopback HTTP ESP32 twin on `:8049`):** `0` console/page errors, ESP32 connected (`Connected` pill, `[hw]` badge), Kiosk `0 -> 10` assigned `E0`, live playback incremented `Hits: 3 | Fallbacks: 0`, and **Instant Benchmark** ran all 5 allocators cleanly (`SmartDestinationDispatchAllocator` `67.06s`, `ESP32HardwareAllocator` `69.44s`, `SCANLookAllocator` `83.55s`, `NearestElevatorAllocator` `95.26s`, `FCFSAllocator` `103.40s`).

## 2. Architecture & Delivered Scope

| Phase | Commit | Key Artifacts | Verification Scope |
|---|---|---|---|
| **Phase 1** | `7bfca81` | [config.py](../../src/elevator_sim/hardware/config.py), [errors.py](../../src/elevator_sim/hardware/errors.py), [wire.py](../../src/elevator_sim/hardware/wire.py), [pyproject.toml](../../pyproject.toml) | Strict `ESP32HardwareConfig`, error hierarchy, compact `"1.0"` JSON wire codec (`< 1500 B` for 8 cars, `< 4096 B` cap for up to 16 cars), AST boundary isolation (`15` wire tests + `test_hardware_public_exports_and_layer_isolation`) |
| **Phase 2** | `f4e092f` | [transports.py](../../src/elevator_sim/hardware/transports.py), [ble_transport.py](../../src/elevator_sim/hardware/ble_transport.py), [esp32_allocator.py](../../src/elevator_sim/hardware/esp32_allocator.py) | Persistent `WifiHttpTransport`, BLE NUS (`6E400001-...`) `BleUartTransport` on dedicated `_BleLoopWorker` thread (asyncio-loop safe), `ESP32Allocator` with `SmartDD` fallback & trip-cooldown circuit breaker (`8` unit tests) |
| **Phase 3** | `8467c90` | [firmware/esp32_allocator/](../../firmware/esp32_allocator/README.md), [test_esp32_hil.py](../../tests/integration/test_esp32_hil.py) | PlatformIO C++17 firmware (`esp32_dual` / `esp32_wifi` / `esp32_ble`, static-array SmartDD port, Serial/LED telemetry) + HTTP loopback & fragmented BLE HIL simulation + mid-run disconnect conservation tests (`3` HIL tests) |
| **Phase 4** | `466f5a7` | [cli.py](../../src/elevator_sim/cli.py), [web/](../../src/elevator_sim/web/app.py), [frontend/](../../frontend/index.html) | CLI `--esp32-*` flags + `--allocator esp32`, REST `/api/allocators/esp32` + `/status`, live WS `hardware_telemetry`, Web UI ESP32 control card + live Chromium E2E check (`+3` new CLI/session/API tests) |

## 3. Architectural Isolation & Resilience Invariants

- **AST Layer Purity (`test_presets_and_boundaries.py`):** `src/elevator_sim/core/`, `generator/`, and `allocators/` retain zero web, socket, HTTP, or BLE/serial imports (`elevator_sim.hardware` explicitly added to their forbidden import lists). `src/elevator_sim/hardware/` stays free of web/CLI/FastAPI imports, and `src/elevator_sim/web/` stays free of `bleak`/`serial` imports.
- **Fault Tolerance Verified Without Physical Hardware Unplugging Livelock:** Under mid-run HTTP disconnect (`fail_after_calls=15`), `ESP32Allocator` records `hardware_hits == 15`, triggers fallback cleanly, trips the circuit breaker (`circuit_open_skips > 0`), finishes in `< 10 s` with `unserved_requests == 0`, and preserves exact Item 10 passenger conservation (`boarded == alighted == total_pax`).
- **Scope Note:** Native host C++ compilation of [test_allocator.cpp](../../firmware/esp32_allocator/test/test_native_allocator/test_allocator.cpp) (`pio`/`g++`) and physical ESP32 board flashing were not executed on this Windows CI host because PlatformIO/C++ toolchains are not installed here; flashing steps are documented in [M6_HARDWARE_RUNBOOK.md](../ESP32_HARDWARE.md).

## 4. Baseline CLI Verification (`configs/default_building.json`, seed `42`, `300 s`)

| Algorithm | Reqs | Done | Unserved | AvgWait | P95Wait | AvgTotal | P95Total | Dist (m) | Stops | Reopens | Overflows |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `FCFSAllocator` | 111 | 111 | 0 | 65.45s | 146.33s | 103.40s | 188.52s | 1354.5 | 128 | 0 | 15 |
| `NearestElevatorAllocator` | 111 | 111 | 0 | 57.78s | 135.15s | 95.26s | 168.55s | 1256.5 | 123 | 0 | 9 |
| `SCANLookAllocator` | 111 | 111 | 0 | 43.26s | 130.66s | 83.55s | 186.74s | 1200.5 | 121 | 0 | 13 |
| **`SmartDestinationDispatchAllocator`** | **111** | **111** | **0** | **32.97s** | **77.44s** | **67.06s** | **113.41s** | **1267.0** | **97** | **1** | **0** |

## 5. M6.1 Senior Code Review Hardening

An independent whole-branch review (`M6 Senior Code Reviewer`) audited `3ae234c..dd65723` (`0` Critical remaining after remediation, all `5` Important issues fixed):

1. **Firmware BLE RX Buffer Safety (`firmware/esp32_allocator/src/main.cpp`):** Replaced Arduino `String` heap reallocation inside `portENTER_CRITICAL(&g_ble_mux)` with a fixed `4096`-byte static char buffer + `std::memcpy`, added `std::atomic<bool> g_ble_client_connected`, cleared partial RX bytes on disconnect, and switched `GPIO 2` LED notification to a non-blocking `20 ms` pulse.
2. **16-Elevator Wire Budget (`src/elevator_sim/hardware/wire.py`):** Aligned `MAX_WIRE_PAYLOAD_BYTES = 4096` with the `4096`-byte firmware/BLE frame limits and capped `_MAX_ELEVATOR_STOPS_ON_WIRE = 8`.
3. **Accurate UI Status Pill & Telemetry (`esp32_allocator.py`, `frontend/js/scoreboard.js`):** WiFi transport startup keeps `connected = False` until a `/health` probe or hardware hit succeeds, and `#esp32-status-pill` remains `Fallback Mode` (`warn`) when offline or resets to `Disconnected` when switching back to a software allocator.
4. **Non-Blocking Event Loop & Atomic Rebuild (`src/elevator_sim/web/session.py`):** Offloaded `inject_live_call`, `step`, `reset`, and `SimulationEngine` rebuild/connect via `asyncio.to_thread(...)`; failed strict engine/allocator transitions now preserve the previous live engine untouched.
5. **BLE Shared Monotonic Deadline & Worker Ordering (`ble_transport.py`, `M6_HARDWARE_RUNBOOK.md`):** Enforced a single monotonic deadline across write + notify wait, instantiated `client_factory` before `_BleLoopWorker`, and fixed PlatformIO `-DWIFI_STA_SSID=\"...\"` quote escaping in the runbook.
