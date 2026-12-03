# System Architecture, High-Level & Low-Level Design (Ex3 Items 2–4, 6, 8, 10, 11)

> **Submitters / Team Members:**
> - **Einav Shlomov** — GitHub: `EinavSlomov` (`anav12sh@gmail.com`)
> - **Ohad Ben Nun** — GitHub: `ohad-BN` (`ohadbennun25@gmail.com`)

This document details the implemented architecture of the **Smart Elevator Destination Dispatch Simulator** across Python simulation core, stress generation, pluggable/hardware allocators (`OptimalDDAllocator`), FastAPI WebSocket bridge, interactive Three.js 3D UI, and ESP32 C++17 firmware.

---

## 1. Optimization Problem Formulation (Ex3 Item 2)

Given a discrete-time building with elevator fleet $E = \{0, \dots, M - 1\}$, floor bounds $[F_{\min}, F_{\max}]$, lobby $F_{\text{lobby}}$, and incoming Destination Dispatch request stream $\mathcal{R} = \{r_1, \dots, r_N\}$ where $r_i = (t_{\text{call}, i}, s_i, d_i, p_i, w_i)$:

- **Wait Time:** $W_i = t_{\text{board}, i} - t_{\text{call}, i}$
- **Ride Time:** $R_i = t_{\text{alight}, i} - t_{\text{board}, i}$
- **Total Service Time (Primary Objective):**
  $$T_i = W_i + R_i = t_{\text{alight}, i} - t_{\text{call}, i}$$
- **Objective Function:** Choose elevator assignments $a(r_i) \in E$ minimizing mean Total Service Time across requests (with optional onboard passenger-weighted scaling in the C++17 ESP32 heuristic):
  $$\min \frac{1}{N} \sum_{i=1}^{N} T_i$$
  subject to:
  1. **Immediate Kiosk Commitment:** Upon assignment at $t_{\text{call}, i}$, passenger $r_i$ boards only elevator $a(r_i)$ (`Option 2` stop-queue re-ordering is permitted within physics bounds via validated `stop_queue_override`).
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

## 3. Low-Level Design (LLD UML Class Diagram — Ex3 Item 4)

```mermaid
classDiagram
    class SimulationConfig {
        +String schema_version
        +BuildingConfig building
        +ElevatorsConfig elevators
        +DoorsConfig doors
        +SimulationSettings simulation
        +TrafficConfig traffic
        +from_json_file(path) SimulationConfig
        +to_json_file(path) None
        +config_hash() String
    }

    class CallRequest {
        +int id
        +float call_time
        +int src
        +int target
        +int passenger_count
        +float weight_kg
        +int? assigned_elevator_id
        +CallState state
        +to_snapshot() CallRequestSnapshot
    }

    class Elevator {
        +int id
        +float position_m
        +float velocity_mps
        +Direction direction
        +ElevatorState state
        +float door_open_ratio
        +List~int~ stop_queue
        +List~CallRequest~ onboard
        +List~CallRequest~ assigned_waiting
        +braking_distance_m() float
        +can_stop_at_floor(floor) bool
        +step(dt, current_time, doors_cfg) List
        +to_snapshot() ElevatorSnapshot
    }

    class Building {
        +int min_floor
        +int max_floor
        +int lobby_floor
        +float floor_height_m
        +List~Elevator~ elevators
        +Map waiting_by_floor
        +validate_request(req) None
        +to_snapshot(current_time_s) BuildingSnapshot
    }

    class SimulationRecorder {
        +List~CallEvent~ call_events
        +List~StopEvent~ stop_events
        +List~String~ warnings
        +to_item10_csv_string() String
        +build_result(...) BenchmarkResult
    }

    class SimulationEngine {
        +SimulationConfig config
        +AllocatorProtocol allocator
        +Building building
        +SimulationRecorder recorder
        +float current_time_s
        +step() None
        +run_headless() BenchmarkResult
        +inject_live_call(source_floor, target_floor, passenger_count=1, weight_kg=None) CallRequest
        +get_ui_frame(...) Map
        +reset(requests) None
    }

    class Allocator {
        <<abstract>>
        +String name
        +String version
        +on_simulation_start(config) None
        +allocate(request, building)* AllocationDecision | int
        +on_tick(building) None
    }

    class SmartDestinationDispatchAllocator {
        +float alpha
        +float grouping_bonus_s
        +float overload_penalty_s
        +score_elevators(request, building) Map
        +allocate(request, building) AllocationDecision
    }

    class ProtectedAllocator {
        +float _configured_timeout_ms
        +float _effective_timeout_ms
        +bool abort_on_error
        +allocate(request, building) AllocationDecision
    }

    class ESP32Allocator {
        +ESP32HardwareConfig hardware_config
        +HardwareTelemetry telemetry
        +allocate(request, building) AllocationDecision
        +health_check() Map
        +get_telemetry() Map
        +close() None
    }

    class RequestGenerator {
        +SimulationConfig config
        +FleetScalingMetrics scaling_metrics
        +generate(seed) List~CallRequest~
        +summary() Map
    }

    SimulationEngine *-- Building
    SimulationEngine *-- SimulationRecorder
    SimulationEngine o-- Allocator : "passes frozen snapshots"
    SimulationEngine ..> SimulationConfig
    Building "1" *-- "1..*" Elevator
    Building "1" o-- "*" CallRequest
    RequestGenerator ..> CallRequest
    Allocator <|-- SmartDestinationDispatchAllocator
    Allocator <|-- FCFSAllocator
    Allocator <|-- NearestElevatorAllocator
    Allocator <|-- SCANLookAllocator
    Allocator <|-- ProtectedAllocator
    Allocator <|-- ESP32Allocator
    ESP32Allocator *-- SmartDestinationDispatchAllocator : "fallback_allocator"
```

