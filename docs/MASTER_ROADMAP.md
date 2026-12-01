# Smart Elevator System — Master Project Roadmap (0% → 100%)

**Course:** Introduction to Software Engineering (OOP / OOD) — Ariel University  
**Assignment:** Ex3: End-to-End Design of a Smart Elevator System (Destination Dispatch)  
**Detailed Technical Spec:** [2026-11-30-smart-elevator-simulator-design.md](./superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)

---

## 1. Vision & How to Use This Roadmap

This roadmap tracks the entire Ex3 system from an empty repository (`0%`) to a fully verified, hardware-connected, demo-ready submission (`100%`).

Our guiding philosophy is **bottom-up vertical decoupling**:
1. Build a **pure, deterministic Python simulation core** first (zero UI or hardware coupling).
2. Layer on a **scalable stress-test generator** whose demand grows automatically with elevator fleet size.
3. Implement the **pluggable `Allocator` ecosystem** (built-in Smart Destination Dispatch, reference baselines, and external `.py` algorithm loading).
4. Expose the engine through a **thin FastAPI/WebSocket bridge and an interactive Three.js 3D web GUI** with a free camera, Reset controls, live Destination Dispatch kiosk, and benchmark scoreboard.
5. Lock down correctness with **rigorous multi-fleet stress testing and tuning**.
6. Plug in the **ESP32 microcontroller over WiFi/BLE** through the existing `Allocator` seam—requiring zero core rewrites.
7. Package the **final documentation, architecture diagrams, experimental results, and live demo**.

> **Workflow Rule for Every Milestone:**  
> Before writing code for any milestone `M<n>`, we deepen that milestone into its own dedicated implementation plan (`docs/superpowers/plans/M<n>-<slug>.md`), execute it, verify every **Exit Gate** criterion, and only then advance the progress bar.

---

## 2. Master Progress Table (0% → 100%)

| Milestone | Progress Band | Weight | Ex3 Items | Status | Core Deliverable | Sub-Plan Slot |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **M0: Project Foundation, Repo & Schemas** | `0% → 10%` | `+10%` | 1, 4, 6 | Not Started | Repo layout, `pyproject.toml`, `SimulationConfig` JSON schema, core domain DTOs & enums | `docs/superpowers/plans/M0-foundation-schemas.md` |
| **M1: Physics, Dynamic Doors & Headless Engine** | `10% → 28%` | `+18%` | 4, 8, 10 | Not Started | `Elevator` kinematics + dynamic door state machine, `Building`, `SimulationEngine`, `SimulationRecorder` (Item 10 log) | `docs/superpowers/plans/M1-physics-engine.md` |
| **M2: Scalable Stress-Test Generator & Request I/O** | `28% → 42%` | `+14%` | 7 | Not Started | Fleet-scaled NHPP `RequestGenerator` (5 profiles, 4 difficulties), deterministic seeding, CSV/JSON I/O | `docs/superpowers/plans/M2-stress-generator.md` |
| **M3: Allocator Subsystem, Smart DD & Plugin Loader** | `42% → 58%` | `+16%` | 2, 5, 8 | Not Started | `Allocator` ABC, override guardrails, 3 baselines + `SmartDestinationDispatchAllocator`, external `.py` `AlgorithmLoader`, CLI | `docs/superpowers/plans/M3-allocators-plugins.md` |
| **M4: Web Bridge & Interactive 3D Web GUI** | `58% → 78%` | `+20%` | 8 | Not Started | FastAPI REST/WebSocket bridge + Three.js 3D building/cars/doors/passengers, free camera, Reset, live kiosk, scoreboard | `docs/superpowers/plans/M4-web-3d-gui.md` |
| **M5: Comprehensive Testing & Multi-Fleet Validation** | `78% → 86%` | `+8%` | 9 | Not Started | Full `pytest` unit/integration suite, multi-fleet stress sweeps, invariant proofs, smart-vs-baseline tuning | `docs/superpowers/plans/M5-testing-tuning.md` |
| **M6: ESP32 Hardware-in-the-Loop (WiFi / BLE)** | `86% → 95%` | `+9%` | 3, 11 | Not Started | `ESP32Allocator` PC adapter + ESP32 firmware allocation node over WiFi/BLE with timeout fallback | `docs/superpowers/plans/M6-esp32-hardware.md` |
| **M7: Final Packaging, Docs, Results & Demo Prep** | `95% → 100%` | `+5%` | 2, 3, 4, 9, 12 | Not Started | UML/HLD/LLD diagrams, Item 12 results write-up, benchmark charts, submission polish & demo runbook | `docs/superpowers/plans/M7-final-delivery.md` |
| **Total** | **`0% → 100%`** | **`100%`** | **1–12** | **0% Complete** | **End-to-End Smart Elevator System** | — |

