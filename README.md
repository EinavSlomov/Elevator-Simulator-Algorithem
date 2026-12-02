# Smart Elevator Destination Dispatch Simulator (Ex3)

Deterministic, physics-faithful **Destination Dispatch** smart elevator simulator built for **Introduction to Software Engineering (Ariel University)** — featuring a discrete-time kinematics and dynamic-door engine, scalable NHPP traffic generator, hot-loadable Python allocation plugins, an interactive **FastAPI + Three.js 3D Web GUI**, and **ESP32 WiFi HTTP / BLE UART Hardware-in-the-Loop (HIL)** integration.

## Documentation & Results

- **Architecture, HLD & LLD UML Diagrams (Ex3 Items 2–4):** [docs/ARCHITECTURE_HLD_LLD.md](docs/ARCHITECTURE_HLD_LLD.md)
- **Benchmark Results & Assignment Conclusions (Ex3 Item 12):** [docs/RESULTS_AND_CONCLUSIONS.md](docs/RESULTS_AND_CONCLUSIONS.md)
- **Rehearsed Live Demo Script:** [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md)
- **ESP32 Hardware Setup & Troubleshooting:** [docs/M6_HARDWARE_RUNBOOK.md](docs/M6_HARDWARE_RUNBOOK.md)
- **Master Roadmap (`0% → 100%`):** [docs/MASTER_ROADMAP.md](docs/MASTER_ROADMAP.md)
- **Design Specification:** [docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md](docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)

## Repository Layout

```text
.
├── configs/                  # Canonical JSON presets (default_building, stress_small_2elev, stress_heavy_6elev)
├── docs/                     # HLD/LLD UML, Results/SVG charts, Runbooks, Milestone Reviews & Roadmap
├── examples/                 # Sample external .py allocator plugin & Item 7 CSV request stream
├── firmware/esp32_allocator/ # PlatformIO C++17 ESP32 WiFi HTTP & BLE NUS firmware
├── frontend/                 # Offline Three.js v0.170.0 3D Web GUI, Kiosk & Scoreboard
├── scripts/                  # Hyperparameter tuning (M5) & M7 SVG benchmark generator
├── src/elevator_sim/
│   ├── core/                 # Config schemas, CallRequest, Elevator, Building, SimulationEngine, Item 10 Recorder
│   ├── generator/            # Fleet-scaled Lewis-Shedler NHPP RequestGenerator & CSV/JSON I/O
│   ├── allocators/           # Allocator ABC, FCFS, Nearest, SCANLook, SmartDD & AlgorithmLoader
│   ├── hardware/             # ESP32Allocator, compact wire codec, WifiHttpTransport & BleUartTransport
│   ├── web/                  # FastAPI REST/WebSocket bridge & SimulationSession
│   └── cli.py                # Headless benchmark CLI (elevator-sim)
└── tests/                    # Unit, integration, Item 10 CSV reconciliation & HIL test suites
```

## Quickstart & Installation

### Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[web,dev]"
```

### Linux / macOS
```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[web,dev]"
```

> Add `[hardware]` (`-e ".[web,dev,hardware]"`) to install optional `bleak` drivers for **BLE UART** communication with a physical ESP32 (WiFi HTTP works out of the box).

## Running Benchmarks (CLI — `elevator-sim`)

```powershell
# Compare all 4 built-in algorithms on the default 4-elevator tower
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator all

# Export unified Item 10 chronological CSV logs & JSON summary
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator smart_dd,scan --out-log outputs/logs --out-json outputs/summary.json

# Include an external .py plugin
.\.venv\Scripts\elevator-sim.exe --config configs/stress_small_2elev.json --allocator smart_dd,examples/sample_external_allocator.py

# Include a live ESP32 node over WiFi HTTP (falls back cleanly to SmartDD if offline)
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator smart_dd,esp32 --esp32-transport wifi_http --esp32-host 192.168.4.1 --esp32-port 80
```

## Interactive 3D Web Simulator (`elevator-sim-web`)

Launch the local FastAPI + Three.js server:
```powershell
.\.venv\Scripts\elevator-sim-web.exe --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** in a browser:
- **3D Cutaway Viewport:** Full 3D orbit (`left-drag`), pan (`right-drag`), zoom, *Reset Camera*, *Lobby View*, and *Follow Elevator #k* presets; sliding cabin doors animate continuously with color-coded waiting/boarding passengers.
- **Destination Dispatch Kiosk (Left Drawer):** Submit a live hall call (`From Floor`, `To Floor`, `Passengers`) to immediately receive `"Go to Elevator #k"` and watch the dispatched passenger spawn in 3D.
- **Scenario & Traffic Generator:** Switch canonical presets (`Default 4E`, `Small 2E`, `Heavy 6E`), customize JSON config, regenerate NHPP streams, or upload `.csv`/`.json` request files.
- **Scoreboard, Plugins & ESP32 Node (Right Drawer):** Switch allocators, upload `.py` algorithms at runtime, connect an **ESP32 Hardware Node (`WiFi HTTP` / `BLE UART`)** with live RTT/fallback telemetry, run **Instant Benchmark (All Algorithms)**, and download the **Item 10 CSV Log**.

## Authoring Custom `.py` Allocator Plugins

Algorithms implement either an `Allocator` subclass or a minimal `allocate(request, building)` function using frozen snapshots (`CallRequestSnapshot`, `BuildingSnapshot`) — see [examples/sample_external_allocator.py](examples/sample_external_allocator.py):

```python
from elevator_sim.allocators import Allocator

class RoundRobinAllocator(Allocator):
    name = "RoundRobinPlugin"
    version = "1.0"

    def allocate(self, request, building) -> int:
        return request.id % len(building.elevators)
```

Load via CLI (`--allocator my_plugin.py`) or upload directly in the 3D Web UI; `ProtectedAllocator` automatically enforces `allocator_timeout_ms` and validates returned elevator IDs / `stop_queue_override` physics safety invariants.

## Reproducible Research & Verification

```powershell
# Full unit, integration, Item 10 reconciliation, multi-fleet & HIL test suite
.\.venv\Scripts\pytest.exe -v

# Linting & static checks
.\.venv\Scripts\ruff.exe check src tests scripts

# Regenerate M7 multi-fleet + 5-profile benchmark JSON and SVG figures
.\.venv\Scripts\python.exe scripts/generate_m7_benchmarks.py

# Run M5 SmartDD hyperparameter sensitivity sweep (576 core runs + 42 spot checks)
.\.venv\Scripts\python.exe scripts/tune_smart_dd.py
```