---

## 4. Runtime Sequence Diagrams

### 4.1 Discrete-Time Dispatch, Braking Commit & Door Obstruction Loop

```mermaid
sequenceDiagram
    participant E as SimulationEngine
    participant A as Allocator
    participant B as Building
    participant C as Elevator

    E->>E: Pop pending calls with call_time <= current_time_s
    E->>A: allocate(CallRequestSnapshot, BuildingSnapshot)
    A-->>E: AllocationDecision(elevator_id, stop_queue_override)
    E->>E: validate_stop_queue_override (braking, targets, direction)
    E->>B: add_waiting_request(req)
    E->>C: assign_call(req) and merge LOOK stops
    E->>C: step(dt, current_time, doors_cfg)
    alt Late caller arrives during DOORS_CLOSING
        C->>C: Re-open door if reopen_count < max_door_reopens
    end
    C-->>E: Boarded / Alighted / StopEvent + DOOR_REOPEN metrics
```

### 4.2 Interactive 3D Kiosk + ESP32 WiFi/BLE HIL + Circuit-Breaker Sequence

```mermaid
sequenceDiagram
    participant UI as Browser (Three.js + Kiosk)
    participant API as FastAPI Session
    participant ESP as ESP32Allocator
    participant MCU as ESP32 Hardware (WiFi / BLE)
    participant SDD as SmartDD Fallback

    UI->>API: WS {"cmd":"kiosk_call","src":0,"target":10}
    API->>ESP: asyncio.to_thread(engine.inject_live_call)
    alt Circuit closed
        ESP->>MCU: Compact JSON (< 4096 B, timeout 250 ms)
        alt Valid JSON response within timeout
            MCU-->>ESP: {"req_id":112,"elevator_id":0,"algo":"esp32_smart_dd"}
            ESP->>ESP: Record hardware_hit + RTT ms
        else Timeout / Disconnect / Bad JSON
            ESP->>SDD: allocate(req, bldg)
            ESP->>ESP: Increment fallback_count (open breaker at threshold=5)
        end
    else Circuit open within cooldown
        ESP->>SDD: Direct fast fallback (skip dead transport)
    end
    ESP-->>API: CallRequest assigned_elevator_id
    API-->>UI: WS kiosk_assignment + frame (with hardware_telemetry)
```

---

## 5. Wire Contract & Item 10 Log Specification (Ex3 Items 10 & 11)

- **Compact ESP32 Request JSON (`v = "1.0"`, cap `4096 B`):**
  - `"req"`: `{"id", "t", "src", "tgt", "pax", "wt"}`
  - `"bldg"`: `{"t", "min_f", "max_f", "fh", "elevs": [{"id", "fl", "dir", "st", "pax", "cap", "wt", "cap_w", "stops"}]}` (stops capped at `8` per elevator).
- **ESP32 Response JSON:** `{"req_id", "elevator_id", "stop_queue_override": null | [int...], "algo", "device_us"}`.
- **BLE NUS UUIDs:** Service `6E400001-B5A3-F393-E0A9-E50E24DCCA9E`, RX `6E400002-...`, TX `6E400003-...` (`180`-byte chunked `\n`-delimited NDJSON).
- **Item 10 Chronological CSV (`SimulationRecorder.to_item10_csv_string()`):**
  - Header: `event_type,time_s,request_id,src,target,passenger_count,elevator_id,stop_floor,boarded,alighted,dwell_s`
  - Strictly chronological interleaving of `CALL` rows (preserving request fields + `elevator_id`) and `STOP` rows (`elevator_id, stop_floor, boarded, alighted, dwell_s`), normalized to UTF-8 `\n`.