---

## 3. Dependency Graph & Parallelism Map

```mermaid
flowchart LR
    M0["M0: Foundation & Schemas (0-10%)"] --> M1["M1: Physics & Headless Engine (10-28%)"]
    M1 --> M2["M2: Scalable Stress Generator (28-42%)"]
    M1 --> M3["M3: Allocators & Plugin Loader (42-58%)"]
    M2 --> M4["M4: FastAPI + Three.js 3D Web GUI (58-78%)"]
    M3 --> M4
    M3 --> M6["M6: ESP32 Hardware WiFi/BLE (86-95%)"]
    M2 --> M5["M5: Testing & Stress Validation (78-86%)"]
    M3 --> M5
    M4 --> M5
    M5 --> M7["M7: Final Docs, Results & Demo (95-100%)"]
    M6 --> M7
```

### Critical Path vs. Parallel Tracks
- **Critical Path (Simulator First):** `M0 → M1 → M3 → M4 → M5 → M7` drives the core software simulation and 3D user experience.
- **Parallel Opportunity #1 (after `M1`):** `M2` (stress-test generator) and `M3` (allocators & plugin loader) depend only on `M1` and can be planned/built in either order or side by side.
- **Parallel Opportunity #2 (after `M3`):** Once the `Allocator` contract and snapshot DTOs stabilize in `M3`, **ESP32 hardware prototyping (`M6`)** can start in parallel with **3D Web UI construction (`M4`)** because `ESP32Allocator` requires zero changes to `core/`, `generator/`, or `frontend/`.

---

## 4. Architectural North Star — 6 Non-Negotiable Invariants

Every future milestone sub-plan (`M0`–`M7`) **must** preserve these six architectural invariants:

1. **Headless Core First:** `src/elevator_sim/core/` has **zero** imports from FastAPI, Three.js, BLE/WiFi drivers, or UI layers. Any run executes headlessly at CPU speed via Python or CLI.
2. **Frozen Snapshots Only:** Allocators (built-in, uploaded `.py`, or ESP32) receive only `@dataclass(frozen=True)` DTOs (`CallRequestSnapshot`, `ElevatorSnapshot`, `BuildingSnapshot`) — never live mutable `Elevator` or `Building` instances.
3. **Option 2 Allocator Contract:** Returning an `int` uses the elevator's default directional `LOOK` sweep (`insert_call_default_look`); returning an `AllocationDecision` with `stop_queue_override` is strictly validated against safety (no-drop) and physics (braking-commit) guardrails, with safe fallback on violation.
4. **Dynamic Door Physics Fidelity:** Door boarding dwell scales with alighting/boarding passenger counts, door closing scales with crowd size, late arrivals during `DOORS_CLOSING` trigger `door_obstructed` re-opens (capped at `max_door_reopens`), and capacity overflow re-queues unboarded passengers safely.
5. **Deterministic Reproducibility:** Fixed `dt_s = 0.05`s physics ticks and isolated seeded RNG (`random_seed`) guarantee identical configs/seeds produce identical call streams and benchmark scores across runs.
6. **Hardware Seam Preservation:** `ESP32Allocator` implements the exact same `Allocator` ABC as local Python solvers, ensuring Phase 2 microcontroller integration leaves `core/`, `generator/`, and `frontend/` untouched.

---

## 5. Detailed Milestone Blueprints (`M0`–`M7`)

