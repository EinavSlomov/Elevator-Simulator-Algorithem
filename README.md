# Smart Elevator Simulator

A simulator for **Destination Dispatch** elevators: passengers enter their destination at a kiosk, and the system immediately tells them which elevator to take. It includes a 3D web interface, five allocation algorithms compared on identical traffic, and allocation on an ESP32 board.

Ex3, Introduction to Software Engineering, Ariel University.

**Submitted by**
- Einav Shlomov ([EinavSlomov](https://github.com/EinavSlomov), anav12sh@gmail.com)
- Ohad Ben Nun ([ohad-BN](https://github.com/ohad-BN), ohadbennun25@gmail.com)

[![Preview of the demo video](docs/media/demo_preview.gif)](docs/media/demo.mp4)

**[▶ Watch the full demo (2.5 minutes, with narration and captions)](docs/media/demo.mp4)**: the interface, the five algorithms, the results and the ESP32 board.

## Run it

**Windows:** double-click [start_simulator.bat](start_simulator.bat). That is all: the browser opens by itself.

**Linux / macOS:** run `./start_simulator.sh`.

You need [Python 3.11 or newer](https://www.python.org/downloads/). The first launch installs everything and needs an internet connection; later launches start within seconds. If port 8000 is busy, a free one is chosen automatically. To stop, close the window.

**First steps in the interface**
1. Press **Play** and choose a speed.
2. Call an elevator from **Live Kiosk** and see which one you are sent to.
3. Open **Algorithms** and press **Run Benchmark & Save** to compare all the algorithms.
4. In **Comparisons & Exports**, download the results as CSV, JSON and charts.

## Which algorithm is best?

**SmartDD and OptimalDD, which are tied.** A trip takes about 14% less time than with SCANLook and about 26% less than with Nearest.

| Algorithm | Idea | Mean total time | P95 wait | Good for |
|:---|:---|---:|---:|:---|
| FCFS | Take turns | 75.59 s | 104.00 s | Baseline only |
| Nearest | Closest car | 74.31 s | 109.14 s | Very light traffic |
| SCANLook | Closest along the car's route | 64.26 s | 86.33 s | Least travel distance |
| **SmartDD** | Simulate the cost to every passenger | **54.94 s** | 65.57 s | Heavy and extreme load |
| **OptimalDD** *(default)* | SmartDD + waiting age, traffic peaks, idle parking | 55.11 s | **65.18 s** | Morning peak, inter-floor traffic |

Averages over 150 scenarios: 2, 4 and 6 elevators, 5 traffic profiles, 10 random seeds. The 0.17 s gap between the top two is within statistical noise.

![Mean total time by traffic profile](docs/figures/all_algorithms_by_profile.svg)

How each one works and where it wins: [docs/ALGORITHMS.md](docs/ALGORITHMS.md).

## Running on the ESP32

Our allocation algorithm was flashed to an ESP32-C6 and run there. In a recorded run the board made all 111 decisions, with the PC fallback disabled. The evidence (firmware comparison, the board's own output and a screenshot) is in [ESP32_HARDWARE.md](docs/ESP32_HARDWARE.md#recorded-run-on-a-physical-board).

## Documents

| Document | Contents |
|:---|:---|
| [ALGORITHMS.md](docs/ALGORITHMS.md) | The five algorithms: how they work, strengths, weaknesses, results |
| [CONCLUSIONS.md](docs/CONCLUSIONS.md) | Results, conclusions, limitations and assignment coverage (Items 1–12) |
| [DIAGRAMS.md](docs/DIAGRAMS.md) | Class, sequence and state diagrams |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Optimization problem, high-level design, log and message formats |
| [ESP32_HARDWARE.md](docs/ESP32_HARDWARE.md) | Flashing and connecting the ESP32, recorded run on the board |
| [demo.mp4](docs/media/demo.mp4) | Narrated demo video |
| [DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md) | Five-minute live demo script |
| [reports/results/](reports/results/README.md) | Raw result tables, charts and sample runs |

## Repository structure

```text
start_simulator.bat / .sh   One-click launchers
configs/                    Building and traffic presets (JSON)
src/elevator_sim/
  core/                     Physics, doors, engine, event log
  generator/                Passenger traffic generator, CSV / JSON import and export
  allocators/               The five algorithms and the plugin loader
  hardware/                 ESP32 connection over WiFi / BLE, with fallback
  web/                      FastAPI server
  cli.py                    Command line
frontend/                   3D interface (Three.js, works offline)
firmware/esp32_allocator/   ESP32 firmware (C++)
examples/                   Sample plugin algorithm and request file
scripts/                    Benchmarks, charts and parameter tuning
tests/                      Unit, integration and browser tests
reports/results/            Benchmark results
docs/                       Documentation
```

## Command line

After the first launch, or after a manual install with `python -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -e ".[web,dev]"`:

```powershell
# Compare all five algorithms on the default building
.\.venv\Scripts\elevator-sim.exe --config configs/default_building.json --allocator all

# Save the event log (Item 10) and a JSON summary
.\.venv\Scripts\elevator-sim.exe --allocator optimal_dd,scan --out-log outputs/logs --out-json outputs/summary.json

# Include your own algorithm
.\.venv\Scripts\elevator-sim.exe --allocator optimal_dd,examples/sample_external_allocator.py
```

## Testing

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[web,dev]"
.\.venv\Scripts\python.exe -m pytest --cov=elevator_sim
.\.venv\Scripts\ruff.exe check .
```

386 automated tests pass, covering 100% of the Python lines. The browser test needs Chrome or Edge and is skipped without one.

| Level | What is checked |
|:---|:---|
| Unit | Motion, braking, doors, capacity, configuration, traffic generator, each algorithm |
| Integration | Full runs with 2–8 elevators, web API, plugin upload, ESP32 connection and disconnection |
| Invariants | Every passenger boards and leaves exactly once; the log matches the simulation; same seed gives the same result |
| Browser | Every panel of the web interface, driven in headless Chrome; runs over 90% of our JavaScript lines |
| Firmware | 15 C++ tests of the ESP32 logic: `pio test -d firmware/esp32_allocator -e native` |

To regenerate the published results:

```powershell
.\.venv\Scripts\python.exe scripts\benchmark_all_algorithms.py    # Main comparison: 5 algorithms, 150 scenarios
.\.venv\Scripts\python.exe scripts\generate_fleet_benchmarks.py   # 2-8 elevators, including the emulated ESP32
.\.venv\Scripts\python.exe scripts\generate_deliverables.py       # Three-tier tables, PNG charts and sample runs
```
