# ESP32 Destination Dispatch HIL Firmware

PlatformIO C++17 firmware for running the Smart Elevator Destination Dispatch scoring heuristic natively on an `esp32dev` module over **WiFi HTTP** and/or **BLE Nordic UART Service (NUS)**.

## Environments (`platformio.ini`)

- `esp32_dual` *(default)*: Runs both WiFi HTTP server (`port 80`: `GET /health`, `POST /allocate`) and BLE NUS server (`ElevatorESP32`) concurrently.
- `esp32_wifi`: WiFi HTTP only.
- `esp32_ble`: BLE UART (NUS) only.
- `native`: Host C++17 unit test suite (`src/allocator_logic.cpp` + `test/test_native_allocator/test_allocator.cpp`).

## Quick Build & Flash

```bash
cd firmware/esp32_allocator
pio run -e esp32_dual -t upload
pio device monitor -b 115200
```

- Pass `-DWIFI_STA_SSID=\"YourSSID\" -DWIFI_STA_PASS=\"YourPass\"` in `platformio.ini` to join an existing router; otherwise the ESP32 starts a SoftAP named `ElevatorESP32-Setup` (password `elevator123`) at `192.168.4.1`.
- Built-in blue LED (`GPIO 2`) pulses briefly on every completed hardware allocation, and timing diagnostics (`device_us`) print over USB Serial (`115200`).