### M0: Project Foundation, Repo & Schemas (`0% → 10%`)
- **Ex3 Items Covered:** `1` (Construct a repo), `4` (Core data abstractions), `6` (Simulation parameters JSON)
- **Strategic Objective:** Establish a clean, installable Python package structure, sample configs, and validated data contracts so all downstream modules build against one shared vocabulary.
- **Prerequisites:** Approved design spec (`docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md`).
- **High-Level Deliverables:**
  - Repository scaffolding (`src/elevator_sim/`, `configs/`, `examples/`, `frontend/`, `tests/`), `pyproject.toml`, and Git setup.
  - `SimulationConfig` (Pydantic v2) covering `building`, `elevators`, `doors`, `simulation`, and `traffic` sections plus invariant validation and default JSON files (`configs/default_building.json`, small/heavy presets).
  - Core domain models & enums (`Direction`, `CallState`, `ElevatorState`, `CallRequest`) and frozen snapshot DTOs (`CallRequestSnapshot`, `ElevatorSnapshot`, `BuildingSnapshot`).
- **Exit Gate (Definition of Done):**
  - Package installs cleanly in editable mode (`pip install -e ".[dev]"`).
  - Valid config JSONs parse and invalid configs fail fast with descriptive validation errors.
  - All unit tests for config validation and snapshot immutability pass via `pytest`.
- **Sub-Plan Deepening Focus:**
  - Exact Pydantic validators for cross-field constraints (e.g., `initial_floors` length vs `elevators.count`, floor bounds).
  - Canonical `config_hash` computation so benchmark runs record reproducible config fingerprints.
  - Clean serialization helpers between domain objects, frozen snapshots, and JSON.

---

### M1: Elevator Physics, Dynamic Doors & Headless Engine (`10% → 28%`)
- **Ex3 Items Covered:** `4` (Main classes & public methods), `8` (Core building simulation), `10` (Exact output log format)
- **Strategic Objective:** Implement the complete single-building physics engine, passenger-dependent door mechanics, directional `LOOK` stop management, and Item 10 event logging—verified headlessly before adding traffic generators or UI.
- **Prerequisites:** `M0`.
- **High-Level Deliverables:**
  - `Elevator` class: continuous kinematics (`ACCELERATING`, `CRUISING`, `DECELERATING`, braking-commit rule), `insert_call_default_look(src, target)`, capacity checks (`capacity_passengers`, `capacity_kg`), and the full dynamic door state machine (`DOORS_OPENING`, `BOARDING` dwell scaling, `DOORS_CLOSING` crowd-scaled close & late-arrival obstruction re-opening capped by `max_door_reopens`).
  - `Building` class managing the fleet of `Elevator`s and `waiting_by_floor`.
  - `SimulationEngine` orchestrator: fixed-timestep loop (`dt_s = 0.05`s), call release, live manual call injection (`inject_live_call`), `reset()`, and drain timeout handling.
  - `SimulationRecorder`: tracks wait/ride/total time metrics, builds `BenchmarkResult`, and exports the exact Item 10 unified chronological CSV (`CALL` + `STOP` rows).
- **Exit Gate (Definition of Done):**
  - Headless simulations with hand-crafted call lists run deterministically from `t=0` to completion with zero stranded passengers.
  - Physics unit tests prove braking commit, proportional door dwell/close scaling, late-arrival door re-opening + reopen cap, and capacity overflow re-queuing.
  - Item 10 CSV output matches the spec schema and reconciles every `CALL` and `STOP`.
- **Sub-Plan Deepening Focus:**
  - Sub-tick arrival/stopping edge cases (preventing target overshoot when `d <= v*dt`).
  - Counter-direction call eligibility during `BOARDING` so passengers never ride the wrong way before reversal.
  - `IDLE` / already-at-floor assignment transitions (doors closed vs opening vs boarding vs closing).

---

