# ESP32 Setup and Connection (WiFi and Bluetooth)

Practical guide to flashing the ESP32 microcontroller node and running real-time Destination Dispatch simulations from the PC simulator over **WiFi HTTP** or **BLE Nordic UART Service (NUS)**.

## 1. Prerequisites

- **Hardware:** ESP32 development board (`esp32dev`, e.g. ESP32-WROOM-32, or ESP32-C6-DevKitM-1) and a USB data cable.
- **Firmware Toolchain:** [PlatformIO Core (`pio`)](https://platformio.org/) or PlatformIO IDE extension.
- **Python Environment:**
  - WiFi HTTP works out of the box with `.venv` (`httpx>=0.27` in `dependencies`).
  - BLE UART requires the optional `[hardware]` dependency (`bleak>=0.22`):
    ```powershell
    .\.venv\Scripts\python.exe -m pip install -e ".[web,dev,hardware]"
    ```

## 2. Build & Flash Firmware (`firmware/esp32_allocator/`)

The firmware environments are defined in [platformio.ini](../firmware/esp32_allocator/platformio.ini):
- `esp32_dual` *(default)*: WiFi HTTP + BLE UART active concurrently.
- `esp32_wifi`: WiFi HTTP only.
- `esp32_ble`: BLE NUS only.
- `esp32c6_dual` / `esp32c6_wifi`: the same for ESP32-C6 boards.

Flash over USB (`115200` baud serial monitor):
```powershell
cd firmware/esp32_allocator
pio run -e esp32_dual -t upload
pio device monitor -b 115200
```

For the ESP32-C6 used in this project, flash with `pio run -e esp32c6_wifi -t upload`.

To check that a board holds the current build, without writing to it (requires `pip install esptool`; replace `COM8` with your port):

```powershell
python -m esptool --chip esp32c6 --port COM8 verify-flash 0x10000 .pio/build/esp32c6_wifi/firmware.bin
```

`Verification successful (digest matched)` means that the program on the board is identical to the build.

### WiFi Networking Modes
- **Existing WiFi Router (STA):** Add `-DWIFI_STA_SSID=\"YourSSID\"` and `-DWIFI_STA_PASS=\"YourPassword\"` to `build_flags` in `platformio.ini` before flashing; note the `[WiFi STA] IP: ...` printed on Serial.
- **Direct SoftAP Mode *(default if STA unset or unreachable)*:** Connect your PC to WiFi SSID **`ElevatorESP32-Setup`** (password `elevator123`); the node serves HTTP on **`192.168.4.1:80`**.

### BLE Advertising Mode
- The node advertises Nordic UART Service UUID `6e400001-b5a3-f393-e0a9-e50e24dcca9e` under local name **`ElevatorESP32`**.
- Blue onboard LED (`GPIO 2`) pulses briefly on every hardware allocation decision.

## 3. Running from CLI (`elevator-sim`)

```powershell
# Compare SmartDD vs live ESP32 over WiFi HTTP
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator smart_dd,esp32 --esp32-transport wifi_http --esp32-host 192.168.4.1 --esp32-port 80 --esp32-timeout-ms 250 --out-log outputs/esp32_wifi

# Run over BLE UART (with automatic SmartDD fallback enabled)
.\.venv\Scripts\elevator-sim.exe --config configs/stress_small_2elev.json --allocator esp32 --esp32-transport ble_uart --esp32-ble-name ElevatorESP32 --esp32-timeout-ms 400
```

Add `--no-esp32-fallback` only when testing strict fail-fast hardware errors (`AlgorithmTimeoutError` / `AlgorithmExecutionError`).

## 4. Running in the Interactive 3D Web UI

1. Start the server:
   ```powershell
   .\.venv\Scripts\elevator-sim-web.exe
   ```
2. Open the Web UI in your browser (`http://127.0.0.1:8000`).
3. In the right drawer under **Algorithms → ESP32**:
   - Choose `WiFi HTTP` (Host + Port) or `BLE UART` (BLE Device Name), and set Timeout (`250 ms` recommended for WiFi LAN, `400–600 ms` recommended over BLE).
   - Click **Connect & Register ESP32**.
4. Confirm the status pill turns **Connected** and `ESP32HardwareAllocator (esp32) [hw]` becomes active.
5. Submit live **Destination Dispatch Kiosk** calls or click **Play** / **Run Benchmark & Save** to inspect live RTT (`ms`), `Hits`, and `Fallbacks` alongside software baselines.

## 5. Checking That the Board Makes the Decisions

| Check | What to look for |
|---|---|
| Serial monitor (`pio device monitor -b 115200`) | One line per decision, printed by the board: `[ESP32] req=.. (a->b) -> Ek in N us` |
| `http://192.168.4.1/health` | `algo` is `esp32_optimal_dd`, and `alloc_count` rises after every run |
| Onboard LED (`GPIO 2`) | Pulses on every decision (boards with an LED on that pin) |
| Unplug the board during a run | The Web UI pill changes from **Connected** to **Fallback Mode** |

The strictest check is a run without fallback. The PC algorithm is not allowed to step in, so the run stops with an error if the board does not answer:

```powershell
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator esp32 --no-esp32-fallback --out-json outputs/esp32_run.json
```

The `hardware_telemetry` section of the saved file lists the number of answers from the board (`hardware_hits`), the round-trip times and the last computation time reported by the board.

### Recorded run on a physical board

On 28 December 2026 the default building (111 calls, 4 elevators) was run on our ESP32-C6 over WiFi, with the fallback disabled.

| Measure | Result |
|---|---|
| Firmware on the board | Identical to our `esp32c6_wifi` build (1,105,600 bytes, digest matched) |
| Decisions made by the board | 111 of 111, with no timeouts or errors |
| `alloc_count` on the board, before and after | 0 → 111 |
| Decisions printed by the board over USB | 111, each identical to the one received by the PC |
| Same choice as the Python port of the algorithm | 111 of 111 |
| Computation time on the board | 884 µs on average, 1020 µs at most |
| Round-trip time over WiFi | 27 ms on average, 41 ms at most |
| Mean total time per passenger | 70.53 s, all passengers served |

![Our ESP32-C6 connected to the laptop running the simulator](figures/esp32_board_photo.jpg)

The first lines printed by the board:

```text
[ESP32] req=1 (0->9) -> E0 in 768 us
[ESP32] req=2 (0->11) -> E1 in 1020 us
[ESP32] req=3 (1->2) -> E2 in 866 us
[ESP32] req=4 (0->1) -> E3 in 870 us
```

Files: [run record](../reports/results/esp32_board_run.json) and [full board output](../reports/results/esp32_board_serial.txt).

The Web UI in a separate session on the same board, with the ESP32 as the active algorithm and its panel (bottom right) showing **Connected**:

![Web UI connected to the ESP32 board](figures/esp32_board_connected.png)

The recorded run used WiFi. Bluetooth is covered by automated tests with a simulated client, not by a run on the board. The ESP32 figures in the fleet benchmark (2–8 elevators) come from the emulator.

## 6. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `ESP32 unreachable ... fallback active` | Wrong IP/subnet or ESP32 not powered | Check USB Serial `[WiFi STA] IP` or join SoftAP `ElevatorESP32-Setup` (`192.168.4.1`). |
| `HardwareDependencyError: optional 'bleak' package` | `[hardware]` extra not installed | Run `pip install -e ".[hardware]"` inside `.venv`. |
| High BLE latency / frequent timeouts | Radio interference or low `timeout_ms` | Increase `--esp32-timeout-ms` / UI Timeout to `400–600 ms`. |
| Circuit breaker opens mid-run (`Fallback Mode`) | Hardware unplugged or powered off mid-simulation | Expected resilience behavior: after `5` consecutive faults (`circuit_breaker_cooldown_s=5.0`), traffic bypasses dead links to `SmartDestinationDispatchAllocator` with `0` stranded calls and automatically probes recovery after cooldown. |
