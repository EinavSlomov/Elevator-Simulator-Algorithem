# M3: Allocator Subsystem, Smart Destination Dispatch & Plugin Loader — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native) or superpowers:subagent-driven-development to implement this plan phase-by-phase. Steps use checkbox (`- [ ]`) syntax for tracking. Commit and push to `origin/main` at the end of every phase.

**Goal:** Implement the `Allocator` plugin hierarchy (`base.py`), 3 baseline dispatchers (`FCFSAllocator`, `NearestElevatorAllocator`, `SCANLookAllocator` in `baselines.py`), the kinematic + dynamic-door marginal-cost `SmartDestinationDispatchAllocator` (`smart_dd.py`), the isolated cross-platform external `.py` `AlgorithmLoader` + timeout runtime guard (`loader.py`), an external plugin template (`examples/sample_external_allocator.py`), and a headless comparison CLI (`cli.py`) for Milestone M3 (`42% → 58%`).

**Architecture:** `src/elevator_sim/allocators/` sits cleanly above `elevator_sim.core` (consuming `AllocatorProtocol`, `AllocationDecision`, `SimulationConfig`, `BuildingSnapshot`, `CallRequestSnapshot`, `ElevatorSnapshot`, `Direction`, `ElevatorState`, `validate_stop_queue_override`) using only `elevator_sim.core` and Python stdlib—leaving `core/` and `generator/` completely untouched and decoupled from web/hardware layers. `src/elevator_sim/cli.py` wires `core`, `generator`, and `allocators` together for headless multi-algorithm benchmarking.

**Tech Stack:** Python 3.12 (`>=3.11`), M0/M1 `elevator_sim.core`, M2 `elevator_sim.generator`, stdlib (`abc`, `argparse`, `concurrent`/`threading`, `dataclasses`, `importlib.util`, `inspect`, `json`, `math`, `pathlib`, `queue`, `time`, `uuid`), `pytest`, `ruff`.

**Spec, Roadmap & M2 Baseline:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Sections 5, 6.5, 6.6, 6.8, 9, 10; Ex3 Items 2, 5, 8)
- `docs/MASTER_ROADMAP.md` (Milestone M3, `42% → 58%`)
- `docs/M2_REVIEW.md` (M2.1 verified baseline: `114 passed`, `ruff check src tests` `All checks passed!`)

---

## Global Constraints

