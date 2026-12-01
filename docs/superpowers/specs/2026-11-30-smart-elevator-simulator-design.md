# Smart Elevator Simulator — End-to-End Design Specification (Ex3 Phase 1)

**Date:** 2026-11-30  
**Course:** Introduction to Software Engineering (OOP / OOD) — Ariel University  
**Assignment:** Ex3: End-to-End Design of a Smart Elevator System  
**Scope:** Phase 1 — Simulator, Scalable Stress-Test Benchmark, Pluggable Allocators, 3D Web GUI, and Phase 2 Hardware Integration Seam

> **Legend for Agent & Human Readers**  
> - `[Assignment Requirement]` — Derived directly from the Ex3 assignment PDF.  
> - `[User Decided]` — Explicitly chosen by the user during brainstorming.  
> - `[Proposed Default]` — Concrete engineering decision made to keep the spec unambiguous and buildable; the user can override any of these before implementation planning.

---

## 1. Project Overview, Intent & Assignment Traceability

This project implements the **software simulator and benchmarking platform** for an end-to-end **Destination Dispatch Smart Elevator System**. Unlike conventional two-button ("Up"/"Down") elevators, passengers request their exact target floor (`src -> target`) at a lobby/floor kiosk or mobile app before boarding. The system immediately allocates an elevator in real time (`online`) and directs the passenger to that specific car (e.g., *"Go to Elevator #2"*), grouping passengers with overlapping or adjacent destinations to minimize overall waiting-to-destination time.

The simulator serves three purposes:
1. **Textbook OOP/OOD architecture** cleanly separating domain entities, kinematics/door physics, request generation, allocation algorithms, and visualization.
2. **Scalable stress-test benchmarking** where traffic demand scales automatically with elevator count and capacity, allowing fair comparison between built-in algorithms and externally loaded `.py` algorithms.
3. **Clean hardware seam** so the exact same `Allocator` contract can later delegate decisions over WiFi/BLE to an ESP32 microcontroller (Phase 2).