### M2: Scalable Stress-Test Benchmark Generator & Request I/O (`28% → 42%`)
- **Ex3 Items Covered:** `7` (Time-based request list `time, src, target` & auto-generator from simulation JSON)
- **Strategic Objective:** Create a realistic, deterministic traffic generator whose arrival intensity scales automatically with elevator count `M` and capacity so multi-elevator systems face genuinely tougher benchmarks.
- **Prerequisites:** `M0`, `M1` (uses `SimulationConfig` and `CallRequest` / `SimulationEngine` compatibility).
- **High-Level Deliverables:**
  - `RequestGenerator` using seeded Non-Homogeneous Poisson Process (NHPP) thinning and fleet-throughput scaling (`mu_fleet = M * C_pax / RTT_est`, scaled by difficulty `light`/`normal`/`heavy`/`extreme`).
  - All 5 traffic profiles: `morning_up_peak`, `evening_down_peak`, `lunch_two_way`, `interfloor_random`, and the 3-phase `stress_wave` composite benchmark (including multi-person group arrivals and passenger weight distributions).
  - `generator/io.py` for loading and saving request lists in JSON and CSV (`id,call_time,src,target,passenger_count,weight_kg`).
- **Exit Gate (Definition of Done):**
  - Identical `SimulationConfig` + `random_seed` produces byte-identical request streams across runs.
  - Increasing `elevators.count` (`2 → 4 → 8`) with `scale_with_elevators=True` increases generated demand monotonically.
  - Generated streams pass all floor-bound and `src != target` checks and round-trip cleanly through CSV/JSON I/O.
- **Sub-Plan Deepening Focus:**
  - Calibrating `RTT_est` and `stress_wave` surge peaks so `heavy` stresses baselines without deadlocking realistic fleets, while `extreme` reliably triggers capacity overflow and door re-opens.
  - Handling edge cases like single-floor-delta buildings or negative basement floors (`min_floor < 0`).

---

### M3: Allocator Subsystem, Smart Destination Dispatch & Plugin Loader (`42% → 58%`)
- **Ex3 Items Covered:** `2` (Optimization problem realization), `5` (Allocation method design), `8` (Multi-algorithm execution)
- **Strategic Objective:** Build the pluggable `Allocator` interface, enforce `stop_queue_override` safety/physics guardrails, implement strong baseline and Smart Destination Dispatch algorithms, and support loading external `.py` solvers.
- **Prerequisites:** `M1` (and verified end-to-end with `M2` streams once ready).
- **High-Level Deliverables:**
  - `Allocator` ABC (`on_simulation_start`, `allocate -> AllocationDecision | int`, observation-only `on_tick`) and `SimulationEngine` override validation + safe fallback (`InvalidStopQueueOverrideWarning`).
  - Reference baselines: `FCFSAllocator`, `NearestElevatorAllocator`, `SCANLookAllocator`.
  - Primary solver: `SmartDestinationDispatchAllocator` using marginal total-time simulation ($\Delta T_{\text{new}} + \alpha \cdot \Delta T_{\text{existing}}$), dynamic door-delay awareness, destination-grouping bonus, and capacity penalty.
  - `AlgorithmLoader` (`loader.py`): isolated module loading for external `.py` files (supports `Allocator` subclass or standalone `allocate(request, building)` function), return validation, and `allocator_timeout_ms` enforcement.
  - Example template (`examples/sample_external_allocator.py`) + headless CLI runner (`cli.py`) for quick multi-algorithm benchmarking.
- **Exit Gate (Definition of Done):**
  - `SmartDestinationDispatchAllocator` outperforms `FCFSAllocator` and `NearestElevatorAllocator` on mean Total Service Time $T$ across `stress_wave` benchmarks.
  - Valid `stop_queue_override` lists are honored; unsafe/unphysical overrides fall back safely with structured warnings.
  - `AlgorithmLoader` cleanly loads valid external `.py` subclasses/functions and surfaces clear diagnostics for broken, out-of-range, or timed-out plugins.
- **Sub-Plan Deepening Focus:**
  - Aligning `SmartDestinationDispatchAllocator`'s fast marginal-cost estimator with `Elevator`'s real kinematics and dynamic door timing so predicted $\Delta T$ matches reality.
  - Cross-platform per-call timeout handling in Python on Windows without brittle OS-signal issues.
  - Exact ordering validation rules for `stop_queue_override` (ensuring `src` precedes `target` for waiting calls while permitting multi-visit floors).