- **Core & Generator Isolation Preserved (Invariant #1):** `src/elevator_sim/core/` and `src/elevator_sim/generator/` must remain 100% untouched. `src/elevator_sim/allocators/` may import **only** from `elevator_sim.core`, `elevator_sim.allocators`, and Python stdlib (never `fastapi`, `uvicorn`, `web`, `cli`, or `generator`), enforced by an AST boundary test. `src/elevator_sim/cli.py` may import `core`, `generator`, `allocators`, and stdlib (never `web`, `fastapi`, `bleak`, `serial`).
- **Immutability & Purity of Allocators:** Built-in allocators inspect only `CallRequestSnapshot` and `BuildingSnapshot` passed to `allocate()` / `on_tick()`. They never hold references to live `Building` or `Elevator` instances and never mutate caller data.
- **Safety / Override Contract:** Whenever any allocator returns `AllocationDecision(..., stop_queue_override=...)`, `SimulationEngine` remains the single authority validating braking commit bounds, onboard drop-off safety, waiting pickup-before-target ordering, and safe LOOK fallback (`InvalidStopQueueOverrideWarning`).
- **Cross-Platform Deterministic Runtime Guard (`loader.py`):** Per-call timeout (`simulation.allocator_timeout_ms`, default `50.0 ms`) and return-value validation work reliably on Windows without `signal.SIGALRM` and without leaving blocking non-daemon threads that freeze process exit on infinite loops.
- **Windows UTF-8 & LF Hygiene:** All file I/O specifies `encoding="utf-8"` and `newline="\n"`. All Python/test/lint commands run via `.venv\Scripts\python.exe`, `.venv\Scripts\pytest.exe`, and `.venv\Scripts\ruff.exe`.

## Review Focus

1. **Matching `SmartDestinationDispatchAllocator` Cost Model to Real Kinematics & Dynamic Doors:** Naive Manhattan or stop-count estimators ignore `DoorsConfig` (`open_time_s + min_dwell_s + close_time_s + pax_overhead`), braking commit distances ($d_{\text{stop}} = v^2 / (2a)$), and capacity overflow deferral penalties. `smart_dd.py` must model sequential stop travel times (trapezoidal/triangular kinematics + moving car velocity credit), dynamic boarding/alighting/close delays, and projected overload penalties so `SmartDestinationDispatchAllocator` reliably outperforms `FCFSAllocator` and `NearestElevatorAllocator` on `stress_wave` across multi-fleet presets.
2. **3-Leg LOOK Queue Mirroring from `ElevatorSnapshot`:** `ElevatorSnapshot` provides `(position_m, velocity_mps, direction, state, door_open_ratio, door_timer_s, stop_queue, onboard_requests, assigned_waiting_requests)`. Queue insertion for marginal-cost simulation must start from `elev.stop_queue` and apply the same braking-commit reachability check (`d_stop - 0.02 m`) so predicted `stop_queue` order mirrors `Elevator.rebuild_default_look_queue` accurately without duplicating engine mutation code.
3. **Daemon Single-Worker Timeout Guard (No Windows Process Hang on Infinite Loops):** `concurrent.futures.ThreadPoolExecutor` spawns **non-daemon** threads in Python 3.12 that block `atexit` interpreter shutdown if user plugin code enters `while True: pass`. `ProtectedAllocator` must execute plugin calls on a persistent `daemon=True` single worker thread communicating via `queue.Queue` (preserving plugin state thread-locality and `<0.02 ms` handoff latency) so timed-out plugins raise `AlgorithmTimeoutError` immediately and never stall exit.
4. **Isolated External Plugin Discovery & Collision-Free Module Names:** Loading multiple uploads or similarly named `algo.py` files via fixed module names in `sys.modules` overwrites prior modules. `AlgorithmLoader` must assign unique isolated module names, check `ALLOCATOR_CLASS` first, filter strictly by `cls.__module__ == mod.__name__` (skipping ABCs and imported `Allocator`), verify `allocate(request, building)` callable arity for function fallback, and surface clear `AlgorithmLoadError` / `AlgorithmExecutionError` diagnostics.
5. **CLI Robustness & Exit Codes:** `cli.py` must validate unknown built-in names, missing config/request files, and malformed external plugins cleanly (clear stderr message, non-zero exit code), handle empty request lists cleanly, and write LF UTF-8 JSON/Item-10 CSV artifacts when requested.

---

## Organized M3 File Structure

```text
src/elevator_sim/
├── allocators/
│   ├── __init__.py               # Phase 1 -> 4 (finalized): Public allocator, baseline, smart_dd & loader exports
│   ├── base.py                   # Phase 1: Allocator ABC, error hierarchy, resolve_decision validator
│   ├── baselines.py              # Phase 2: FCFSAllocator, NearestElevatorAllocator, SCANLookAllocator, registry
│   ├── smart_dd.py               # Phase 3: SmartDestinationDispatchAllocator (marginal T + door/capacity model)
│   └── loader.py                 # Phase 4: AlgorithmLoader (.py discovery) & ProtectedAllocator timeout wrapper
└── cli.py                        # Phase 5: Headless CLI runner & multi-algorithm benchmark table

examples/
└── sample_external_allocator.py  # Phase 5: Documented Ex3 template external .py plugin

pyproject.toml                    # Phase 5: Add `[project.scripts]` `elevator-sim = "elevator_sim.cli:main"`
docs/MASTER_ROADMAP.md            # Phase 6: Update M3 status `Done`, Total `58% Complete`

tests/
├── unit/
│   ├── test_allocator_base.py        # Phase 1: ABC enforcement, AllocationDecision resolver, exceptions
│   ├── test_allocator_baselines.py   # Phase 2: FCFS, Nearest, SCANLook determinism, direction & capacity logic
│   ├── test_smart_dd.py              # Phase 3: Dynamic door delay, co-destination grouping, overload shift, speed
│   ├── test_algorithm_loader.py      # Phase 4: Subclass, ALLOCATOR_CLASS, fn adapter, faults & timeout guard
│   ├── test_cli_and_sample_plugin.py # Phase 5: CLI flags, all-allocators run, CSV/JSON export, error exits
│   └── test_presets_and_boundaries.py # Phase 6: AST isolation for allocators/ & cli.py + exports
└── integration/
    └── test_allocators_simulation.py # Phase 6: Dominance benchmarks (5 profiles, 3 presets, plugin + overrides)
```

---

## Implementation & Testing Methodology

1. **Strict Red → Green → Lint Per Phase:** Every phase starts by writing focused failing unit/integration tests (covering Review Focus edge cases), verifying Red via `pytest`, writing minimal clean production code, verifying the full `pytest` suite + `ruff check src tests`, and committing/pushing to `origin/main`.
2. **Protocol Compliance & Shared Helpers:** Every built-in and adapted allocator inherits from `Allocator(ABC)` (`base.py`) so `isinstance(algo, AllocatorProtocol)` is always `True`. Common direction/distance/capacity helpers live in `base.py` or private shared utilities rather than duplicated across baselines.
3. **Empirical Calibration First Before Locking Dominance Tests:** Phase 3 benchmarks `SmartDestinationDispatchAllocator` against `FCFS`, `Nearest`, and `SCANLook` across realistic seeds and verifies both per-call compute latency (`<< 50 ms`) and dominance on `stress_wave` (`heavy` / `extreme`) before Phase 6 locks cross-preset assertions.
4. **Zero Mocking of Core Simulation Engine:** All allocator tests feed authentic `BuildingSnapshot` / `CallRequestSnapshot` objects (and real `SimulationEngine` runs in Phase 6) so physics, door timers, and capacity overflows are exercised authentically.

---

## Phase Partitioning

| Phase | Band Impact | Deliverable | Primary Verification File |
| :---: | :---: | :--- | :--- |
| **Phase 1** | `+2%` | `Allocator` ABC, plugin/runtime exception types, `resolve_allocation_decision` (`base.py`, `__init__.py`) | `tests/unit/test_allocator_base.py` |
| **Phase 2** | `+3%` | `FCFSAllocator`, `NearestElevatorAllocator`, `SCANLookAllocator` & built-in registry (`baselines.py`) | `tests/unit/test_allocator_baselines.py` |
| **Phase 3** | `+4%` | `SmartDestinationDispatchAllocator` with continuous kinematics & dynamic-door marginal cost (`smart_dd.py`) | `tests/unit/test_smart_dd.py` |
| **Phase 4** | `+3%` | `AlgorithmLoader`, `FunctionAllocatorAdapter`, daemon `ProtectedAllocator` timeout guard (`loader.py`) | `tests/unit/test_algorithm_loader.py` |
| **Phase 5** | `+2%` | `examples/sample_external_allocator.py`, `src/elevator_sim/cli.py`, `[project.scripts]` entry point | `tests/unit/test_cli_and_sample_plugin.py` |
| **Phase 6** | `+2%` | Benchmark dominance (`SmartDD < FCFS/Nearest`), override integration, AST isolation, Roadmap `58%` | `tests/integration/test_allocators_simulation.py` |

---

## Phase 1 (Task 1): Allocator Package Foundation, ABC & Guard Helpers (`base.py`)

**Files:**
- Create: `src/elevator_sim/allocators/__init__.py` (Phase 1 exports)
- Create: `src/elevator_sim/allocators/base.py`
- Create: `tests/unit/test_allocator_base.py`

**Interfaces:**
- Consumes (`elevator_sim.core`): `AllocationDecision`, `AllocatorProtocol`, `BuildingSnapshot`, `CallRequestSnapshot`, `InvalidStopQueueOverrideWarning`, `SimulationConfig`, `validate_stop_queue_override`.
- Produces in `src/elevator_sim/allocators/base.py`:
  - `AllocatorError(Exception)` *(base exception for plugin/allocator errors)*
  - `AlgorithmLoadError(AllocatorError)` *(missing file, syntax error, invalid/ambiguous class or signature)*
  - `AlgorithmExecutionError(AllocatorError)` *(runtime exception or invalid return type / out-of-range elevator ID)*
  - `AlgorithmTimeoutError(AlgorithmExecutionError)` *(call exceeded `allocator_timeout_ms`)*
  - `Allocator(ABC)`:
    - Class attributes: `name: str = "UnnamedAllocator"`, `version: str = "1.0"`
    - `def on_simulation_start(self, config: SimulationConfig) -> None:` (no-op default)
    - `@abstractmethod def allocate(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> AllocationDecision | int:`
    - `def on_tick(self, building: BuildingSnapshot) -> None:` (no-op default)
  - `def normalize_allocation_decision(raw: AllocationDecision | int, *, elevator_count: int, allocator_name: str = "Allocator") -> AllocationDecision:`
    *(Rejects `bool`, floats, `None`, non-decision types, and `elevator_id` outside `[0, elevator_count - 1]` with `AlgorithmExecutionError`; wraps valid `int` into `AllocationDecision(elevator_id=raw)`.)*

- [ ] **Step 1: Write failing unit tests in `tests/unit/test_allocator_base.py` (TDD Red)**
  - `test_allocator_abc_cannot_be_instantiated_without_allocate` (`TypeError` on bare `Allocator()`, concrete subclass satisfies `isinstance(inst, AllocatorProtocol)`).
  - `test_normalize_allocation_decision_accepts_int_and_decision_and_rejects_bad_outputs` (validates `int`, `AllocationDecision`, rejects `bool`, `float`, `None`, `"0"`, negative/out-of-range `elevator_id >= M` with `AlgorithmExecutionError`).
  - `test_allocator_exception_hierarchy` (`AlgorithmTimeoutError` is subclass of `AlgorithmExecutionError` -> `AllocatorError`).

- [ ] **Step 2: Run tests to verify failure**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_allocator_base.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'elevator_sim.allocators'`).

- [ ] **Step 3: Implement `src/elevator_sim/allocators/base.py` and initial `src/elevator_sim/allocators/__init__.py`**

- [ ] **Step 4: Run verification & lint**
  Run: `.\.venv\Scripts\pytest.exe -v; if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\ruff.exe check src tests }`

- [ ] **Step 5: Commit & push Phase 1**
  ```powershell
  git add src/elevator_sim/allocators/__init__.py src/elevator_sim/allocators/base.py tests/unit/test_allocator_base.py
  git commit -m "feat(m3): add Allocator ABC, error hierarchy, and decision normalizer"
  git push origin main
  ```

---

## Phase 2 (Task 2): Built-in Reference Baselines & Registry (`baselines.py`)

**Files:**
- Create: `src/elevator_sim/allocators/baselines.py`
- Modify: `src/elevator_sim/allocators/__init__.py`
- Create: `tests/unit/test_allocator_baselines.py`

**Interfaces:**
- Consumes: `Allocator` (`base.py`), `BuildingSnapshot`, `CallRequestSnapshot`, `Direction`, `ElevatorSnapshot`, `ElevatorState`, `SimulationConfig`.
- Produces in `src/elevator_sim/allocators/baselines.py`:
  - `FCFSAllocator(Allocator)` (`name = "FCFSAllocator"`, `version = "1.0"`): cyclic round-robin assignment reset cleanly in `on_simulation_start()`, using `int` return wrapped by `SimulationEngine`.
  - `NearestElevatorAllocator(Allocator)` (`name = "NearestElevatorAllocator"`, `version = "1.0"`): minimizes `abs(elev.position_m - req.src * building.floor_height_m) + overload_penalty` (where `overload_penalty = 500.0` if current + assigned passenger count or weight would overflow car capacity), tie-breaking by current load then `elev.id`.
  - `SCANLookAllocator(Allocator)` (`name = "SCANLookAllocator"`, `version = "1.0"`): classical directional LOOK heuristic:
    - Computes physical target height `req_y = req.src * h` and stopping commit distance `d_stop = v^2 / (2 * a_max)` (caching `(max_speed_mps, acceleration_mps2)` in `on_simulation_start()` with clean snapshot-only fallback defaults if called directly in unit tests).
    - **Case A (`elev.state is IDLE`):** cost = `abs(req_y - elev.position_m)` (zero turnaround).
    - **Case B (same sweep direction `elev_dir == req.direction` and `req_y` ahead by at least `d_stop - 0.02` — or currently stopped at `req.src` with `DOORS_OPENING`/`BOARDING`):** cost = `abs(req_y - elev.position_m)`.
    - **Case C (counter-direction or missed commit floor):** estimates sweep extremity `extreme_m` along current travel direction from `(elev.stop_queue, elev.position_m)` (going to opposite sweep extremity too if missed in same direction), computing total sweep distance to reach `req_y` aligned with `req.direction`.
    - Adds light load/stop-count tie-breakers and high penalty (`+1000.0`) when `elev` lacks spare passenger/weight capacity for `req`, tie-breaking cleanly by `elev.id`.
  - `BUILTIN_BASELINE_KEYS` & helper `list_builtin_allocator_names()` (completed in Phase 3 once `SmartDestinationDispatchAllocator` joins).

- [ ] **Step 1: Write failing tests in `tests/unit/test_allocator_baselines.py` (TDD Red)**
  - `test_fcfs_cycles_deterministically_and_resets_between_runs`
  - `test_nearest_allocator_prefers_closer_car_and_avoids_overloaded_car`
  - `test_scan_look_allocator_prefers_aligned_car_over_passing_or_counter_direction_car`
  - `test_scan_look_allocator_avoids_car_already_past_braking_commit_distance`

- [ ] **Step 2: Run tests to verify failure**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_allocator_baselines.py -v`

