# Smart Elevator Destination Dispatch Simulator (Ex3)

> **Submitters / Team Members:**
> - **Einav Shlomov** — GitHub: `EinavSlomov` (`anav12sh@gmail.com`)
> - **Ohad Ben Nun** — GitHub: `ohad-BN` (`ohadbennun25@gmail.com`)

Deterministic, physics-faithful **Destination Dispatch** smart elevator simulator built for **Introduction to Software Engineering (Ariel University)** — featuring a discrete-time kinematics and dynamic-door engine, scalable NHPP traffic generator, hot-loadable Python allocation plugins, an interactive **FastAPI + Three.js 3D Web GUI** with one-click **CSV + JSON + High-DPI PNG Chart** exports, and **ESP32 WiFi HTTP / BLE UART Hardware-in-the-Loop (HIL)** integration.

## Official 3-Tier Algorithm Lineup & `OptimalDD` Specification

Our evaluation framework compares three distinct algorithmic tiers:
1. **Tier 1 — Dumb (`NearestElevatorAllocator`):** Spatial distance only; ignores direction, stop queues, and marginal delay.
2. **Tier 2 — Intermediate (`SCANLookAllocator`):** Classical directional LOOK sweep with braking-commit awareness.
3. **Tier 3 — Smart (`OptimalDDAllocator`):** Default Destination Dispatch solver (`optimal_dd`) featuring:
   - **Multi-Criteria Marginal Cost Function:** Minimizes new-call total service time plus weighted marginal delay inflicted on onboard and waiting riders (with damped passenger scaling `pax_weight_scale=0.25`).
   - **Utilization-Adaptive Grouping & `alpha`:** Same-floor/destination grouping bonus scales smoothly (`2.5s -> 3.5s`) while `alpha` tapers (`0.65 -> 0.50`) as average fleet stop-queue depth $\bar{q}$ rises, prioritizing stop consolidation during heavy bursts.
   - **`DOORS_CLOSING` Departure Guard:** Adds a `4.5s` penalty when assigning a same-floor call to a car already in `DOORS_CLOSING` with onboard riders or prior reopens.
   - **Traffic-Regime Idle Parking:** Preemptible, cooldown-gated repositioning via `SimulationEngine`—staging idle cars at lobby `F0` during Up-Peak, upper floors during Down-Peak, and mid-zone spread when balanced parking is enabled.
   - **Load-Scaled Anti-Starvation Aging:** Dynamically scales the aging grace threshold (`grace_eff = 18.0 + 2.0 * min(5.0, avg_stops)`) so quadratic escalation targets true outliers rather than firing simultaneously on all cars during waves.

## Finalized Benchmark Summary (`reports/results/`)

### Multi-Fleet Sweep (`2E / 4E / 6E × 5 Profiles`, `HEAVY`, `120s`, `seed=42`)
| Tier | Mean Total Time | Mean P95 Wait | Total Capacity Overflows |
| :--- | ---: | ---: | ---: |
| **Dumb (`Nearest`)** | 65.80s | 93.23s | 9 |
| **Intermediate (`SCANLook`)** | 54.17s | 61.20s | 6 |
| **Smart (`OptimalDD`)** | **51.16s** | **55.90s** | **2** |

### Standard 5-Profile Breakdown (`4E`, `F0..F14`, `HEAVY`, `180s`, `seed=42`)
| Profile | Dumb (`Nearest`) | Intermediate (`SCANLook`) | Smart (`OptimalDD`) |
| :--- | ---: | ---: | ---: |
| **Morning Up-Peak** | 60.37s | 46.71s | **44.53s** |
| **Evening Down-Peak** | 77.76s | 62.24s | **52.85s** |
| **Lunch Two-Way** | 59.50s | 52.35s | **52.08s** |
| **Inter-floor Random** | 63.40s | 55.70s | **55.18s** |
| **Stress Wave** | 70.82s | 57.03s | **53.83s** |

See [reports/results/README.md](reports/results/README.md) for full CSV/JSON tables, high-DPI PNG charts, and reproducible run bundles.

## Documentation & Results

- **Official Benchmark Deliverables & Charts:** [reports/results/README.md](reports/results/README.md)
- **Architecture, HLD & LLD UML Diagrams (Ex3 Items 2–4):** [docs/ARCHITECTURE_HLD_LLD.md](docs/ARCHITECTURE_HLD_LLD.md)
- **Benchmark Results & Assignment Conclusions (Ex3 Item 12):** [docs/RESULTS_AND_CONCLUSIONS.md](docs/RESULTS_AND_CONCLUSIONS.md)
- **Rehearsed Live Demo Script:** [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md)
- **ESP32 Hardware Setup & Troubleshooting:** [docs/M6_HARDWARE_RUNBOOK.md](docs/M6_HARDWARE_RUNBOOK.md)
- **ESP32 C++17 Firmware Guide:** [firmware/esp32_allocator/README.md](firmware/esp32_allocator/README.md)
- **Master Roadmap (`0% → 100%`):** [docs/MASTER_ROADMAP.md](docs/MASTER_ROADMAP.md)
- **Design Specification:** [docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md](docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)

