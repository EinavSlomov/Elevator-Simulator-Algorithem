# ESP32 Allocation Firmware

PlatformIO C++17 firmware for running the **zero-heap $O(E \cdot S)$ `OptimalDD` Destination Dispatch** scoring heuristic natively on an `esp32dev` module over **WiFi HTTP** and/or **BLE Nordic UART Service (NUS)**.

## Relation to the Python `OptimalDDAllocator`

This is a compact approximation: the same cost terms, with travel time estimated by a formula instead of simulating the full route. Results are compared in [CONCLUSIONS.md](../../docs/CONCLUSIONS.md#4-esp32).

- **Zero Dynamic Heap Allocation:** Fixed stack-allocated arrays (`kMaxElevators=16`, `kMaxStops=16`).
- **Compact Wire Fields (`wire.py`):** Consumes `vel` (velocity for braking-commit reachability), `max_w` (oldest waiting call age for load-scaled anti-starvation `grace_eff = 18.0 + 2.0 * min(5.0, avg_stops)`), and `st` (`DOORS_CLOSING` `4.5s` departure guard), with `0.0f` / `false` backward-compatible defaults.
- **Utilization-Adaptive Scoring:** Mirrors Python `OptimalDD`'s `alpha` tapering (`0.65 -> 0.50`), grouping bonus scaling (`2.5s -> 3.5s`), damped `pax_weight_scale=0.25`, and soft quadratic capacity curve.

## Environments (`platformio.ini`)

- `esp32_dual` *(default)*: Runs both WiFi HTTP server (`port 80`: `GET /health`, `POST /allocate`) and BLE NUS server (`ElevatorESP32`) concurrently.
- `esp32_wifi`: WiFi HTTP only.
- `esp32_ble`: BLE UART (NUS) only.
- `esp32c6_dual` / `esp32c6_wifi`: the same for ESP32-C6 boards.
- `native`: Host C++17 unit test suite (15 tests: `src/allocator_logic.cpp` + `test/test_native_allocator/test_allocator.cpp`).

## Quick Build & Flash

```bash
cd firmware/esp32_allocator
pio run -e esp32_dual -t upload
pio device monitor -b 115200

# Run 15 host C++17 unit tests (including max_w aging, vel braking, DOORS_CLOSING guard, tie-breaking, and capacity limits)
pio test -e native
```

- A recorded run on a physical ESP32-C6 is described in [ESP32_HARDWARE.md](../../docs/ESP32_HARDWARE.md#recorded-run-on-a-physical-board).
- Pass `-DWIFI_STA_SSID=\"YourSSID\" -DWIFI_STA_PASS=\"YourPass\"` in `platformio.ini` to join an existing router; otherwise the ESP32 starts a SoftAP named `ElevatorESP32-Setup` (password `elevator123`) at `192.168.4.1`.
- Built-in blue LED (`GPIO 2`) pulses briefly on every completed hardware allocation, and timing diagnostics (`device_us`) print over USB Serial (`115200`).