- [ ] **Step 3: Implement `src/elevator_sim/allocators/baselines.py` and update `src/elevator_sim/allocators/__init__.py`**

- [ ] **Step 4: Run full `pytest -v` & `ruff check src tests`**

- [ ] **Step 5: Commit & push Phase 2**
  ```powershell
  git add src/elevator_sim/allocators/__init__.py src/elevator_sim/allocators/baselines.py tests/unit/test_allocator_baselines.py
  git commit -m "feat(m3): add FCFS, NearestElevator, and SCANLook baseline allocators"
  git push origin main
  ```

---

## Phase 3 (Task 3): `SmartDestinationDispatchAllocator` (`smart_dd.py`)

**Files:**
- Create: `src/elevator_sim/allocators/smart_dd.py`
- Modify: `src/elevator_sim/allocators/__init__.py`
- Modify: `src/elevator_sim/allocators/baselines.py` (or `__init__.py` unified `create_builtin_allocator(name)`)
- Create: `tests/unit/test_smart_dd.py`

**Interfaces:**
- Consumes: `Allocator` (`base.py`), `BuildingSnapshot`, `CallRequestSnapshot`, `Direction`, `DoorsConfig`, `ElevatorSnapshot`, `ElevatorState`, `ElevatorsConfig`, `SimulationConfig`.
- Produces in `src/elevator_sim/allocators/smart_dd.py`:
  - `SmartDestinationDispatchAllocator(Allocator)`:
    - `__init__(self, *, alpha: float = 1.0, grouping_bonus_s: float = 1.5, overload_penalty_s: float = 120.0)`
    - `name = "SmartDestinationDispatchAllocator"`, `version = "1.0"`
    - `on_simulation_start(self, config: SimulationConfig) -> None` *(caches `config.elevators`, `config.doors`, `config.building.floor_height_m`; gracefully falls back to `DoorsConfig()` / `ElevatorsConfig()` defaults if `allocate()` is invoked without prior `on_simulation_start` in unit tests)*
    - `score_elevators(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> dict[int, float]` *(exposes per-elevator total cost breakdown cleanly for unit tests & diagnostics)*
    - `allocate(self, request: CallRequestSnapshot, building: BuildingSnapshot) -> AllocationDecision` *(picks `arg min (total_score, elev.id)` returning `AllocationDecision(elevator_id=best_id, metadata={"score": best_score})`)*
  - Unified built-in lookup in `src/elevator_sim/allocators/__init__.py`: `BUILTIN_ALLOCATORS: dict[str, type[Allocator]]` (`fcfs`, `nearest`, `scan`, `smart_dd`) + `get_builtin_allocator(name: str) -> Allocator`.