### Core User Decisions Captured
- **Language:** Python (`[User Decided]`) for all domain models, physics, stress-test generation, allocation algorithms, and backend server.
- **Building topology:** Single multi-story building with configurable floor range and multiple elevators (`[User Decided]`).
- **Destination Dispatch UX:** Passengers submit `(src, target)` and receive an immediate elevator assignment (`elevator_id`) telling them which car to board (`[User Decided]`, `[Assignment Requirement]`).
- **Dynamic door physics:** Doors take longer to close / hold / re-open when more passengers are boarding or arriving during closing (`[User Decided]`).
- **Allocator contract (Option 2):** Default sweep (`LOOK`/`SCAN`) managed by the elevator, with an *optional* `stop_queue_override` so simple algorithms and the ESP32 only need to return `elevator_id`, while advanced Destination Dispatch algorithms can customize stop ordering (`[User Decided]`).
- **Pluggable algorithms:** Ability to load external `.py` algorithms (e.g., a classmate's or alternative solver) and benchmark them on identical scenarios (`[User Decided]`).
- **Stress-test scaling:** Traffic intensity scales up automatically as the number of elevators increases (`[User Decided]`).
- **3D Web GUI:** Runs in a web browser with 3D graphics, free camera movement in 3D space, and a Reset button (`[User Decided]`).

### Assignment PDF Traceability (Ex3 ToDo Items 1–12)

| Ex3 Item | Requirement Summary | Phase | How Covered in This Spec |
| :--- | :--- | :--- | :--- |
| **1** | Construct a repo | Phase 1 | Clean Python + web repo layout (Section 5) |
| **2** | Define the optimization problem | Phase 1 | Formal mathematical problem & objective metrics (Section 4) |
| **3** | High-level design (simulator + ESP32) | Phase 1 | Layered architecture with `Allocator` abstraction + ESP32 adapter seam (Sections 5 & 8) |
| **4** | Low-level design (classes, public methods, params) | Phase 1 | Full OOP class contracts & snapshot DTOs (Section 6) |
| **5** | Design the allocation method | Phase 1 | Built-in `SmartDestinationDispatchAllocator` + baselines (Section 6.5) |
| **6** | Detailed simulation parameters in JSON | Phase 1 | Strict `SimulationConfig` JSON schema & defaults (Section 6.1) |
| **7** | Time-based request list (`time, src, target`) + auto-generator | Phase 1 | `CallRequest` & scalable `RequestGenerator` + JSON/CSV I/O (Section 6.8) |
| **8** | Complete building simulation + GUI | Phase 1 | `SimulationEngine` + Three.js 3D web viewer & kiosk (Sections 6.9 & 7) |
| **9** | Define a testing strategy | Phase 1 | Unit, physics, invariant, plugin, and benchmark test matrix (Section 9) |
| **10** | Output log matching request format + allocation + stop lines | Phase 1 | Unified chronological log & CSV/JSON exporters (Section 6.10) |
| **11** | Implement allocation on ESP32 via BLE/WiFi | Phase 2 | Exact JSON/HTTP/WS/BLE contract defined now in `ESP32Allocator` seam (Section 8) |
| **12** | Conclude assignment & write up results | Phase 2 | Exportable benchmark scoreboard & summary metrics support final report |

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **Clean OOP/OOD separation:** Core simulation runs completely headless with zero web/UI dependencies, enabling fast deterministic batch runs and unit testing.
- **True Destination Dispatch:** Passengers commit to their assigned elevator upon call (`assigned_elevator_id`) and only board that elevator.
- **Realistic elevator & door physics:** Continuous kinematics (acceleration, cruise, deceleration, braking commit distance), capacity limits (passenger count and weight), and passenger-dependent door dwell/closing/re-opening.
- **Deterministic scalable benchmarks:** Given a `SimulationConfig` (including `random_seed`), `RequestGenerator` produces identical stress-test streams whose load scales automatically with elevator count `M`.
- **Safe external algorithm loading:** Load a `.py` file via CLI or Web UI upload, execute it against immutable state snapshots, validate its output, and compare scores on a leaderboard.
- **Interactive 3D Web UI:** Smooth 60 FPS Three.js scene with free 3D camera movement, Reset Camera, Reset Simulation, playback speed control, live Destination Dispatch kiosk, and Item 10 log export.

### Non-Goals (Phase 1)
- Multi-building side-by-side 3D rendering (comparison is done via runs/scoreboard on one building at a time `[User Decided]`).
- Writing ESP32 C++/MicroPython firmware or BLE host drivers (Phase 2; only the interface contract is designed here).
- Multi-user authentication, cloud deployment, or persistent database storage.
- Multi-threaded/sandboxed OS containerization for untrusted internet code (local academic/classmate plugins are validated in-process with timeouts; see Section 6.6).

### Anti-Goals (Failure Modes to Avoid)
- **Coupling simulation state to browser frame rate:** The physics clock (`dt = 0.05s`) must be completely independent of Three.js rendering FPS.
- **Letting allocators mutate live state:** Passing live `Elevator` or `Building` instances to plugins would let buggy algorithms corrupt positions, queues, or clocks. Plugins receive frozen snapshots only.
- **Unbounded door-hold deadlocks:** If late arrivals keep interrupting `DOORS_CLOSING` indefinitely, an elevator could stall forever. Re-opens per stop must be capped (`max_door_reopens`).
- **Ignoring braking distance during stop overrides:** Allowing an algorithm to force an immediate stop closer than `v^2 / (2a)` breaks physical kinematics.

---

## 3. Architecture Approaches Considered

### Approach A: Pure Python OOP Core + Thin FastAPI/WebSocket Server + Three.js 3D Frontend *(Recommended `[Proposed Default]`)*
- **How it works:** All simulation classes (`Building`, `Elevator`, `CallRequest`, `SimulationEngine`, `Allocator`, `RequestGenerator`, `SimulationRecorder`) live in a pure Python package `elevator_sim`. A thin FastAPI backend exposes REST endpoints and a WebSocket stream (`/ws/sim`) sending compact JSON state frames to a Three.js single-page app (`frontend/`).
- **Pros:** Directly satisfies Python preference, clean OOP/OOD grading, direct `.py` algorithm loading, effortless headless `pytest` and batch benchmarking, smooth WebGL 3D camera/controls in any browser, and trivial Phase 2 integration with ESP32 over local WiFi/BLE.
- **Cons:** Requires running a local Python web server and writing a lightweight JS/Three.js viewer (no build step needed if using ES modules / vendored or CDN Three.js `[Proposed Default: vendored/local ES modules or CDN with clear offline fallback]`).

### Approach B: Pure Python Desktop 3D (Panda3D / Ursina / PyOpenGL) *(Rejected)*
- **How it works:** Everything runs in a single Python desktop window using a Python game engine.
- **Why rejected:** Explicitly misses the `[User Decided]` requirement to **run on the web**, produces clunky form/table UIs for JSON editing, algorithm uploading, and benchmark comparison tables, and couples UI event loops with simulation code.

### Approach C: Browser-Only JavaScript / TypeScript Simulator *(Rejected)*
- **How it works:** Both the simulation engine and Three.js renderer run in the browser.
- **Why rejected:** Conflicts with Python preference, makes loading classmates' Python `.py` algorithms require Pyodide/WebAssembly hacks, and cannot easily talk to a local ESP32 over serial/BLE/local network without a backend bridge anyway.

---

## 4. Optimization Problem Formalization (Ex3 Item 2)

### Building & Fleet Model
- Floors: integer range $F = \{F_{\min}, F_{\min}+1, \dots, F_{\max}\}$ where $F_{\min} \le 0 \le F_{\max}$ (e.g., `min_floor = 0` or `-2`, `max_floor = 15`), with uniform inter-floor height $h$ (meters).
- Fleet: $M \ge 1$ homogeneous (configurable) smart elevators $E = \{0, 1, \dots, M-1\}$, each with max passenger capacity $C_{\text{pax}}$, max weight $C_{\text{kg}}$, max speed $v_{\max}$, acceleration $a$, and door timings.

### Online Call Stream
- A sequence of requests $R = \{r_1, r_2, \dots, r_N\}$ ordered by non-decreasing call time $t_i^{\text{call}} \ge 0$:
  $$r_i = \bigl(\text{id}_i,\; t_i^{\text{call}},\; s_i,\; d_i,\; p_i,\; w_i\bigr)$$
  where $s_i \in F$ is source floor, $d_i \in F \setminus \{s_i\}$ is target floor, $p_i \ge 1$ is passenger group size (`passenger_count`, default `1`), and $w_i > 0$ is total weight in kg.
- **Online Constraint:** At simulation time $t$, the `Allocator` only sees requests with $t_i^{\text{call}} \le t$ and current elevator/building state snapshots. Future requests ($t_j^{\text{call}} > t$) are strictly hidden.
- **Immediate Binding (Destination Dispatch):** Upon receiving $r_i$ at $t = t_i^{\text{call}}$, the allocator outputs an assignment $e_i \in E$ (and optionally a valid stop queue override for elevator $e_i$). The passenger(s) wait at floor $s_i$ exclusively for elevator $e_i$.

### Objective Function & Metrics
For each completed request $r_i$, let:
- **Wait Time (Hall Wait):** $W_i = t_i^{\text{pickup}} - t_i^{\text{call}}$ (time from call until boarding completes / doors allow entry; specifically `pickup_time` when passenger enters car).
- **Ride Time (In-Car Transit):** $R_i = t_i^{\text{dropoff}} - t_i^{\text{pickup}}$ (time from boarding until alighting at $d_i$).
- **Total Service Time (PDF Primary Metric):**
  $$T_i = t_i^{\text{dropoff}} - t_i^{\text{call}} = W_i + R_i$$

**Primary Objective (per Ex3 PDF):** Minimize the mean total time between calling an elevator and arriving at the destination across all $N$ requests:
$$\min \;\frac{1}{N} \sum_{i=1}^{N} T_i = \min \;\frac{1}{N} \sum_{i=1}^{N} \bigl(t_i^{\text{dropoff}} - t_i^{\text{call}}\bigr)$$

**Secondary Evaluation Metrics (recorded in `BenchmarkResult`):**
- Mean, median (`p50`), `p95`, and max Wait Time $W_i$
- Mean, `p95`, and max Ride Time $R_i$
- Mean, `p95`, and max Total Service Time $T_i$
- Throughput (requests served per minute)
- Total fleet travel distance (meters) & total stops made
- Total door re-open events (congestion indicator) & capacity overflow rejections (missed boardings requiring re-visit)
- Unserved calls count (must be `0` within simulation drain window for a valid run)

---

## 5. High-Level Architecture & Proposed Repository Structure (Ex3 Item 3)

### Layered Architecture Diagram

```text
+-----------------------------------------------------------------------+
|  Layer 4: Presentation & Control (Browser + Thin FastAPI Bridge)      |
|  - Three.js 3D Building/Elevators/Passengers + Free Camera + Reset    |
|  - Destination Dispatch Kiosk UI, Playback Controls, Scoreboard       |
|  - FastAPI REST + WebSocket (/ws/sim)                                 |
+-----------------------------------+-----------------------------------+
                                    | JSON frames & commands
                                    v
+-----------------------------------------------------------------------+
|  Layer 1: Core Simulation Engine (Pure Python, Zero Web Imports)      |
|  - SimulationConfig (JSON validated)                                  |
|  - Building, Elevator (kinematics + dynamic doors), CallRequest       |
|  - SimulationEngine (fixed dt clock, dispatch, boarding, drain)       |
|  - SimulationRecorder (Item 10 log + metrics + frame snapshots)       |
+-----------------+---------------------------------+-------------------+
                  |                                 |
                  | reads/generates                 | passes frozen
                  v                                 | snapshots, gets
+-----------------------------------+               | AllocationDecision
|  Layer 3: Request Generation      |               v
|  - RequestGenerator (scalable     |  +--------------------------------+
|    stress benchmarks by M & cap)  |  |  Layer 2: Allocator Subsystem    |
|  - Traffic profiles + CSV/JSON IO |  |  - Allocator (ABC)               |
+-----------------------------------+  |  - Built-in Smart & Baseline     |
                                       |  - AlgorithmLoader (.py upload)  |
                                       |  - [Phase 2] ESP32Allocator      |
                                       +--------------------------------+
```

### Proposed Repository Directory Tree

```text
Elivetors/
├── docs/
│   └── superpowers/
│       └── specs/
│           └── 2026-11-30-smart-elevator-simulator-design.md
├── configs/
│   ├── default_building.json
│   ├── stress_small_2elev.json
│   └── stress_heavy_6elev.json
├── examples/
│   └── sample_external_allocator.py        # Template for classmates / custom algorithms
├── src/
│   └── elevator_sim/
│       ├── __init__.py
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py                   # SimulationConfig + JSON schema validation
│       │   ├── models.py                   # CallRequest, CallState, ElevatorState, Snapshots
│       │   ├── elevator.py                 # Elevator kinematics, LOOK queue, dynamic door physics
│       │   ├── building.py                 # Building state & floor queues
│       │   ├── engine.py                   # SimulationEngine (orchestrator + fixed-dt loop)
│       │   └── recorder.py                 # SimulationRecorder (metrics, Item 10 log, BenchmarkResult)
│       ├── allocators/
│       │   ├── __init__.py
│       │   ├── base.py                     # Allocator ABC, AllocationDecision, override validator
│       │   ├── baselines.py                # FCFSAllocator, NearestElevatorAllocator, SCANLookAllocator
│       │   ├── smart_dd.py                 # SmartDestinationDispatchAllocator
│       │   ├── loader.py                   # AlgorithmLoader (.py file discovery, validation, timeout)
│       │   └── esp32_adapter.py            # Phase 2 stub/contract for ESP32 WiFi/BLE
│       ├── generator/
│       │   ├── __init__.py
│       │   ├── request_generator.py        # Scalable NHPP stress-test RequestGenerator
│       │   └── io.py                       # Request list JSON & CSV load/save
│       ├── web/
│       │   ├── __init__.py
│       │   ├── app.py                      # FastAPI app, REST routes, static serving
│       │   ├── session.py                  # Active sim session controller (async loop + reset)
│       │   └── schemas.py                  # Pydantic API request/response models
│       └── cli.py                          # Headless CLI runner & benchmark comparator
├── frontend/
│   ├── index.html
│   ├── css/
│   │   └── styles.css
│   └── js/
│       ├── main.js                         # App bootstrap, WebSocket client, UI wiring
│       ├── scene3d.js                      # Three.js building, shafts, cars, doors, passengers, camera
│       ├── kiosk.js                        # Destination Dispatch floor->target kiosk & feedback banner
│       └── scoreboard.js                   # Algorithm upload & benchmark comparison table
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
└── pyproject.toml
```

---

## 6. Low-Level OOP Design, Schemas & Physics Contracts (Ex3 Items 4, 5, 6, 7, 10)

### 6.1 `SimulationConfig` JSON Format (Ex3 Item 6)

All simulation parameters are stored in a single validated JSON file (`pydantic` v2 or dataclass validator `[Proposed Default: Pydantic v2]`).

```json
{
  "schema_version": "1.0",
  "building": {
    "name": "Ariel Smart Tower",
    "min_floor": 0,
    "max_floor": 14,
    "floor_height_m": 3.5,
    "lobby_floor": 0
  },
  "elevators": {
    "count": 4,
    "capacity_passengers": 10,
    "capacity_kg": 800.0,
    "max_speed_mps": 2.5,
    "acceleration_mps2": 1.0,
    "initial_floors": [0, 0, 7, 14]
  },
  "doors": {
    "open_time_s": 1.5,
    "close_time_s": 1.8,
    "min_dwell_s": 2.0,
    "boarding_time_per_person_s": 0.8,
    "alighting_time_per_person_s": 0.6,
    "close_extra_per_person_s": 0.25,
    "max_door_reopens": 5
  },
  "simulation": {
    "dt_s": 0.05,
    "random_seed": 42,
    "drain_timeout_s": 600.0,
    "allocator_timeout_ms": 50.0
  },
  "traffic": {
    "profile": "stress_wave",
    "difficulty": "heavy",
    "duration_s": 300.0,
    "avg_passenger_weight_kg": 75.0,
    "weight_std_kg": 12.0,
    "group_arrival_probability": 0.25,
    "max_group_size": 4,
    "scale_with_elevators": true
  }
}
```

#### Parameter Reference & Invariants
- `building.min_floor <= building.lobby_floor <= building.max_floor`; `max_floor > min_floor`; `floor_height_m > 0`.
- `elevators.count >= 1`; `capacity_passengers >= 1`; `capacity_kg > 0`; `max_speed_mps > 0`; `acceleration_mps2 > 0`.
- `elevators.initial_floors`: optional list of length `count` (if omitted, all start at `lobby_floor`).
- `doors.*`: all timings `>= 0`; `open_time_s > 0`, `close_time_s > 0`, `max_door_reopens >= 0`.
- `simulation.dt_s`: default `0.05`s (20 physics ticks per second), range `[0.01, 0.2]`.
- `traffic.profile`: one of `"morning_up_peak"`, `"evening_down_peak"`, `"lunch_two_way"`, `"interfloor_random"`, `"stress_wave"`.
- `traffic.difficulty`: one of `"light"`, `"normal"`, `"heavy"`, `"extreme"`.

---

### 6.2 Core Domain Models (`models.py`)

#### Enums
```python
class Direction(IntEnum):
    DOWN = -1
    IDLE = 0
    UP = 1

class CallState(str, Enum):
    PENDING = "PENDING"         # Created, not yet released at call_time
    WAITING = "WAITING"         # Assigned to an elevator, waiting at src floor
    ONBOARD = "ONBOARD"         # Inside assigned elevator
    COMPLETED = "COMPLETED"     # Dropped off at target floor
    UNSERVED = "UNSERVED"       # Drain timeout exceeded before dropoff

class ElevatorState(str, Enum):
    IDLE = "IDLE"
    ACCELERATING = "ACCELERATING"
    CRUISING = "CRUISING"
    DECELERATING = "DECELERATING"
    DOORS_OPENING = "DOORS_OPENING"
    BOARDING = "BOARDING"
    DOORS_CLOSING = "DOORS_CLOSING"
```

#### `CallRequest`
Represents a single Destination Dispatch request (1 passenger or a synchronized small group entering the same destination together).

- **Fields:**
  - `id: int` (1-based unique sequential ID)
  - `call_time: float` (seconds since simulation start, `>= 0.0`)
  - `src: int` (source floor)
  - `target: int` (destination floor, `target != src`)
  - `passenger_count: int = 1` (`>= 1`)
  - `weight_kg: float = 75.0` (`> 0`)
  - `assigned_elevator_id: int | None = None`
  - `assignment_time: float | None = None`
  - `pickup_time: float | None = None`
  - `dropoff_time: float | None = None`
  - `state: CallState = CallState.PENDING`
- **Properties & Methods:**
  - `direction -> Direction`: `UP` if `target > src` else `DOWN`.
  - `wait_time -> float | None`: `pickup_time - call_time` when picked up.
  - `ride_time -> float | None`: `dropoff_time - pickup_time` when completed.
  - `total_time -> float | None`: `dropoff_time - call_time` when completed.
  - `to_snapshot() -> CallRequestSnapshot`

#### Immutable Snapshot DTOs (Passed to Allocators)
All snapshot classes are `@dataclass(frozen=True)` with `tuple` collections so external algorithms cannot mutate simulator state:
- `CallRequestSnapshot(id, call_time, src, target, direction, passenger_count, weight_kg, assigned_elevator_id, state)`
- `ElevatorSnapshot(id, position_m, current_floor, velocity_mps, direction, state, door_open_ratio, door_timer_s, stop_queue: tuple[int, ...], onboard_requests: tuple[CallRequestSnapshot, ...], assigned_waiting_requests: tuple[CallRequestSnapshot, ...], passenger_count: int, current_weight_kg: float, capacity_passengers: int, capacity_kg: float)`
- `BuildingSnapshot(current_time_s, min_floor, max_floor, lobby_floor, floor_height_m, elevators: tuple[ElevatorSnapshot, ...], active_waiting_count: int, config_summary: dict[str, Any])`

---

### 6.3 `Elevator` Class & Kinematics / Dynamic Door Physics (`elevator.py`)

#### Public Fields & Telemetry
- `id: int`
- `position_m: float` (continuous height relative to `floor = 0`, where `floor_m(f) = f * floor_height_m`)
- `velocity_mps: float` (signed: positive = UP, negative = DOWN)
- `direction: Direction` (intended travel direction for LOOK sweep & passenger boarding)
- `state: ElevatorState`
- `door_open_ratio: float` (`0.0` fully closed .. `1.0` fully open)
- `door_timer_s: float` (remaining time in current door phase)
- `door_reopen_count_this_stop: int` (reset to `0` when doors finish closing or elevator departs)
- `door_obstructed: bool` (`True` momentarily when late passenger interrupts `DOORS_CLOSING`, visualized in 3D)
- `stop_queue: list[int]` (ordered list of floor stops to visit; `stop_queue[0]` is current active target floor. Adjacent duplicates like `[5, 5]` are forbidden, though a floor may appear once on an `UP` sweep and once on a `DOWN` sweep if needed, e.g., `[5, 12, 5, 2]` `[Proposed Default]`)
- `onboard: list[CallRequest]`
- `assigned_waiting: list[CallRequest]` (requests assigned to this car not yet boarded)
- Telemetry counters: `total_distance_m`, `total_stops`, `total_door_reopens`, `capacity_overflow_count`

#### Public Methods & Directional LOOK Semantics `[Proposed Default]`
- `assign_call(request: CallRequest) -> None`: Adds `request` to `assigned_waiting`. Unless `stop_queue_override` will replace `stop_queue`, calls `insert_call_default_look(request.src, request.target)` so both pickup and dropoff are scheduled in the appropriate directional sweep (handling `IDLE` / already-at-`src` edge cases).
- `insert_call_default_look(src: int, target: int) -> None`: Inserts `src` and `target` into `stop_queue` using directional **LOOK/SCAN** ordering:
  - Splits remaining stops into the current sweep leg (matching `direction` ahead of braking commit position) and the reverse sweep leg (and a third leg if `src` requires a later turnaround).
  - If `request.direction == elevator.direction` and `src` is reachable ahead of braking distance, `src` and `target` are placed in the current sweep (ascending for `UP`, descending for `DOWN`).
  - If `request.direction != elevator.direction` (counter-direction call) or `src` is already behind the braking commit point, `src` and `target` are placed in the reverse sweep so counter-direction passengers are **never** dragged in the wrong direction first.
  - Deduplicates only *consecutive* identical floors; ensures `src` appears before `target` along the sequence.
- `set_stop_queue(new_queue: list[int]) -> None`: Replaces `stop_queue` after validation by `SimulationEngine` (compressing any accidental adjacent duplicates).
- `step(dt: float, current_time: float, doors_cfg: DoorsConfig, building_cfg: BuildingConfig) -> list[StopEvent | CallEvent]`: Advances kinematics or door state machine by `dt`, returning any completed boarding, alighting, or stop-completion events.
- `current_passenger_count() -> int`, `current_weight_kg() -> float`, `can_fit(request: CallRequest) -> bool`
- `nearest_floor() -> int`, `braking_distance_m() -> float`, `can_stop_at_floor(floor: int) -> bool`
- `to_snapshot() -> ElevatorSnapshot`

#### Kinematics Specification (Continuous Physics)
Let target floor be $f_{\text{next}} = \text{stop\_queue}[0]$, target height $y_{\text{target}} = f_{\text{next}} \cdot h$, signed displacement $\Delta y = y_{\text{target}} - y$, distance $d = |\Delta y|$, and stopping distance $d_{\text{stop}} = \frac{v^2}{2 a}$:
1. **Commit Rule:** An elevator moving in direction $\text{sgn}(v)$ can only stop at floor $f$ if $\Delta y \cdot \text{sgn}(v) \ge d_{\text{stop}} - \epsilon$ (where $\epsilon = 0.02\text{ m}$). If a new stop is inserted closer than $d_{\text{stop}}$, it is placed *after* the current sweep reversal so the car never teleports or exceeds max deceleration $a$.
2. **ACCELERATING:** While $d > d_{\text{stop}}$ and $|v| < v_{\max}$, accelerate toward $\text{sgn}(\Delta y)$ at rate $a$, clamping $|v| \le v_{\max}$. Transition to `CRUISING` when $|v| = v_{\max}$, or `DECELERATING` when $d \le d_{\text{stop}}$.
3. **CRUISING:** Maintain $|v| = v_{\max}$ until $d \le d_{\text{stop}}$, then transition to `DECELERATING`.
4. **DECELERATING:** Apply acceleration opposite velocity at rate $a$. When $d \le 0.01\text{ m}$ (or target is crossed within the tick with $|v| \le a \cdot dt$), snap `position_m = y_target`, `velocity_mps = 0.0`, pop `stop_queue[0]`, increment `total_stops`, and transition to `DOORS_OPENING` with `door_timer_s = doors_cfg.open_time_s`.

#### Dynamic Door State Machine Specification `[User Decided]`
This directly implements passenger-count-dependent door dwell, closing, and re-opening:

```text
[Arrive at floor f]
        |
        v
  DOORS_OPENING  (duration: open_time_s; ratio: 0.0 -> 1.0)
        |
        v
    BOARDING     1. Alight all onboard requests with target == f.
                 2. Determine departure direction at floor f:
                    - If stop_queue is non-empty, departure_dir = sign(stop_queue[0] - f).
                    - If stop_queue is empty (car reached turnaround or was IDLE),
                      pick the direction of the earliest-called assigned_waiting
                      request at floor f (and align stop_queue accordingly).
                 3. Board eligible assigned_waiting requests at floor f (FIFO by
                    call_time) where req.direction == departure_dir (or if no
                    onboard passengers or stops dictate the opposite direction,
                    update departure_dir) AND can_fit(req) is True.
                    Ensure req.target is present after floor f in stop_queue.
                 4. Initial dwell timer:
                    t_dwell = max(min_dwell_s,
                                  n_alighting_pax * alighting_time_per_person_s
                                + n_boarding_pax  * boarding_time_per_person_s)
                 5. Any newly arrived eligible CallRequest assigned to THIS elevator
                    at floor f during BOARDING boards immediately (if can_fit) and adds
                    (req.passenger_count * boarding_time_per_person_s) to door_timer_s.
                 6. If unboarded assigned_waiting remain at floor f (either capacity full
                    or deferred to reverse sweep): ensure floor f remains scheduled in
                    stop_queue for the appropriate sweep; increment capacity_overflow_count
                    only when rejected due to capacity.
        | (door_timer_s <= 0)
        v
  DOORS_CLOSING  Base close duration:
                   t_close = close_time_s + (n_boarded_this_stop * close_extra_per_person_s)
                 Ratio interpolates 1.0 -> 0.0 over t_close.
                 *** Late-Arrival Interruption Rule ***:
                 If a newly arriving or waiting assigned CallRequest is at floor f
                 while DOORS_CLOSING AND can_fit(req) AND door_reopen_count < max_door_reopens:
                   - Set door_obstructed = True, increment door_reopen_count & total_door_reopens
                   - Transition back to DOORS_OPENING with remaining open time:
                     door_timer_s = (1.0 - door_open_ratio) * open_time_s
                   - Followed by BOARDING to load the late passenger(s)
        | (door_open_ratio <= 0.0)
        v
[Reset door_reopen_count = 0, door_obstructed = False]
[If stop_queue non-empty: set direction toward stop_queue[0] -> ACCELERATING; else IDLE]
```

*Note on Edge Case (`IDLE` at same floor):* If an `IDLE` elevator already sits at `req.src` with doors closed, assigning `req` transitions it immediately to `DOORS_OPENING` without moving. If it is in `DOORS_OPENING` or `BOARDING` at `req.src`, `req` boards during that stop and extends `BOARDING` dwell time accordingly.

---

### 6.4 `Building` Class (`building.py`)
- **Fields:**
  - `config: BuildingConfig`
  - `elevators: list[Elevator]`
  - `waiting_by_floor: dict[int, list[CallRequest]]` (active calls in `WAITING` state grouped by `src`)
- **Public Methods:**
  - `add_waiting_request(req: CallRequest) -> None`
  - `remove_waiting_request(req: CallRequest) -> None`
  - `get_elevator(elevator_id: int) -> Elevator`
  - `to_snapshot(current_time_s: float) -> BuildingSnapshot`

---

### 6.5 `Allocator` Interface, Override Guardrails & Built-in Algorithms (`base.py`, `baselines.py`, `smart_dd.py`)

#### `AllocationDecision` & `Allocator` ABC `[User Decided: Option 2]`
```python
@dataclass(frozen=True)
class AllocationDecision:
    elevator_id: int
    stop_queue_override: list[int] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

class Allocator(ABC):
    name: str = "UnnamedAllocator"
    version: str = "1.0"

    def on_simulation_start(self, config: SimulationConfig) -> None:
        """Optional hook called before a simulation run begins."""

    @abstractmethod
    def allocate(
        self,
        request: CallRequestSnapshot,
        building: BuildingSnapshot,
    ) -> AllocationDecision | int:
        """Return elevator_id (int) or AllocationDecision(elevator_id, optional stop_queue_override)."""

    def on_tick(self, building: BuildingSnapshot) -> None:
        """Optional observation-only per-tick hook (e.g., traffic/rush-hour pattern tracking).
        [Proposed Default] Phase 1 does not trigger proactive empty-car parking moves from on_tick()."""
```

- **Ergonomic Rule:** Returning a plain `int` (e.g., `return 2`) is automatically wrapped into `AllocationDecision(elevator_id=2, stop_queue_override=None)`, using the elevator's default `LOOK` stop insertion. This keeps simple classmate plugins and ESP32 responses minimal.

#### `stop_queue_override` Validation Guardrails (Enforced by `SimulationEngine`)
If `stop_queue_override` is non-None, the engine validates all invariants before applying it:
1. All floor numbers in `stop_queue_override` must be within `[min_floor, max_floor]`, with no consecutive duplicate floors.
2. **Safety / No-Drop Invariant:**
   - Every `target` floor of currently `onboard` passengers must appear in `stop_queue_override`.
   - Every `assigned_waiting` request (including the newly assigned `request`) must have an occurrence of its `src` in `stop_queue_override` (unless the elevator is already `DOORS_OPENING`/`BOARDING` at `src` for a matching direction) strictly followed by an occurrence of its `target` later in `stop_queue_override`.
3. **Physics / Braking Invariant:** If the elevator is currently `ACCELERATING`, `CRUISING`, or `DECELERATING`, the first stop `stop_queue_override[0]` must satisfy `elevator.can_stop_at_floor(stop_queue_override[0])` (or equal the current committed stop).
4. **Fallback on Invalid Override:** If any check fails, the engine logs a structured warning (`InvalidStopQueueOverrideWarning`), keeps the chosen `elevator_id`, and falls back to `elevator.insert_call_default_look(...)` so the simulation never deadlocks or strands passengers.

#### Built-in Reference Allocators
1. **`FCFSAllocator`** *(Baseline 1)*: Round-robin / least-recently-assigned elevator regardless of floor/direction. Useful lower-bound baseline.
2. **`NearestElevatorAllocator`** *(Baseline 2)*: Picks the elevator with minimum Manhattan floor distance `|elevator_floor - req.src|` (with light penalty for full capacity).
3. **`SCANLookAllocator`** *(Baseline 3)*: Classic directional sweep cost (prefers elevators already heading toward `req.src` in `req.direction`, otherwise estimates sweep turnaround distance).
4. **`SmartDestinationDispatchAllocator`** *(Primary Built-in Algorithm, Ex3 Item 5)*:
   - For each candidate elevator $e \in E$:
     - **Capacity filter/penalty:** Heavily penalizes elevators whose projected load (`onboard + assigned_waiting`) at `req.src` exceeds `capacity_passengers` or `capacity_kg`.
     - **Marginal Total-Time Simulation:** Simulates inserting `req.src` and `req.target` via `LOOK` into a lightweight fast kinematic + dynamic-door estimator of elevator $e$'s current queue, computing:
       - $\Delta T_{\text{new}} = \text{estimated\_dropoff\_time}(r_{\text{new}}) - t_{\text{call}}$
       - $\Delta T_{\text{existing}} = \sum_{r \in \text{existing}(e)} \bigl(\text{new\_dropoff}(r) - \text{old\_dropoff}(r)\bigr)$ (the delay imposed on existing passengers—including the **extra dynamic door open/board/close delay** caused by adding stops or passengers!)
     - **Destination-Dispatch Grouping Bonus:** Applies a small tie-breaker/cost reduction when `req.src` or `req.target` is already in `e.stop_queue` (avoiding an entire stop + door cycle = ~5–7 seconds saved for everyone!).
     - Selects $e^* = \arg\min_e \bigl(\Delta T_{\text{new}} + \alpha \cdot \Delta T_{\text{existing}} + \text{capacity\_penalty}(e)\bigr)$ with default $\alpha = 1.0$ `[Proposed Default]`.

---

### 6.6 Dynamic External Algorithm Loading (`loader.py`) `[User Decided]`

Allows loading any external `.py` file (from CLI `--allocator path/to/algo.py` or Web UI upload):
- **Discovery Rules:**
  1. Loads module in isolation via `importlib.util.spec_from_file_location`.
  2. Searches for a concrete subclass of `Allocator` (if multiple exist, checks module attribute `ALLOCATOR_CLASS` first, otherwise picks the unique concrete subclass defined in that file).
  3. **Function Fallback:** If no `Allocator` subclass is found, looks for a top-level function `allocate(request, building)` and automatically wraps it in a `FunctionAllocatorAdapter(Allocator)` using the filename as `name`.
- **Runtime Protection:**
  - Enforces `simulation.allocator_timeout_ms` (default `50 ms` per call `[Proposed Default]`). If exceeded or if an exception is raised, records a fault event and either aborts the benchmark with a clear error message in the UI (default in benchmark mode `[Proposed Default]`) or falls back if configured.
  - Validates returned `elevator_id` is in `[0, M-1]` and validates any `stop_queue_override`.
- **Trust Model Note:** External `.py` files execute in the local Python process (intended for classmates' / user-authored algorithms on the local machine); this will be clearly documented in the UI upload panel.

---

### 6.7 Scalable Stress-Test `RequestGenerator` (`request_generator.py`) (Ex3 Item 7)

To fulfill `[User Decided]` *"the simulation gets tougher benchmarks for more elevators"*:

#### Elevator-Count Scaling Formula
First estimate a single elevator's nominal round-trip time (RTT) under typical traffic:
$$\text{RTT}_{\text{est}} = 2 \cdot \frac{(F_{\max} - F_{\min}) \cdot h}{v_{\max}} + \text{accel\_overhead} + K_{\text{stops}} \cdot \bar{t}_{\text{stop}}$$
where $\bar{t}_{\text{stop}} = t_{\text{open}} + t_{\text{min\_dwell}} + t_{\text{close}}$ and $K_{\text{stops}} \approx \min(F_{\max} - F_{\min}, 4)$ `[Proposed Default]`.

Fleet handling capacity (passengers per second) scales linearly with elevator count $M$ and car passenger capacity $C_{\text{pax}}$:
$$\mu_{\text{fleet}} = \frac{M \cdot C_{\text{pax}}}{\text{RTT}_{\text{est}}}$$

Target arrival rate $\lambda_{\text{base}}$ is scaled by the selected `difficulty` load factor $\rho$:
- `light`: $\rho = 0.40$ (comfortable off-peak)
- `normal`: $\rho = 0.65$ (busy office day)
- `heavy`: $\rho = 0.85$ (sustained rush hour — exposes naive FCFS/Nearest queues)
- `extreme`: $\rho = 1.10$ with burst waves up to $1.40$ (true stress test — tests capacity overflow, door re-open cascades, and smart destination grouping)

$$\lambda_{\text{base}} = \rho \cdot \mu_{\text{fleet}} \quad \text{(passengers / second)}$$
(If `traffic.scale_with_elevators` is `false`, `M` is pinned to `1` for fixed-load testing.)

#### Supported Traffic Profiles
1. **`morning_up_peak`**: 85% `lobby_floor -> upper_floor`, 10% inter-floor, 5% down-to-lobby; bell-shaped intensity curve peaking in the middle third of `duration_s`.
2. **`evening_down_peak`**: 85% `upper_floor -> lobby_floor`, 10% inter-floor, 5% up-from-lobby; heavy lobby congestion + door re-opening stress.
3. **`lunch_two_way`**: 40% up from lobby, 40% down to lobby, 20% inter-floor.
4. **`interfloor_random`**: Uniformly distributed `src != target` across all floors (tests dynamic sweep reversals).
5. **`stress_wave`** *(Default Benchmark Profile `[Proposed Default]`)*: 3-phase composite benchmark across `duration_s`:
   - Phase A (`0%–35%`): Up-peak surge
   - Phase B (`35%–70%`): Two-way lunch burst with group arrivals (`group_arrival_probability`, `max_group_size`)
   - Phase C (`70%–100%`): Down-peak flush + simultaneous floor spikes (max stress on dynamic door closing & capacity)

#### Determinism & Serialization (`generator/io.py`)
- Uses an isolated `random.Random(config.simulation.random_seed)` instance.
- Generates requests via Non-Homogeneous Poisson Process (NHPP) thinning, drawing group sizes and passenger weights from the seeded RNG.
- Exports/imports standard JSON and CSV (`id,call_time,src,target,passenger_count,weight_kg`).

---

### 6.8 `SimulationEngine` (`engine.py`)

The orchestrator that drives the discrete-time simulation:
- **State:** `config`, `building`, `allocator`, `recorder`, `pending_requests` (sorted min-heap/queue by `call_time`), `current_time_s`, `tick_count`, `is_finished`.
- **Tick Execution Order (`step()`):**
  1. Release all `CallRequest`s with `call_time <= current_time_s` (including manually injected live kiosk calls).
  2. For each released request:
     - Take immutable `BuildingSnapshot` and `CallRequestSnapshot`.
     - Call `allocator.allocate(req_snap, building_snap)` and time execution against `allocator_timeout_ms`.
     - Assign `req.assigned_elevator_id`, set `req.state = WAITING`, record `CALL` event in `SimulationRecorder`, add to `building.waiting_by_floor` and `elevator.assign_call(req)`.
     - If `decision.stop_queue_override` is provided, validate and apply (or warn & fallback).
  3. Call optional `allocator.on_tick(building_snap)`.
  4. Step every `Elevator` by `dt_s`, collecting boarding/alighting/stop events and forwarding them to `SimulationRecorder` (which updates `Building.waiting_by_floor` and `CallRequest` states/timestamps).
  5. Advance `current_time_s += dt_s`, `tick_count += 1`.
  6. Check termination: `pending_requests` empty AND all requests `COMPLETED` (or `current_time_s >= last_call_time + drain_timeout_s`, marking remaining active requests `UNSERVED`).
- **Public Control Methods:**
  - `run_headless() -> BenchmarkResult`: Runs from `t=0` to completion as fast as CPU allows.
  - `inject_live_call(src: int, target: int, passenger_count: int = 1) -> CallRequest`: Immediately schedules a request at `current_time_s` and runs allocation synchronously so the 3D Kiosk UI gets `"Go to Elevator #k"` right away.
  - `reset(requests: list[CallRequest] | None = None) -> None`: Restores `t=0`, resets all elevators to `initial_floors`, clears recorder, and reloads requests.
  - `get_ui_frame() -> dict`: Compact serializable frame for WebSocket streaming.

---

### 6.9 `SimulationRecorder` & Item 10 Output Log Format (`recorder.py`) (Ex3 Item 10)

Requirement 10 states:
> *"The output of the simulator should be the same format as the time-based request list, just with an allocation, and a line for each stop (with elevator ID)."*

To satisfy this cleanly and make it both human-readable and machine-parseable `[Proposed Default]`:
- **Unified Chronological Log (`.csv` / `.log`):**
  Every event line shares a uniform schema so `CALL` lines preserve the exact request fields (`time, src, target`) + `elevator_id`, interleaved chronologically with `STOP` lines (`time, floor, elevator_id`):

```csv
event_type,time_s,request_id,src,target,passenger_count,elevator_id,stop_floor,boarded,alighted,dwell_s
CALL,0.45,1,0,11,1,2,,,,
CALL,1.20,2,0,9,2,2,,,,
STOP,1.95,,,,,2,0,3,0,4.20
CALL,3.10,3,7,0,1,0,,,,
STOP,14.80,,,,,2,9,0,2,2.00
STOP,18.90,,,,,2,11,0,1,2.00
```

- Additionally, `SimulationRecorder` computes and exports `BenchmarkResult` as JSON containing:
  - `algorithm_name`, `algorithm_version`, `config_hash`, `random_seed`
  - `total_requests`, `completed_requests`, `unserved_requests`
  - `avg_wait_time_s`, `p95_wait_time_s`, `max_wait_time_s`
  - `avg_ride_time_s`, `avg_total_time_s`, `p95_total_time_s`, `max_total_time_s`
  - `total_distance_m`, `total_stops`, `total_door_reopens`, `capacity_overflow_count`, `compute_time_ms`

---

## 7. 3D Web UI, Controls & Server Protocol Specification (Ex3 Item 8)

### 7.1 Visual 3D Scene (Three.js)
- **Building & Shafts:** Auto-scaled cutaway 3D shaft structure centered at `(0, total_height/2, 0)` for any `(min_floor..max_floor, num_elevators)`. Floor slabs are semi-transparent planes with crisp floor-number labels (`-2..14`) on the left column and a subtle lobby highlight on `lobby_floor`.
- **Elevators & Doors:** Each shaft renders a glass-fronted cabin moving smoothly at `elevator.position_m`:
  - Dual sliding door panels animated continuously from `door_open_ratio` (`0.0` closed .. `1.0` open).
  - Status accent color/emissive trim: Idle (slate), Moving (cyan/blue), Boarding (green), Obstructed/Re-opening (amber/orange pulse), Full Capacity (red border).
  - Floating overhead sprite/badge showing `E#id`, `pax/cap`, and direction arrow.
- **Passengers (Color-Coded to Assigned Elevator):**
  - Distinct color palette per elevator ID (`E0`, `E1`, `E2`, ...).
  - Passengers waiting on a floor stand in a neat queue outside their assigned shaft; during `BOARDING` they animate smoothly into the cabin; upon alighting at `target`, they step out and fade/walk away.
- **Camera & Reset Controls `[User Decided]`:**
  - `OrbitControls` with full 3D orbit (left-drag), pan (right-drag), and zoom (scroll wheel), plus optional `WASD`/`Arrow` keyboard pan.
  - **Reset Camera** button (snaps smoothly back to optimal framed 3/4 building view based on building height & width).
  - **Quick View Presets:** *Overview*, *Lobby View*, and *Follow Elevator #k*.
  - **Reset Simulation** button (`[User Decided]`) that resets `t=0` with the active request stream and config.

### 7.2 Control Panels & Interactive Features
1. **Top Toolbar:** Play / Pause, Step `+1s`, Speed selector (`0.5x`, `1x`, `2x`, `5x`, `10x`, `50x`), **Reset Sim**, **Reset Camera**, current sim clock (`t = 42.5s`), and active allocator badge.
2. **Interactive Destination Dispatch Kiosk:**
   - Select `From Floor` and `To Floor` (plus group size `1–4`) and click **Request Elevator**.
   - Immediately calls the server, displays a prominent kiosk banner: **"Assigned: Go to Elevator #2"** (matching the assigned elevator's color), and spawns the passenger in 3D on that floor.
3. **Config & Stress Generator Drawer:**
   - Edit or upload `SimulationConfig` JSON (change elevator count, floors, door timings, traffic profile, difficulty, seed) and click **Generate & Load**.
4. **Algorithm Loader & Benchmark Scoreboard:**
   - Dropdown of built-in allocators (`SmartDestinationDispatch`, `SCANLook`, `NearestElevator`, `FCFS`) + **Upload `.py` Algorithm** button.
   - **Run Instant Benchmark (All / Selected)** button: executes headless runs on the exact same request list and populates a comparison scoreboard sorted by **Mean Total Time** (primary PDF objective), showing Mean Wait, P95 Wait, Max Wait, Total Distance, Door Re-opens, and Capacity Overflows.
5. **Live HUD & Export:**
   - Live rolling charts/counters (`Avg Total Time`, `Avg Wait Time`, `Completed / Total`, `Active Waiting`) and **Download Item 10 Log (CSV)** + **Download Config/Requests (JSON)**.

### 7.3 FastAPI REST & WebSocket Contract

#### REST Endpoints
- `GET /api/config` / `POST /api/config` — Read or update active `SimulationConfig` (validates JSON and reinitializes engine).
- `POST /api/generate` — Generates and loads a new request stream from active `SimulationConfig`; returns summary stats & preview.
- `POST /api/requests/upload` — Upload an existing request list (CSV/JSON) for reproducible playback.
- `GET /api/allocators` — Lists built-in + uploaded allocators.
- `POST /api/allocators/upload` — Accepts `.py` file, runs `AlgorithmLoader` validation, registers allocator if valid, or returns structured line/traceback error (`400`).
- `POST /api/allocators/select` — Switches active allocator for live simulation and resets sim to `t=0`.
- `POST /api/benchmark` — Runs headless simulation(s) for one or multiple selected allocators on the current config & request stream; returns `list[BenchmarkResult]`.
- `GET /api/export/log` — Streams Item 10 CSV log from the latest/current run.

#### WebSocket (`/ws/sim`)
- **Server -> Client (`frame` at ~20–30 Hz while playing, or on reset/kiosk):**
  - `t`, `is_playing`, `speed`, `is_finished`, `active_allocator`
  - `elevators`: `[{id, position_m, velocity_mps, direction, state, door_open_ratio, door_obstructed, passenger_count, capacity_passengers, stop_queue}]`
  - `waiting_requests`: `[{id, src, target, passenger_count, assigned_elevator_id, call_time}]`
  - `recent_events`: `[{type, text, elevator_id, t}]`
  - `metrics`: `{completed, total, avg_wait_s, avg_total_s, max_wait_s, door_reopens, overflows}`
- **Client -> Server Commands:**
  - `{"cmd": "play"}` / `{"cmd": "pause"}` / `{"cmd": "set_speed", "speed": 5.0}` / `{"cmd": "reset"}`
  - `{"cmd": "kiosk_call", "src": 0, "target": 12, "passenger_count": 1}` -> Server responds with `{"type": "kiosk_assignment", "request_id": ..., "assigned_elevator_id": 2}` and immediately pushes updated frame.

---

## 8. ESP32 Hardware Integration Seam (Phase 2 — Ex3 Items 3 & 11)

Because `SimulationEngine` only talks to the `Allocator` ABC using immutable snapshots (`CallRequestSnapshot`, `BuildingSnapshot`), Phase 2 requires **zero changes** to `core/`, `generator/`, or `frontend/`.

We define `ESP32Allocator(Allocator)` in `src/elevator_sim/allocators/esp32_adapter.py`:
- **Transport Options:** WiFi (`HTTP POST /allocate` or persistent WebSocket) or BLE UART (`bleak` Nordic UART Service `[Proposed Default for Phase 2]`).
- **Wire Payload (PC Simulator -> ESP32):**
  ```json
  {
    "request": {"id": 42, "call_time": 18.5, "src": 0, "target": 11, "passenger_count": 1},
    "building": {
      "current_time_s": 18.5,
      "min_floor": 0,
      "max_floor": 14,
      "elevators": [
        {"id": 0, "floor": 3.2, "direction": 1, "state": "CRUISING", "load": 4, "cap": 10, "stops": [7, 10]}
      ]
    }
  }
  ```
- **Wire Response (ESP32 -> PC Simulator):**
  ```json
  {"elevator_id": 1, "stop_queue_override": null}
  ```
- **Resilience Policy:** Configurable network timeout (e.g., `250 ms` for WiFi/BLE) with automatic fallback to `SmartDestinationDispatchAllocator` if the microcontroller disconnects, logging hardware latency alongside allocation decisions.

---

## 9. Testing & Verification Strategy (Ex3 Item 9)

All core tests run headlessly via `pytest` without starting the web server:

1. **Kinematics & Physics Unit Tests (`tests/unit/test_elevator_physics.py`)**
   - Exact trapezoidal distance/time arrival at target floor without overshoot.
   - Braking-distance commit rule: adding a stop closer than $v^2/(2a)$ defers it to the return sweep instead of teleporting or exceeding deceleration.
2. **Dynamic Door Physics Tests (`tests/unit/test_door_physics.py`)**
   - Dwell time scales with alighting + boarding passenger count above `min_dwell_s`.
   - `DOORS_CLOSING` duration scales with `close_extra_per_person_s` when crowd boarded.
   - Late arrival during `DOORS_CLOSING` triggers `door_obstructed`, re-opens proportionally, boards passenger, and increments `total_door_reopens`.
   - `max_door_reopens` cap prevents infinite door-hold starvation.
3. **Capacity & Overflow Tests (`tests/unit/test_capacity.py`)**
   - Elevator refuses boarding beyond `capacity_passengers` or `capacity_kg`, leaves overflow passengers waiting at `src`, re-queues `src` for a subsequent visit, and eventually serves everyone.
4. **Allocator & Override Guardrail Tests (`tests/unit/test_allocators.py`)**
   - Default LOOK insertion orders stops cleanly without redundant reversals.
   - Valid `stop_queue_override` is honored; invalid overrides (dropping an onboard passenger's target, missing an assigned pickup, out-of-bounds floor, violating braking distance) safely fall back to LOOK and emit a warning.
   - `AlgorithmLoader` loads both `Allocator` subclasses and standalone `allocate(req, bldg)` functions, and cleanly rejects syntax errors / bad return IDs / slow timeouts.
5. **Scalable Stress-Generator Tests (`tests/unit/test_generator.py`)**
   - Determinism: identical `SimulationConfig` + `random_seed` produces byte-identical call streams.
   - Scaling monotonicity: increasing `elevators.count` from `2 -> 4 -> 8` with `scale_with_elevators=True` increases generated passenger count proportionally.
   - Valid bounds: `min_floor <= src, target <= max_floor` and `src != target` for every generated call.
6. **End-to-End Integration & Invariant Tests (`tests/integration/test_simulation_e2e.py`)**
   - Zero-stranded-passenger invariant across all 5 traffic profiles and all built-in allocators.
   - Item 10 CSV log parser validates every `CALL` has an allocation and every boarding/alighting matches a `STOP` line for the same `elevator_id`.
   - **Benchmark Dominance Check:** On `stress_wave` (`heavy` difficulty, 4 elevators), `SmartDestinationDispatchAllocator` achieves strictly lower mean Total Service Time $T$ than `FCFSAllocator` and `NearestElevatorAllocator`.
7. **Web API & WebSocket Smoke Tests (`tests/integration/test_web_api.py`)**
   - FastAPI `TestClient` tests `/api/config`, `/api/generate`, `/api/allocators/upload`, `/api/benchmark`, `/api/export/log`, and `/ws/sim` `kiosk_call` + `reset` round-trip.

---

## 10. Summary of Decisions & Proposed Defaults

### Explicitly Decided by User (`[User Decided]`)
- Python backend/core (`elevator_sim`).
- Single building with multiple configurable elevators.
- Destination Dispatch flow (passenger enters target floor, gets assigned elevator ID).
- Dynamic door timing: doors take longer to dwell/close and re-open when more passengers board or arrive.
- Allocator Option 2: Default `LOOK`/`SCAN` stop management with optional `stop_queue_override`.
- Pluggable external `.py` algorithm loading + comparative benchmarking.
- Stress-test traffic generator that scales difficulty up with more elevators.
- Web-based 3D UI with free-moving 3D camera + Reset button.

### Proposed Defaults (`[Proposed Default]` — Confirm or Override)
1. **Tech stack:** FastAPI + WebSockets + Three.js (`OrbitControls`) + Pydantic v2 + `pytest`.
2. **Physics timestep:** Fixed `dt_s = 0.05`s (20 Hz).
3. **Door constants:** `open_time_s = 1.5`, `close_time_s = 1.8`, `min_dwell_s = 2.0`, `boarding_time_per_person_s = 0.8`, `alighting_time_per_person_s = 0.6`, `close_extra_per_person_s = 0.25`, `max_door_reopens = 5`.
4. **External `.py` plugin contract:** Supports either an `Allocator` subclass OR a single `allocate(request, building)` function; `allocator_timeout_ms = 50.0`.
5. **Item 10 log format:** Unified chronological CSV with `event_type` (`CALL` / `STOP`), preserving `time_s, src, target, elevator_id` on `CALL` lines and `time_s, elevator_id, stop_floor, boarded, alighted, dwell_s` on `STOP` lines.
6. **Traffic scaling default:** `stress_wave` (`heavy`, 300s) scaled linearly by fleet throughput `(M * capacity) / RTT_est`.
7. **Directional LOOK & counter-direction calls:** `assign_call` schedules both `src` and `target` in the matching directional sweep (`insert_call_default_look`), and `BOARDING` only boards passengers matching the elevator's departure direction (counter-direction calls wait for the return sweep rather than riding the wrong way first).
8. **`on_tick()` scope:** Observation-only (`-> None`) in Phase 1 (for rolling traffic-pattern analytics); proactive empty-car parking moves are deferred out of Phase 1.
