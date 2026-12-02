# Live Demonstration & Grading Runbook (5 Minutes)

Rehearsed walkthrough demonstrating **Ex3 Items 1–12**: mathematical optimization, multi-algorithm CLI benchmarking, Item 10 CSV logs, 3D Web visualization, hot-loaded `.py` plugins, and ESP32 WiFi/BLE Hardware-in-the-Loop fallback.

---

## Pre-Demo Checklist (30 Seconds Before Starting)

1. Confirm working directory is repo root and `.venv` is ready:
   ```powershell
   .\.venv\Scripts\pytest.exe -q tests/unit/test_m7_deliverables.py
   ```
2. Clear or pick a scratch output folder (`outputs/demo/`) for Item 10 CSV exports.
3. *(Optional for live hardware step)* Power on the ESP32 flashed via [M6_HARDWARE_RUNBOOK.md](M6_HARDWARE_RUNBOOK.md) (`esp32_dual`) and confirm laptop WiFi is on `ElevatorESP32-Setup` (or STA LAN IP) or Bluetooth is enabled for `ElevatorESP32`.

---

## Part 1: Headless CLI Benchmark & Item 10 Log (1 Minute)

Run all 4 built-in algorithms on the exact same 4-elevator heavy stream ([configs/default_building.json](../configs/default_building.json)):

```powershell
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator all --out-log outputs/demo
```

**Points to highlight:**
- `SmartDestinationDispatchAllocator` finishes at **`67.06 s` Mean Total Time** (`0` unserved, `0` overflows) vs `83.55 s` (`SCANLook`), `95.26 s` (`NearestElevator`), and `103.40 s` (`FCFS`).
- Open `outputs/demo/smartdestinationdispatchallocator_item10.csv` to show **Ex3 Item 10** chronological `CALL` rows (with assigned `elevator_id`) interleaved with `STOP` rows (`stop_floor`, `boarded`, `alighted`, `dwell_s`).

---

## Part 2: Interactive 3D Web GUI & Destination Dispatch Kiosk (1.5 Minutes)

Launch the web server:
```powershell
.\.venv\Scripts\elevator-sim-web.exe --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000**:
1. Point out the **Three.js 3D cutaway tower** (`F0..14`, `4` color-coded cabins, sliding doors, queued passengers).
2. In **Destination Dispatch Kiosk** (left drawer), select `From Floor = L0 (Lobby)`, `To Floor = F10`, `Passengers = 2` → click **Request Elevator**.
   - Highlights the immediate **"Go to Elevator #k"** guidance banner and 3D passenger spawn at the lobby waiting hall.
3. Toggle **Play**, change Speed to **`5x` → `10x`**, test **Lobby View** / **Follow E#k**, then click **Reset Camera** and **Reset Sim** (`t = 0.00s` deterministic restore).

---

## Part 3: Hot-Loading an External `.py` Algorithm & Benchmark Scoreboard (1 Minute)

1. In the right drawer under **Algorithm & Scoreboard**, select [examples/sample_external_allocator.py](../examples/sample_external_allocator.py) and click **Upload**.
2. Confirm `LeastLoadedDestinationAllocator` registers cleanly in `#select-allocator` (`[py]` tag).
3. Click **Run Instant Benchmark (All Algorithms)** to run all algorithms headlessly on the active scenario and show the sorted comparison table (`Mean T`, `Wait`, `P95 W`, `Reopens / Overflows`).
4. Optionally upload an intentionally invalid `.py` file (syntax error or invalid ID) to show clean `AlgorithmLoader` UI error isolation without crashing the simulation.

---

## Part 4: ESP32 Hardware-in-the-Loop & Circuit-Breaker Fallback (1.5 Minutes)

1. Under **ESP32 Hardware Node (WiFi / BLE)** in the right drawer:
   - Enter the flashed ESP32 IP (e.g., `192.168.4.1`, port `80`) or switch Transport to **`BLE UART`** (`ElevatorESP32`), timeout `250 ms`.
   - Click **Connect & Register ESP32** → verify green **`Connected`** badge and `[hw]` selection.
   - *(If no physical board is attached during grading, show both modes: live HTTP device health probe vs automatic fallback.)*
2. Click **Play** / submit a Kiosk call → point out live **`RTT: ... ms | Hits: ... | Fallbacks: 0`** telemetry incrementing in real time (and the ESP32 onboard `GPIO 2` LED pulsing).
3. Unplug ESP32 USB power mid-playback → demonstrate seamless switch to **`Fallback Mode`** (`SmartDestinationDispatchAllocator` takes over via the circuit breaker with **`0` stranded passengers**).
4. Click **Item 10 CSV** to download `elevator_item10_log.csv` from the completed run.