### Locked Cost & Schedule Estimator Specification *(Review Focus #1 & #2)*
1. **3-Leg LOOK Queue Candidate Construction (`_insert_call_into_snapshot_queue`):**
   - Given `elev.stop_queue` and incoming `(req.src, req.target)`:
     - Determine active sweep direction (`UP` if `vel > 0` or `DOWN` if `vel < 0`; else `elev.direction` if moving/doors active; else direction toward `stop_queue[0]` or `req.src` or `req.target`).
     - Split existing `stop_queue` into `leg1` (current sweep ahead of `position_m + sign * (v^2 / (2a) - 0.02)`), `leg2` (reverse sweep), and `leg3` (tail sweep after reversal).
     - Insert `req.src` and `req.target` using the exact directional rule: if `req.direction == sweep_dir` and `req.src` is reachable ahead of braking commit (or car is at `req.src` in open doors), place `(src, target)` in `leg1`; if `req.direction != sweep_dir`, place in `leg2`; otherwise `leg3`. Sort each leg strictly monotonically matching sweep direction and deduplicate consecutive floors.
2. **Sequential Physical + Dynamic-Door Timeline Simulator (`_simulate_queue_dropoffs`):**
   - Given a snapshot `elev`, a candidate stop sequence `queue`, and active request lists `(onboard, waiting)`:
     - Track simulated `time_s = building.current_time_s`, `cur_y = elev.position_m`, `cur_v = elev.velocity_mps`, `pax = elev.passenger_count`, `kg = elev.current_weight_kg`, `rem_onboard`, `rem_waiting`, and recorded `dropoffs: dict[int, float]`.
     - **Ongoing door phase credit** when `elev.state in {DOORS_OPENING, BOARDING, DOORS_CLOSING}`:
       - If `DOORS_OPENING`: add `elev.door_timer_s + min_dwell + close_time` before departure (plus boarding dwell if `req.src == cur_floor` boards immediately).
       - If `BOARDING`: add `elev.door_timer_s + close_time` (plus `req.passenger_count * boarding_time_per_person_s` if boarding now).
       - If `DOORS_CLOSING`: add `elev.door_timer_s` unless `req` arrives at `cur_floor` with `door_reopen_count_this_stop < max_door_reopens` and fits, in which case add reopen time `(1 - door_open_ratio) * open_time_s + boarding_dwell + close_time`.
     - **For each stop `stop_f` in `queue`:**
       - Compute continuous segment travel time `_segment_travel_time(cur_y, cur_v, stop_f * h, v_max, a_max)`:
         - Handles zero distance, rest-to-rest trapezoidal/triangular leg, and already-moving first segment accurately (`cur_v = 0.0` after first stop).
       - Advance `time_s += travel_s`.
       - Record `dropoffs[r.id] = time_s + doors.open_time_s` for onboard requests with `r.target == stop_f`; subtract their headcount/weight from `(pax, kg)`.
       - Determine departure direction at `stop_f` from next stop `queue[idx + 1]` (or waiting request direction if last stop).
       - Board eligible `rem_waiting` at `stop_f` matching departure direction if capacity (`capacity_passengers`, `capacity_kg`) allows; if a waiting request cannot fit, increment `overflow_count += 1` (and estimate `+1` missed-cycle deferral penalty on that request).
       - Add dynamic door duration at `stop_f`:
         `doors.open_time_s + max(doors.min_dwell_s, n_alight * alighting_s + n_board * boarding_s) + doors.close_time_s + n_board * close_extra_s`.
     - **Fallback safety guard:** Any obligation not completed by the end of `queue` (e.g., due to simulated capacity overflow deferral) receives an estimated deferred round-trip completion time (`time_s + rtt_penalty`) so overflow is always heavily penalized.