---

### M4: Web Bridge (FastAPI/WS) & Interactive 3D Web GUI (`58% → 78%`)
- **Ex3 Items Covered:** `8` (Complete GUI — open design, 3D web experience, live simulation & comparison)
- **Strategic Objective:** Deliver an intuitive, responsive browser-based 3D visualization and control center that lets users inspect building traffic in real space, place live Destination Dispatch calls, upload `.py` algorithms, and compare benchmarks.
- **Prerequisites:** `M2`, `M3`.
- **High-Level Deliverables:**
  - FastAPI backend (`web/app.py`, `web/session.py`, `web/schemas.py`) with REST endpoints (`/api/config`, `/api/generate`, `/api/requests/upload`, `/api/allocators/*`, `/api/benchmark`, `/api/export/log`) and `/ws/sim` WebSocket streaming at ~20–30 Hz independent of physics `dt_s`.
  - Three.js 3D scene (`frontend/js/scene3d.js`): auto-framed cutaway building for any floor/elevator count, glass-fronted cars moving smoothly at `position_m`, dual sliding doors driven by `door_open_ratio`, status/obstruction/capacity colors, and color-coded 3D passenger avatars waiting, boarding, riding, and alighting.
  - Camera & simulation controls: `OrbitControls` (orbit/pan/zoom + optional WASD), **Reset Camera** button, **Overview / Lobby / Follow Elevator #k** presets, Play/Pause, Step `+1s`, Speed (`0.5x`–`50x`), and **Reset Simulation** button.
  - Interactive panels: **Destination Dispatch Kiosk** (`From -> To` returning *"Go to Elevator #k"* live), **Config JSON editor/generator**, **`.py` Algorithm Uploader + Benchmark Scoreboard**, live metrics HUD, and **Item 10 Log (CSV) / Config (JSON)** downloads.
- **Exit Gate (Definition of Done):**
  - Launching the web server opens a working 3D building that animates smooth motion, dynamic door dwell/re-openings, and passengers without blocking the backend simulation.
  - Free camera movement, Reset Camera, Reset Simulation, speed controls, live kiosk allocation, `.py` algorithm upload, multi-algorithm benchmark table, and CSV export all work end-to-end in the browser.
  - FastAPI REST & WebSocket integration tests pass.
- **Sub-Plan Deepening Focus:**
  - Three.js asset/library delivery (local vendored ES modules vs CDN fallback) and instanced/pooled passenger meshes to keep 60 FPS during `extreme` stress waves.
  - Keeping WebSocket frame payloads compact and decoupling render interpolation from headless benchmark execution.

---

### M5: Comprehensive Testing, Multi-Fleet Stress Validation & Tuning (`78% → 86%`)
- **Ex3 Items Covered:** `9` (Define and execute a testing strategy)
- **Strategic Objective:** Harden the entire simulator with exhaustive invariant, edge-case, regression, and multi-fleet scaling tests, and tune `SmartDestinationDispatchAllocator` parameters based on empirical stress benchmarks.
- **Prerequisites:** `M2`, `M3`, `M4`.
- **High-Level Deliverables:**
  - Complete `pytest` suite matching Section 9 of the design spec: kinematics, dynamic doors, capacity overflow, override guardrails, `AlgorithmLoader` fault modes, generator determinism/scaling, Item 10 log reconciliation, and FastAPI/WebSocket smoke tests.
  - Multi-fleet stress benchmark matrix (e.g., `2`, `4`, `6`, `8` elevators across `light` → `extreme` difficulties and all 5 traffic profiles) verifying zero unserved passengers within drain timeouts.
  - Parameter sensitivity tuning for `SmartDestinationDispatchAllocator` (e.g., $\alpha$ weight on existing passenger delay and destination-grouping bonus).
- **Exit Gate (Definition of Done):**
  - 100% of unit and integration tests pass with zero skipped assertions.
  - Stress sweeps confirm `SmartDestinationDispatchAllocator` consistently beats baselines across fleet sizes and traffic profiles, with clean Item 10 logs and zero invariant violations.
