# Class and Sequence Diagrams

Low-level design of the simulator (Ex3 Item 4). The component-level view and the problem definition are in [ARCHITECTURE.md](ARCHITECTURE.md). Class, attribute and method names match the source code.

- [1. Class diagram: simulation core](#1-class-diagram-simulation-core)
- [2. Class diagram: allocation algorithms](#2-class-diagram-allocation-algorithms)
- [3. Sequence: one simulation tick](#3-sequence-one-simulation-tick)
- [4. Sequence: live call from the 3D interface](#4-sequence-live-call-from-the-3d-interface)
- [5. Sequence: allocation on the ESP32, with fallback](#5-sequence-allocation-on-the-esp32-with-fallback)
- [6. State diagram: elevator](#6-state-diagram-elevator)

## 1. Class diagram: simulation core

Source: [src/elevator_sim/core/](../src/elevator_sim/core/__init__.py) and [src/elevator_sim/generator/](../src/elevator_sim/generator/__init__.py).

```mermaid
classDiagram
    direction TB

    class SimulationConfig {
        +BuildingConfig building
        +ElevatorsConfig elevators
        +DoorsConfig doors
        +SimulationSettings simulation
        +TrafficConfig traffic
        +from_json_file(path)$ SimulationConfig
        +to_json_file(path) None
        +config_hash() str
    }

    class RequestGenerator {
        +SimulationConfig config
        +FleetScalingMetrics scaling_metrics
        +generate(seed) list~CallRequest~
        +summary(seed) dict
    }

    class SimulationEngine {
        +SimulationConfig config
        +AllocatorProtocol allocator
        +Building building
        +SimulationRecorder recorder
        +float current_time_s
        +bool is_finished
        +reset(requests) None
        +step() None
        +run_headless() BenchmarkResult
        +inject_live_call(...) CallRequest
        +get_ui_frame(is_playing, speed) dict
    }

    class Building {
        +list~Elevator~ elevators
        +dict waiting_by_floor
        +validate_request(req) None
        +add_waiting_request(req) None
        +remove_waiting_request(req) None
        +to_snapshot(current_time_s) BuildingSnapshot
    }

    class Elevator {
        +int id
        +float position_m
        +float velocity_mps
        +Direction direction
        +ElevatorState state
        +list~int~ stop_queue
        +list~CallRequest~ onboard
        +list~CallRequest~ assigned_waiting
        +assign_call(request, use_default_look) None
        +set_stop_queue(new_queue) None
        +set_parking_target(floor) None
        +can_stop_at_floor(floor) bool
        +braking_distance_m() float
        +can_fit(request) bool
        +step(dt, current_time, doors_cfg) list
        +to_snapshot() ElevatorSnapshot
    }

    class CallRequest {
        +int id
        +float call_time
        +int src
        +int target
        +int passenger_count
        +float weight_kg
        +int assigned_elevator_id
        +CallState state
        +wait_time float
        +ride_time float
        +total_time float
        +to_snapshot() CallRequestSnapshot
    }

    class SimulationRecorder {
        +list~CallEvent~ call_events
        +list~StopEvent~ stop_events
        +record_call_event(event) None
        +record_stop_event(event) None
        +build_result(...) BenchmarkResult
        +to_item10_csv_string() str
        +export_item10_csv(path) None
    }

    class BenchmarkResult {
        +float avg_wait_time_s
        +float avg_ride_time_s
        +float avg_total_time_s
        +float p95_wait_time_s
        +int unserved_requests
        +int capacity_overflow_count
        +to_dict() dict
    }

    SimulationEngine *-- Building
    SimulationEngine *-- SimulationRecorder
    SimulationEngine o-- AllocatorProtocol
    SimulationEngine ..> SimulationConfig
    Building "1" *-- "1..*" Elevator
    Building "1" o-- "0..*" CallRequest : waiting
    Elevator "1" o-- "0..*" CallRequest : onboard
    SimulationRecorder ..> BenchmarkResult : creates
    RequestGenerator ..> CallRequest : creates
    RequestGenerator ..> SimulationConfig
```

## 2. Class diagram: allocation algorithms

Source: [src/elevator_sim/allocators/](../src/elevator_sim/allocators/__init__.py) and [src/elevator_sim/hardware/](../src/elevator_sim/hardware/__init__.py). This is a **Strategy** pattern: the engine knows only `AllocatorProtocol`, so an algorithm can be replaced without touching the simulation. `ProtectedAllocator` is a **Decorator** and `FunctionAllocatorAdapter` an **Adapter**.

```mermaid
classDiagram
    direction TB

    class AllocatorProtocol {
        <<interface>>
        +allocate(request, building) AllocationDecision
        +on_simulation_start(config) None
        +on_tick(building) None
    }

    class Allocator {
        <<abstract>>
        +str name
        +str version
        +allocate(request, building)* AllocationDecision
        +on_simulation_start(config) None
        +on_tick(building) None
        +get_idle_parking_targets(building) dict
    }

    class AllocationDecision {
        +int elevator_id
        +tuple stop_queue_override
        +Mapping metadata
    }

    class FCFSAllocator
    class NearestElevatorAllocator
    class SCANLookAllocator

    class SmartDestinationDispatchAllocator {
        +float alpha
        +float grouping_bonus_s
        +float overload_penalty_s
        +score_elevators(request, building) dict
    }

    class OptimalDDAllocator {
        +float starvation_grace_s
        +float pax_weight_scale
        +float idle_park_delay_s
        +get_idle_parking_targets(building) dict
    }

    class ProtectedAllocator {
        +allocate(request, building) AllocationDecision
    }

    class FunctionAllocatorAdapter {
        +allocate(request, building) AllocationDecision
    }

    class AlgorithmLoader {
        +load_from_file(path, ...)$ Allocator
    }

    class ESP32Allocator {
        +HardwareTelemetry telemetry
        +health_check() dict
        +get_telemetry() dict
        +close() None
    }

    class HardwareTransport {
        <<interface>>
        +connect() None
        +request_allocation(payload_bytes, timeout_s) bytes
        +health_check(timeout_s) dict
        +close() None
    }

    class WifiHttpTransport
    class BleUartTransport

    AllocatorProtocol <|.. Allocator
    Allocator ..> AllocationDecision : returns
    Allocator <|-- FCFSAllocator
    Allocator <|-- NearestElevatorAllocator
    Allocator <|-- SCANLookAllocator
    Allocator <|-- SmartDestinationDispatchAllocator
    SmartDestinationDispatchAllocator <|-- OptimalDDAllocator
    Allocator <|-- ProtectedAllocator
    Allocator <|-- FunctionAllocatorAdapter
    Allocator <|-- ESP32Allocator
    ProtectedAllocator o-- Allocator : wraps
    AlgorithmLoader ..> ProtectedAllocator : creates
    AlgorithmLoader ..> FunctionAllocatorAdapter : creates
    ESP32Allocator *-- HardwareTransport
    ESP32Allocator o-- SmartDestinationDispatchAllocator : fallback
    HardwareTransport <|.. WifiHttpTransport
    HardwareTransport <|.. BleUartTransport
```

## 3. Sequence: one simulation tick

```mermaid
sequenceDiagram
    participant E as SimulationEngine
    participant B as Building
    participant A as Allocator
    participant C as Elevator
    participant R as SimulationRecorder

    loop every call with call_time <= now
        E->>B: validate_request(req)
        E->>B: to_snapshot(now)
        B-->>E: BuildingSnapshot (immutable)
        E->>A: allocate(request, building)
        A-->>E: elevator id or AllocationDecision
        E->>B: add_waiting_request(req)
        E->>R: record_call_event(CALL)
        alt valid stop_queue_override
            E->>C: set_stop_queue(override)
            E->>C: assign_call(req, use_default_look=False)
        else no override, or override rejected
            E->>C: assign_call(req, use_default_look=True)
        end
    end

    opt allocator parks idle cars
        E->>A: on_tick(snapshot)
        E->>A: get_idle_parking_targets(snapshot)
        A-->>E: target floor per idle car
        E->>C: set_parking_target(floor)
    end

    loop every elevator
        E->>C: step(dt, now, doors)
        C-->>E: BOARD, ALIGHT and STOP events
        E->>R: record events
    end
    E->>E: now += dt, check completion or drain timeout
```

## 4. Sequence: live call from the 3D interface

```mermaid
sequenceDiagram
    actor U as Passenger
    participant UI as Browser (kiosk.js)
    participant API as FastAPI (/ws/sim)
    participant S as SimulationSession
    participant E as SimulationEngine
    participant A as Allocator

    U->>UI: choose from, to and passengers
    UI->>API: kiosk_call message
    API->>S: handle_kiosk_call(...)
    S->>E: inject_live_call(...)
    E->>A: allocate(request, building)
    A-->>E: chosen elevator
    E-->>S: CallRequest with assigned_elevator_id
    S-->>UI: kiosk_assignment message
    UI-->>U: Go to Elevator k
    loop while playing
        S->>E: step()
        S-->>UI: frame message
        UI->>UI: scene3d.js updates cars, doors and passengers
    end
```

## 5. Sequence: allocation on the ESP32, with fallback

```mermaid
sequenceDiagram
    participant E as SimulationEngine
    participant H as ESP32Allocator
    participant T as WiFi or BLE transport
    participant D as ESP32 board
    participant F as SmartDD (fallback)

    E->>H: allocate(request, building)
    alt circuit breaker open, still cooling down
        H->>F: allocate(request, building)
        F-->>H: decision
    else circuit closed
        H->>T: request_allocation(compact JSON)
        T->>D: POST /allocate or BLE write
        alt valid reply before the timeout
            D-->>T: elevator_id
            T-->>H: reply bytes
            H->>H: record hit and round-trip time
        else timeout, disconnect or invalid reply
            H->>H: count failure, open breaker after 5 in a row
            H->>F: allocate(request, building)
            F-->>H: decision
        end
    end
    H-->>E: AllocationDecision
```

## 6. State diagram: elevator

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> ACCELERATING: stop or parking target
    IDLE --> DOORS_OPENING: call at current floor
    ACCELERATING --> CRUISING: max speed reached
    ACCELERATING --> DECELERATING: braking distance reached
    CRUISING --> DECELERATING: braking distance reached
    DECELERATING --> DOORS_OPENING: arrived at stop
    DECELERATING --> IDLE: arrived at parking floor
    DOORS_OPENING --> BOARDING: doors open
    BOARDING --> DOORS_CLOSING: dwell time over
    DOORS_CLOSING --> DOORS_OPENING: late passenger, reopen limit not reached
    DOORS_CLOSING --> ACCELERATING: more stops
    DOORS_CLOSING --> IDLE: queue empty
```