3. **Marginal Total-Time Objective:**
   - Run `_simulate_queue_dropoffs` *before* inserting `req` (`old_dropoffs`) and *after* inserting `req` (`new_dropoffs`, appending `req` to `waiting`).
   - $\Delta T_{\text{new}} = \text{new\_dropoffs}[r_{\text{new}}.\text{id}] - r_{\text{new}}.\text{call\_time}$
   - $\Delta T_{\text{existing}} = \sum_{r \in \text{existing}} \max(0.0, \text{new\_dropoffs}[r.\text{id}] - \text{old\_dropoffs}[r.\text{id}])$
   - `grouping_credit = grouping_bonus_s * (int(req.src in elev.stop_queue) + int(req.target in elev.stop_queue))`
   - `overflow_cost = overload_penalty_s * new_overflow_count`
   - Total cost: `cost = delta_new + self.alpha * delta_existing + overflow_cost - grouping_credit`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_smart_dd.py` (TDD Red)**
  - `test_smart_dd_prefers_co_destination_car_saving_extra_stop`: two cars at equal distance from lobby; Car 0 already goes to floor `10` for `src=0 -> target=10`, Car 1 is idle or heading to floor `4` — `SmartDD` chooses Car 0 when a new `0 -> 10` call arrives.
  - `test_smart_dd_accounts_for_existing_passenger_delay_alpha`: busy car carrying 6 passengers with stops along the way vs free car slightly farther away — with `alpha=1.0`, `SmartDD` avoids delaying 6 existing riders for a slight pickup saving.
  - `test_smart_dd_penalizes_capacity_overflow_and_routes_to_available_car`: Car 0 at `9/10` passengers and closest; incoming group of `3` passengers is routed to Car 1 instead of triggering overflow deferral.
  - `test_smart_dd_respects_braking_commit_and_runs_well_under_timeout_budget`: latency over 100 calls on a 6-elevator snapshot is strictly `< 5.0 ms` per call (10× margin below `50.0 ms` limit).

- [ ] **Step 2: Run tests to verify failure**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_smart_dd.py -v`