- **Sub-Plan Deepening Focus:**
  - Property-style / fuzz tests with random seeds to uncover subtle boarding/turnaround corner cases.
  - Tuning $\alpha$ and grouping bonuses without causing starvation of lone callers on distant floors.

---

### M6: ESP32 Hardware-in-the-Loop Integration (`86% → 95%`)
- **Ex3 Items Covered:** `3` (Simulator + ESP32 high-level integration), `11` (ESP32 microcontroller connected to PC simulator via WiFi or BLE)
- **Strategic Objective:** Bring the physical ESP32 microcontroller online as a real-time remote allocator connected to the PC simulator over WiFi or BLE, demonstrating true end-to-end hardware-in-the-loop Destination Dispatch.
- **Prerequisites:** `M3` (stable `Allocator` & snapshot contract; can begin prototyping parallel to `M4`, finalized after `M5`).
- **High-Level Deliverables:**
  - PC-side `ESP32Allocator(Allocator)` in `src/elevator_sim/allocators/esp32_adapter.py` implementing the compact JSON wire contract (HTTP/WebSocket over WiFi and/or `bleak` Nordic UART Service over BLE).
  - Timeout & resilience handling (`250 ms` configurable hardware timeout with automatic fallback to `SmartDestinationDispatchAllocator` and latency telemetry logging).
  - ESP32 firmware project (C++/Arduino or MicroPython) receiving `(request, building)` JSON, executing the allocation algorithm on-device, returning `{"elevator_id": ...}`, and optionally displaying status on serial/LEDs/screen.
  - Integration into the Web UI allocator dropdown / CLI so the ESP32 can be benchmarked directly against software allocators on the same 3D scene.
- **Exit Gate (Definition of Done):**
  - PC simulator sends real-time `(src, target)` requests + building state to the physical ESP32 over WiFi or BLE and receives valid `elevator_id` decisions within timeout.
  - Disconnecting or delaying the ESP32 gracefully triggers fallback without crashing or stranding passengers in the 3D simulator.
  - End-to-end hardware-in-the-loop run completes and exports a valid Item 10 log.
- **Sub-Plan Deepening Focus:**
  - Choosing primary transport (WiFi HTTP/WebSocket vs BLE UART) and compacting payload size so large fleets (`8+` elevators) fit comfortably in ESP32 JSON buffers under low latency.
  - Porting the lightweight allocation heuristic cleanly to embedded memory/CPU constraints.

---

### M7: Final Packaging, Architecture Docs, Results Analysis & Demo Prep (`95% → 100%`)
- **Ex3 Items Covered:** `2`, `3`, `4`, `9`, `12` (Final conclusions, results summary, and assignment submission)
- **Strategic Objective:** Synthesize the finished codebase, experimental benchmarks, and hardware integration into a polished academic deliverable ready for grading and live demonstration.
- **Prerequisites:** `M5`, `M6`.
- **High-Level Deliverables:**
  - Finalized High-Level & Low-Level Design documentation (UML class diagrams, sequence diagrams for Destination Dispatch + ESP32 loop) matching the implemented code (`Ex3 Items 3–4`).
  - Reproducible benchmark report & charts comparing `FCFS`, `NearestElevator`, `SCANLook`, `SmartDestinationDispatch`, and `ESP32Allocator` across fleet sizes (`2..8` elevators) and traffic profiles (`Ex3 Item 12`).
  - Clean `README.md` with setup, CLI commands, Web 3D UI walkthrough, plugin authoring guide, and ESP32 setup instructions.
  - Rehearsed live demo script (3D web kiosk + stress test + `.py` plugin swap + ESP32 live allocation).
- **Exit Gate (Definition of Done):**
  - All 12 Ex3 ToDo items are verified complete and linked to working code, tests, or report sections.
  - Fresh-clone setup and end-to-end demo smoke check succeed cleanly.
- **Sub-Plan Deepening Focus:**
  - Curating the clearest visual tables/plots from `SimulationRecorder` outputs to tell a compelling engineering story for Item 12.

---

## 6. Complete Ex3 Assignment Coverage Matrix (Items 1–12)

