# System Architecture and Problem Definition

Covers Ex3 Items 2, 3, 10 and 11: the optimization problem, the high-level design, the output log and the ESP32 message format. Class, sequence and state diagrams are in [DIAGRAMS.md](DIAGRAMS.md); the algorithms are explained in [ALGORITHMS.md](ALGORITHMS.md).

## 1. Optimization Problem Formulation (Ex3 Item 2)

Given a discrete-time building with elevator fleet $E = \{0, \dots, M - 1\}$, floor bounds $[F_{\min}, F_{\max}]$, lobby $F_{\text{lobby}}$, and incoming Destination Dispatch request stream $\mathcal{R} = \{r_1, \dots, r_N\}$ where $r_i = (t_{\text{call}, i}, s_i, d_i, p_i, w_i)$:

- **Wait Time:** $W_i = t_{\text{board}, i} - t_{\text{call}, i}$
- **Ride Time:** $R_i = t_{\text{alight}, i} - t_{\text{board}, i}$
- **Total Service Time (Primary Objective):**
  $$T_i = W_i + R_i = t_{\text{alight}, i} - t_{\text{call}, i}$$
- **Objective Function:** Choose elevator assignments $a(r_i) \in E$ minimizing the mean Total Service Time across all requests:
  $$\min \frac{1}{N} \sum_{i=1}^{N} T_i$$
  subject to:
  1. **Immediate Kiosk Commitment:** Upon assignment at $t_{\text{call}, i}$, passenger $r_i$ boards only elevator $a(r_i)$ (an algorithm may also reorder the stops of the chosen car through a validated `stop_queue_override`).
  2. **Capacity Conservation:** Simultaneous onboard load satisfies $\sum \text{pax} \le \text{capacity\_passengers}$ and $\sum \text{wt} \le \text{capacity\_kg}$; overflowed callers remain queued at $s_i$ and re-trigger a stop visit.
  3. **Kinematic Braking Commit Rule:** A moving car at speed $v$ and deceleration $a$ cannot insert a stop closer than $d_{\text{brake}} = \frac{v^2}{2a}$.
  4. **Dynamic Passenger Door Model:** Total stop door cycle scales with boarding ($k_b$) and alighting ($k_a$) count:
     $$t_{\text{door}} = t_{\text{open}} + \max(t_{\text{min}}, k_a t_{\text{alight}} + k_b t_{\text{board}}) + t_{\text{close}} + k_b t_{\text{extra}}$$
     with late arrivals during `DOORS_CLOSING` re-opening doors up to `max_door_reopens`.

---

## 2. High-Level Design (HLD — Ex3 Item 3)

Strict **downward-only** package dependencies are enforced by AST unit guards in [test_presets_and_boundaries.py](../tests/unit/test_presets_and_boundaries.py): `core/`, `generator/`, and `allocators/` stay 100% pure Python with zero web, socket, HTTP, BLE, or serial imports.

```mermaid
flowchart TB
    subgraph UI["Frontend Web Client (Three.js v0.170.0)"]
        Kiosk["kiosk.js (Hall Dispatch)"]
        Scene["scene3d.js (3D Cutaway)"]
        Board["scoreboard.js (Metrics & ESP32 Card)"]
        Main["main.js (WS State Loop)"]
    end

    subgraph Web["FastAPI Bridge (src/elevator_sim/web)"]
        App["app.py (REST + /ws/sim)"]
        Sess["session.py (SimulationSession + Async Offload)"]
        Schemas["schemas.py (Strict Pydantic DTOs)"]
    end

    subgraph CLI["Headless CLI (cli.py)"]
        CLIRun["elevator-sim Runner"]
    end

    subgraph HW["Hardware Layer (src/elevator_sim/hardware)"]
        ESPAlloc["esp32_allocator.py (Circuit Breaker + Fallback)"]
        Wire["wire.py (4096 B JSON Codec)"]
        Wifi["transports.py (WifiHttpTransport)"]
        Ble["ble_transport.py (BleUartTransport + Worker Loop)"]
    end

    subgraph Alloc["Allocator Subsystem (src/elevator_sim/allocators)"]
        Base["base.py (Allocator ABC + Idle Parking Hook)"]
        Opt["optimal_dd.py (OptimalDDAllocator)"]
        Smart["smart_dd.py (SmartDestinationDispatchAllocator)"]
        Ref["baselines.py (FCFS / Nearest / SCANLook)"]
        Loader["loader.py (AlgorithmLoader + ProtectedAllocator)"]
    end

    subgraph Gen["Stress Generator (src/elevator_sim/generator)"]
        NHPP["request_generator.py (NHPP Lewis-Shedler)"]
        Scale["scaling.py (FleetScalingMetrics)"]
        IO["io.py (CSV / JSON I/O)"]
    end

    subgraph Core["Pure Simulation Core (src/elevator_sim/core)"]
        Engine["engine.py (SimulationEngine)"]
        Bldg["building.py (Building)"]
        Elev["elevator.py (Elevator Kinematics & Doors)"]
        Rec["recorder.py (SimulationRecorder & Item 10 CSV)"]
        Cfg["config.py (SimulationConfig JSON)"]
        Models["models.py (Frozen Snapshots & DTOs)"]
    end

    subgraph FW["ESP32 Firmware (firmware/esp32_allocator)"]
        MainCpp["main.cpp (WiFi HTTP + BLE NUS)"]
        LogicCpp["allocator_logic.cpp (Zero-Heap OptimalDD Port)"]
    end

    UI -->|REST + WebSocket| App
    App --> Sess
    Sess --> Engine
    Sess --> Loader
    Sess --> ESPAlloc
    Sess --> NHPP
    CLIRun --> Engine
    CLIRun --> NHPP
    CLIRun --> Loader
    CLIRun --> ESPAlloc
    ESPAlloc --> Base
    ESPAlloc --> Smart
    ESPAlloc --> Wire
    ESPAlloc --> Wifi
    ESPAlloc --> Ble
    Wifi -->|"HTTP POST /allocate"| MainCpp
    Ble -->|"BLE NUS NDJSON"| MainCpp
    MainCpp --> LogicCpp
    Alloc --> Core
    Gen --> Core
    Engine --> Bldg
    Bldg --> Elev
    Engine --> Rec
```

---

## 3. Output Log and ESP32 Message Format (Ex3 Items 10 & 11)

- **Compact ESP32 Request JSON (`v = "1.0"`, cap `4096 B`):**
  - `"req"`: `{"id", "t", "src", "tgt", "pax", "wt"}`
  - `"bldg"`: `{"t", "min_f", "max_f", "fh", "elevs": [{"id", "fl", "dir", "st", "pax", "cap", "wt", "cap_w", "stops", "vel", "max_w"}]}` (stops capped at `8` per elevator).
- **ESP32 Response JSON:** `{"req_id", "elevator_id", "stop_queue_override": null | [int...], "algo", "device_us"}`.
- **BLE NUS UUIDs:** Service `6E400001-B5A3-F393-E0A9-E50E24DCCA9E`, RX `6E400002-...`, TX `6E400003-...` (`180`-byte chunked `\n`-delimited NDJSON).
- **Item 10 Chronological CSV (`SimulationRecorder.to_item10_csv_string()`):**
  - Header: `event_type,time_s,request_id,src,target,passenger_count,elevator_id,stop_floor,boarded,alighted,dwell_s`
  - Strictly chronological interleaving of `CALL` rows (preserving request fields + `elevator_id`) and `STOP` rows (`elevator_id, stop_floor, boarded, alighted, dwell_s`), normalized to UTF-8 `\n`.