## Repository Layout

```text
.
├── configs/                  # Canonical JSON presets (default_building, stress_small_2elev, stress_heavy_6elev)
├── docs/                     # HLD/LLD UML, Results/SVG charts, Runbooks, Milestone Reviews & Roadmap
├── examples/                 # Sample external .py allocator plugin & Item 7 CSV request stream
├── firmware/esp32_allocator/ # PlatformIO C++17 ESP32 WiFi HTTP & BLE NUS firmware (zero-heap OptimalDD)
├── frontend/                 # Offline Three.js v0.170.0 3D Web GUI, Kiosk & Scoreboard
├── reports/results/          # Official 3-tier CSV/JSON tables, charts/ (220 DPI PNGs) & sample_runs/ bundles
├── scripts/                  # Deliverable generator, matplotlib chart generator & OptimalDD tuning scripts
├── src/elevator_sim/
│   ├── core/                 # Config schemas, CallRequest, Elevator, Building, SimulationEngine, Item 10 Recorder
│   ├── generator/            # Fleet-scaled Lewis-Shedler NHPP RequestGenerator & CSV/JSON I/O
│   ├── allocators/           # Allocator ABC, FCFS, Nearest, SCANLook, SmartDD, OptimalDD & AlgorithmLoader
│   ├── hardware/             # ESP32Allocator, compact 4096B wire codec, WifiHttpTransport & BleUartTransport
│   ├── web/                  # FastAPI REST/WebSocket bridge, comparison bundle ZIP export & SimulationSession
│   ├── charts.py             # Shared high-DPI matplotlib comparison chart renderer
│   └── cli.py                # Headless benchmark CLI (elevator-sim)
└── tests/                    # Unit, integration, Item 10 CSV reconciliation & HIL test suites (326 tests, 96% coverage)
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

> `matplotlib>=3.8` is included in core dependencies so high-DPI chart generation works out of the box. Add `[hardware]` (`-e ".[web,dev,hardware]"`) for optional `bleak` **BLE UART** drivers.

## Running Benchmarks (CLI — `elevator-sim`)

```powershell
# Compare all built-in algorithms on the default 4-elevator tower
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator all

# Export unified Item 10 chronological CSV logs & JSON summary
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator optimal_dd,scan,nearest --out-log outputs/logs --out-json outputs/summary.json

# Include an external .py plugin
.\.venv\Scripts\elevator-sim.exe --config configs/stress_small_2elev.json --allocator optimal_dd,examples/sample_external_allocator.py

# Include a live ESP32 node over WiFi HTTP (falls back cleanly to SmartDD if offline)
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator optimal_dd,esp32 --esp32-transport wifi_http --esp32-host 192.168.4.1 --esp32-port 80
```

## Interactive 3D Web Simulator (`elevator-sim-web`)

On Windows, double-click [start_simulator.bat](start_simulator.bat) to start the local server and automatically open the Web UI in your browser, or launch manually:
```powershell
.\.venv\Scripts\elevator-sim-web.exe --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** in a browser:
- **3D Cutaway Viewport:** Full 3D orbit (`left-drag`), pan (`right-drag`), zoom, *Reset Camera*, *Lobby View*, and *Follow Elevator #k* presets; sliding cabin doors animate continuously with color-coded waiting/boarding passengers.
- **Destination Dispatch Kiosk (Left Drawer):** Submit a live hall call (`From Floor`, `To Floor`, `Passengers`) to immediately receive `"Go to Elevator #k"` and watch the dispatched passenger spawn in 3D.
- **Scenario & Traffic Generator:** Switch canonical presets (`Default 4E`, `Small 2E`, `Heavy 6E`), customize JSON config, regenerate NHPP streams, or upload `.csv`/`.json` request files.
- **Comparisons & Exports (Right Drawer):** Switch allocators (defaults to `OptimalDD`), upload `.py` algorithms at runtime, connect an **ESP32 Hardware Node (`WiFi HTTP` / `BLE UART`)** with live RTT/fallback telemetry, run **Instant Benchmark**, and click **Export Comparison Bundle (CSV, JSON & PNG Charts)** to download a `.zip` containing `selected_comparison.csv`, `selected_comparison.json`, and 220-DPI PNG charts.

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
# Full unit, integration, Item 10 reconciliation, multi-fleet & HIL test suite (326 tests, 96% coverage)
.\.venv\Scripts\pytest.exe --cov=src/elevator_sim --cov-report=term-missing -q

# Linting & static checks
.\.venv\Scripts\ruff.exe check src/ tests/ scripts/

# ESP32 native C++17 unit tests (PlatformIO, 15 tests)
pio test -d firmware/esp32_allocator -e native

# Regenerate official 3-tier CSV/JSON tables, 220-DPI PNG charts & sample_runs bundles
.\.venv\Scripts\python.exe scripts/generate_deliverables.py

# Regenerate charts only from existing CSVs in reports/results/
.\.venv\Scripts\python.exe scripts/generate_charts.py

# Run OptimalDD multi-profile, multi-fleet hyperparameter sweep
.\.venv\Scripts\python.exe scripts/tune_optimal_dd.py
```