| Ex3 ToDo Item | Requirement | Owning Milestone(s) | Primary Tangible Artifact |
| :---: | :--- | :---: | :--- |
| **1** | Construct a repo | **M0** | Git repository, `pyproject.toml`, structured `src/elevator_sim/` & `frontend/` |
| **2** | Define the optimization problem | **M3, M7** | Formal objective ($T_i = W_i + R_i$) in spec, `BenchmarkResult`, final report |
| **3** | High-level design (simulator + ESP32) | **M6, M7** | Layered architecture + HLD diagrams covering Python core, 3D UI, and ESP32 |
| **4** | Low-level design (classes, methods, params) | **M0, M1, M7** | `CallRequest`, `Elevator`, `Building`, `SimulationEngine`, `Allocator` + UML docs |
| **5** | Design the allocation method | **M3** | `SmartDestinationDispatchAllocator` + reference baselines |
| **6** | Detailed simulation parameters in JSON | **M0** | `SimulationConfig` schema + `configs/*.json` presets |
| **7** | Time-based request list (`time, src, target`) + auto-generator | **M2** | `RequestGenerator` + CSV/JSON request I/O |
| **8** | Complete building simulation + GUI | **M1, M3, M4** | Headless `SimulationEngine` + FastAPI/Three.js 3D Web GUI |
| **9** | Define a testing strategy | **M5, M7** | `pytest` unit/integration suite + multi-fleet stress validation report |
| **10** | Output log matching request format + allocation + stop lines | **M1** | `SimulationRecorder` unified chronological CSV (`CALL` + `STOP`) |
| **11** | Implement allocation on ESP32 via BLE/WiFi | **M6** | `ESP32Allocator` adapter + ESP32 microcontroller firmware |
| **12** | Conclude assignment & write short results description | **M7** | Benchmark analysis summary & final assignment conclusion doc |

---

## 7. Cross-Cutting Risk Register

| Risk | Impacted Milestones | Failure Mode | Mitigation Strategy |
| :--- | :---: | :--- | :--- |
| **Estimator vs. Physics Drift** | M3, M5 | `SmartDestinationDispatchAllocator`'s fast cost estimator diverges from `Elevator`'s real braking & dynamic door times, causing suboptimal picks. | Share exact kinematic/door timing formulas between `Elevator` and the smart estimator; validate correlation in M5 tuning tests. |
| **3D FPS Drop on Extreme Load** | M4 | Rendering hundreds of individual passenger meshes under `extreme` stress waves lags the browser. | Keep simulation clock decoupled from 3D FPS; use lightweight geometry/instancing and compact WebSocket state diffs. |
| **Faulty External `.py` Plugins** | M3, M4 | Classmate plugins raise exceptions, loop infinitely, return invalid elevator IDs, or break stop invariants. | Enforce per-call timeout (`allocator_timeout_ms`), strict return & `stop_queue_override` guardrails, and clear UI error banners. |
| **Counter-Direction / Capacity Stranding** | M1, M5 | Edge cases during turnaround, late arrivals, or repeated capacity overflows strand a passenger indefinitely. | Enforce directional `BOARDING` eligibility, `max_door_reopens` cap, automatic floor re-queue on overflow, and zero-unserved invariant tests. |
| **ESP32 Latency or Buffer Limits** | M6 | WiFi/BLE round-trips exceed timeout or large fleet JSON payloads overflow ESP32 RAM. | Compact the wire DTO (`id, floor, dir, state, load, cap, stops`) and implement automatic fallback to `SmartDestinationDispatchAllocator`. |
| **Late Class JSON Schema Changes** | M0, M4 | Classmates/lecturer adjust the agreed Item 6 JSON parameter names mid-semester. | Isolate all JSON parsing inside `SimulationConfig` (`core/config.py`) with a thin adapter/alias layer so core classes remain insulated. |

---

## 8. Next Step

Once you approve this `0% → 100%` Master Roadmap (or tell me any milestone weights, ordering, or scope changes you want), our next step is to **deepen Milestone `M0` (`0% → 10%`) into its own detailed implementation plan** (`docs/superpowers/plans/M0-foundation-schemas.md`) and start building!