- [ ] **Step 3: Implement `src/elevator_sim/allocators/smart_dd.py` and update `src/elevator_sim/allocators/__init__.py`**

- [ ] **Step 4: Run full `pytest -v` & `ruff check src tests`**

- [ ] **Step 5: Commit & push Phase 3**
  ```powershell
  git add src/elevator_sim/allocators/__init__.py src/elevator_sim/allocators/smart_dd.py tests/unit/test_smart_dd.py
  git commit -m "feat(m3): implement SmartDestinationDispatchAllocator with kinematic and dynamic-door cost model"
  git push origin main
  ```

---

## Phase 4 (Task 4): External `.py` `AlgorithmLoader` & Daemon Timeout Guard (`loader.py`)

**Files:**
- Create: `src/elevator_sim/allocators/loader.py`
- Modify: `src/elevator_sim/allocators/__init__.py` (finalize all public allocator exports)
- Create: `tests/unit/test_algorithm_loader.py`

**Interfaces:**
- Consumes: `Allocator`, `AllocationDecision`, `AlgorithmLoadError`, `AlgorithmExecutionError`, `AlgorithmTimeoutError`, `normalize_allocation_decision` (`base.py`), `BuildingSnapshot`, `CallRequestSnapshot`, `SimulationConfig`.
- Produces in `src/elevator_sim/allocators/loader.py`:
  - `FunctionAllocatorAdapter(Allocator)`: wraps a standalone `allocate(request, building)` function (plus optional `on_simulation_start` / `on_tick` callables) using the module's filename stem (or explicit name) as `name`.
  - `ProtectedAllocator(Allocator)`:
    - `__init__(self, inner: AllocatorProtocol, *, timeout_ms: float | None = 50.0, fallback: AllocatorProtocol | None = None, abort_on_error: bool = True)`
    - `faults: list[dict[str, Any]]` *(structured fault diagnostics: timestamp/call_id, error_type, message, elapsed_ms)*
    - `max_observed_ms: float`
    - Executes `on_simulation_start`, `allocate`, and `on_tick` on a persistent `daemon=True` worker thread using `queue.Queue(maxsize=1)` *(Review Focus #3)*. Note: dynamically pulls `config.simulation.allocator_timeout_ms` on `on_simulation_start` if explicit `timeout_ms` is `None`.
    - Validates return values via `normalize_allocation_decision(..., elevator_count=len(building.elevators), allocator_name=inner.name)`.
    - On timeout (`AlgorithmTimeoutError`) or exception / invalid return (`AlgorithmExecutionError`): records fault entry; if `abort_on_error=True` or `fallback is None`, raises the structured error immediately (marking deadlocked worker terminated without blocking exit); if `abort_on_error=False` and `fallback` provided, initializes fallback cleanly if needed and delegates cleanly.
  - `AlgorithmLoader`:
    - `@classmethod def load_from_file(cls, path: str | Path, *, wrap_protected: bool = False, timeout_ms: float | None = None, fallback: AllocatorProtocol | None = None, abort_on_error: bool = True) -> Allocator`
    - Isolated module load via `importlib.util.spec_from_file_location(f"_elevator_plugin_{uuid4().hex}", resolved_path)` *(Review Focus #4)* cleanly reporting missing files, non-`.py` extensions, syntax errors, and runtime import failures as `AlgorithmLoadError`.
    - Checks `ALLOCATOR_CLASS` attribute first; else inspects concrete classes defined in that module (`obj.__module__ == module.__name__` and `isinstance(obj, type)` and `not inspect.isabstract(obj)` and (`issubclass(obj, Allocator)` or callable `getattr(obj, "allocate", None)`)); rejects ambiguous multi-class modules without `ALLOCATOR_CLASS`; else falls back to top-level `allocate` callable verified to accept 2 positional arguments (`inspect.signature` check).

- [ ] **Step 1: Write failing tests in `tests/unit/test_algorithm_loader.py` (TDD Red)**
  - `test_loader_loads_concrete_allocator_subclass_and_respects_explicit_allocator_class` (tests single subclass auto-discovery, ambiguous 2-class error, and `ALLOCATOR_CLASS` disambiguation).
  - `test_loader_adapts_standalone_allocate_function_with_optional_hooks` (tests `def allocate(req, bldg): return 0` + optional `on_tick`, rejects wrong arity like `def allocate(req): ...`).
  - `test_loader_isolates_same_filename_plugins_and_rejects_broken_files` (two `tmp_path` dirs both containing `my_algo.py` return distinct behaviors; syntax error, missing file, non-`.py` suffix, and empty module raise `AlgorithmLoadError`).
  - `test_protected_allocator_validates_returns_enforces_windows_safe_timeout_and_supports_fallback` (tests out-of-range ID `99`, returning `"bad"`, raising `RuntimeError`, exceeding `20 ms` timeout with `AlgorithmTimeoutError`, and fallback delegation when `abort_on_error=False`).

- [ ] **Step 2: Run tests to verify failure**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_algorithm_loader.py -v`

- [ ] **Step 3: Implement `src/elevator_sim/allocators/loader.py` and finalize `src/elevator_sim/allocators/__init__.py`**

- [ ] **Step 4: Run full `pytest -v` & `ruff check src tests`**

- [ ] **Step 5: Commit & push Phase 4**
  ```powershell
  git add src/elevator_sim/allocators/__init__.py src/elevator_sim/allocators/loader.py tests/unit/test_algorithm_loader.py
  git commit -m "feat(m3): add AlgorithmLoader for external .py plugins and ProtectedAllocator timeout guard"
  git push origin main
  ```

---

## Phase 5 (Task 5): Sample External Plugin Template & Headless Benchmark CLI (`cli.py`)

**Files:**
- Create: `examples/sample_external_allocator.py`
- Create: `src/elevator_sim/cli.py`
- Modify: `pyproject.toml` (add `[project.scripts]` `elevator-sim = "elevator_sim.cli:main"`)
- Create: `tests/unit/test_cli_and_sample_plugin.py`

**Interfaces (`cli.py`):**
- `resolve_allocator(spec: str, *, timeout_ms: float | None = None, wrap_protected: bool = True) -> Allocator`
  *(Resolves built-in aliases `"fcfs"`, `"nearest"`, `"scan"`, `"smart_dd"` or loads `.py` file via `AlgorithmLoader`.)*
- `run_benchmark_suite(config: SimulationConfig, requests: Sequence[CallRequest], allocator_specs: Sequence[str], *, out_log_dir: Path | None = None) -> list[tuple[BenchmarkResult, str]]`
- `format_benchmark_table(results: Sequence[BenchmarkResult]) -> str` *(formatted fixed-width UTF-8 comparison table)*
- `build_arg_parser() -> argparse.ArgumentParser` & `main(argv: Sequence[str] | None = None) -> int`
  - Flags:
    - `--config PATH` *(JSON config file; default `configs/default_building.json` if present, else `SimulationConfig()`)*
    - `--requests PATH` *(CSV/JSON request file; if omitted, uses `RequestGenerator(config).generate(seed=...)`)*
    - `--seed INT` *(optional RNG seed override)*
    - `--allocator SPEC` *(repeatable; `"all"` expands to `["fcfs", "nearest", "scan", "smart_dd"]`; defaults to `["smart_dd"]`)*
    - `--out-log DIR` *(writes `<slug>_item10.csv` per allocator using LF UTF-8)*
    - `--out-json FILE` *(writes JSON envelope with `config_hash`, `request_count`, and serialized `BenchmarkResult` entries)*
    - `--no-timeout` *(disables timeout wrapper only when explicitly requested for debugging slow scripts)*
- **`examples/sample_external_allocator.py`:** Concrete `LeastLoadedDestinationAllocator(Allocator)` plugin prioritizing cars with spare capacity, co-destination matches, and minimum queue length (plus clear docstring showing the standalone `allocate(request, building)` shorthand for classmates).

- [ ] **Step 1: Write failing tests in `tests/unit/test_cli_and_sample_plugin.py` (TDD Red)**
  - `test_sample_external_allocator_loads_and_passes_simulation_engine`
  - `test_cli_runs_all_builtin_allocators_and_exports_json_and_item10_logs`
  - `test_cli_runs_custom_requests_csv_and_external_plugin_with_seed_override`
  - `test_cli_returns_nonzero_exit_on_missing_file_or_unknown_allocator`

- [ ] **Step 2: Run tests to verify failure**
  Run: `.\.venv\Scripts\pytest.exe tests/unit/test_cli_and_sample_plugin.py -v`

- [ ] **Step 3: Create `examples/sample_external_allocator.py`, `src/elevator_sim/cli.py`, and update `pyproject.toml`**

- [ ] **Step 4: Run full `pytest -v` & `ruff check src tests`**

- [ ] **Step 5: Commit & push Phase 5**
  ```powershell
  git add examples/sample_external_allocator.py src/elevator_sim/cli.py pyproject.toml tests/unit/test_cli_and_sample_plugin.py
  git commit -m "feat(m3): add headless CLI benchmark runner and sample external allocator template"
  git push origin main
  ```

---

## Phase 6 (Task 6): Multi-Fleet Benchmark Dominance, Override Integration, AST Guards & Roadmap Closure (`58%`)

**Files:**
- Create: `tests/integration/test_allocators_simulation.py`
- Modify: `tests/unit/test_presets_and_boundaries.py`
- Modify: `docs/MASTER_ROADMAP.md` (`M3` status `Not Started` → `Done`, `42% Complete` → `58% Complete`)

**Verification Scope:**
1. **End-to-End Correctness Matrix (`test_allocators_simulation.py`):**
   - Parameterized over all 4 built-ins (`fcfs`, `nearest`, `scan`, `smart_dd`) × all 5 `TrafficProfile`s (`60 s`, `heavy`): `unserved_requests == 0`, `completed_requests == len(reqs)`, every elevator returns to `IDLE` with closed doors, passenger board/alight counts reconcile, and Item 10 CSV parses cleanly (`CALL` per request + matching `STOP` rows).
2. **Benchmark Dominance Gate *(Ex3 Item 2 & Roadmap Exit Gate)*:**
   - Across `stress_wave` (`heavy`, `default_building.json` at `180 s` across seeds `[42, 101]` and `stress_small_2elev.json`):
     - `SmartDestinationDispatchAllocator.avg_total_time_s < FCFSAllocator.avg_total_time_s`
     - `SmartDestinationDispatchAllocator.avg_total_time_s < NearestElevatorAllocator.avg_total_time_s`
     - Verify `stress_heavy_6elev.json` (6 cars, `-2..20` floors, `EXTREME`) completes cleanly under `SmartDestinationDispatchAllocator` with `unserved_requests == 0` via `ProtectedAllocator` (timeout guard enabled).
3. **External Plugin + `stop_queue_override` Guardrail Parity:**
   - Run an external `.py` plugin through `AlgorithmLoader.load_from_file(..., wrap_protected=True)` + `SimulationEngine` returning valid `AllocationDecision(elevator_id, stop_queue_override=...)` on idle cars and unsafe overrides on busy cars, proving valid overrides apply cleanly while unsafe ones trigger `InvalidStopQueueOverrideWarning` fallback without stranding passengers.
4. **AST Isolation Boundaries (`test_presets_and_boundaries.py`):**
   - `test_allocators_public_exports` checking `__all__`.
   - `test_allocators_has_zero_web_hardware_or_upward_imports` (`allocators/` imports only stdlib + `elevator_sim.core` + `elevator_sim.allocators`, never `web`, `cli`, `generator`, `fastapi`, etc.).
   - `test_cli_has_zero_web_or_hardware_imports` (`cli.py` imports zero `web`/`fastapi`/`bleak`/`serial`).

- [ ] **Step 1: Add failing integration tests & AST boundary assertions (TDD Red)**
  Create `tests/integration/test_allocators_simulation.py` and extend `tests/unit/test_presets_and_boundaries.py`.

- [ ] **Step 2: Run full integration & boundary verification (and tune `smart_dd.py` weights via TDD if dominance margins reveal any scenario gap)**
  Run:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  .\.venv\Scripts\ruff.exe check src tests
  ```

- [ ] **Step 3: Update `docs/MASTER_ROADMAP.md` (`M3` → `Done`, `58% Complete`) & re-verify full M3 Exit Gate**
  Verify all **Roadmap Exit Gate** items:
  1. `SmartDestinationDispatchAllocator` outperforms `FCFSAllocator` and `NearestElevatorAllocator` on mean Total Service Time $T$ across `stress_wave` benchmarks.
  2. Valid `stop_queue_override` lists are honored; unsafe overrides fall back cleanly with `InvalidStopQueueOverrideWarning`.
  3. `AlgorithmLoader` cleanly loads valid external `.py` subclasses/functions and catches syntax errors, wrong return types/IDs, and slow timeouts cleanly.
  4. Zero skipped assertions, 100% pass across all unit + integration tests, `ruff check src tests` clean.

- [ ] **Step 4: Commit & push Phase 6**
  ```powershell
  git add tests/integration/test_allocators_simulation.py tests/unit/test_presets_and_boundaries.py docs/MASTER_ROADMAP.md; if ($LASTEXITCODE -eq 0) { git commit -m "feat(m3): complete multi-fleet allocator dominance tests, AST guards, and close M3 (58%)" }; if ($LASTEXITCODE -eq 0) { git push origin main }; if ($LASTEXITCODE -eq 0) { git status }
  ```
  Expected: Clean working tree (`nothing to commit, working tree clean`).
