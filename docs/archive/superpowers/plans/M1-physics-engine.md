# M1: Elevator Physics, Dynamic Doors & Headless Simulation Engine — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native — chosen by user) or superpowers:subagent-driven-development to implement this plan phase-by-phase. Steps use checkbox (`- [ ]`) syntax for tracking. Commit and push to `origin/main` at the end of every phase.

**Goal:** Implement the complete headless single-building simulation core (`Elevator` kinematics + dynamic door state machine + 3-leg directional LOOK routing, `Building` fleet manager, `SimulationRecorder` + Ex3 Item 10 CSV log, and `SimulationEngine` orchestrator with Option 2 override guardrails) for Milestone M1 (`10% → 28%`).

**Architecture:** Pure Python `src/elevator_sim/core/` preserving Dependency Inversion (`AllocationDecision`, `AllocatorProtocol`, and `InvalidStopQueueOverrideWarning` live inside `core/interfaces.py` so `core/` never imports `allocators/`, `generator/`, or `web/`). A fixed-timestep (`dt_s = 0.05`s) simulation loop drives continuous trapezoidal kinematics and a passenger-dependent 3-phase door state machine.

**Tech Stack:** Python 3.12 (`>=3.11`), Pydantic v2 (`SimulationConfig` from M0), stdlib (`csv`, `dataclasses`, `heapq`, `io`, `math`, `pathlib`, `statistics`, `time`, `typing`, `warnings`), `pytest`, `ruff`.

**Spec, Roadmap & M0 Review:**
- `docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md` (Sections 4, 5, 6.3, 6.4, 6.5, 6.8, 6.9, 9)
- `docs/MASTER_ROADMAP.md` (Milestone M1)
- `docs/M0_REVIEW.md` (M0.1 hardened contracts & M1 `config_summary` caching note)

---

## Global Constraints

- **Headless pure-Python core (Invariant #1):** `src/elevator_sim/core/` must have zero imports from `fastapi`, `uvicorn`, `starlette`, `websockets`, `bleak`, `serial`, `socket`, `http`, `urllib`, `requests`, `httpx`, or upward internal modules (`elevator_sim.web`, `elevator_sim.cli`, `elevator_sim.allocators`, `elevator_sim.generator`) — verified by `tests/unit/test_presets_and_boundaries.py`.
- **Deeply immutable snapshots (Invariant #2):** `Building.__init__` caches the frozen `config_summary` (`MappingProxyType`) once rather than calling `config.summary_dict()` at 20 Hz. `Elevator.to_snapshot()` and `Building.to_snapshot()` expose frozen snapshot DTOs only.
- **Option 2 Allocator Contract (Invariant #3):** An allocator's `allocate(request, building)` may return a plain `int` (auto-wrapped into `AllocationDecision(elevator_id=val, stop_queue_override=None)`) or `AllocationDecision`. Invalid `stop_queue_override` lists emit `InvalidStopQueueOverrideWarning` and fall back to default LOOK.
- **Dynamic Door Physics Fidelity (Invariant #4):** `DOORS_OPENING` (`open_time_s`), `BOARDING` (`max(min_dwell_s, n_alight * alighting_time_per_person_s + n_board * boarding_time_per_person_s)` + live boarding dwell extension), `DOORS_CLOSING` (`close_time_s + n_boarded_this_stop * close_extra_per_person_s` + late-arrival obstruction re-opening capped at `max_door_reopens`).
- **Deterministic Reproducibility (Invariant #5):** Fixed `dt_s` ticks, deterministic FIFO boarding order `(call_time, id)`, and clean `reset()` restoring identical initial state.
- **Windows UTF-8 & Git discipline:** All file reads/writes specify `encoding="utf-8"`. Run commands via `.venv\Scripts\python.exe`, `.venv\Scripts\pytest.exe`, and `.venv\Scripts\ruff.exe`. Commit and push `origin/main` after each phase.

## Review Focus

1. **Discrete-tick overshoot or creeping deceleration** on both 1-floor hops (triangular velocity profile) and multi-floor trips (trapezoidal profile) → elevator must snap cleanly to exact `floor_to_meters(target)` with exact `total_distance_m` and `velocity_mps == 0.0`, pinned in Phase 1 (`tests/unit/test_elevator_physics.py`).
2. **Counter-direction waiting passenger dragged the wrong way or stranded after turnaround** → a `DOWN` call at floor `5` assigned to an `UP`-moving car heading `0 → 10` must NOT board on the way up, MUST board on the return `DOWN` sweep, and MUST arrive at its target floor, pinned in Phase 1 (`test_elevator_physics.py`) and Phase 2 (`test_door_physics.py`).
3. **Infinite door-hold starvation under continuous late arrivals during `DOORS_CLOSING`** → doors re-open up to `max_door_reopens` times (`door_obstructed=True`), then ignore further interruptions and finish closing so onboard passengers never starve, pinned in Phase 2 (`tests/unit/test_door_physics.py`).
4. **Capacity overflow (by `capacity_passengers` OR `capacity_kg`) stranding waiting riders** → excess assigned riders stay `WAITING`, `capacity_overflow_count` increments, the car re-queues their `src` floor for a return visit after unloading, and 100% of calls complete, pinned in Phase 2 (`tests/unit/test_capacity.py`) and Phase 5 (`tests/unit/test_engine.py`).
5. **Unsafe or unphysical `stop_queue_override` from an Option 2 allocator** (dropping an onboard target, placing `target` before `src`, out-of-bounds floor, consecutive duplicates, or inserting a stop closer than braking distance) → `SimulationEngine` emits `InvalidStopQueueOverrideWarning`, keeps `elevator_id`, and falls back to default LOOK without stranding any request, pinned in Phase 5 (`tests/unit/test_engine.py`).

---

## Organized M1 File Structure

```text
src/elevator_sim/core/
├── __init__.py       # Updated in Phase 5 with M1 exports
├── config.py         # (M0)
├── models.py         # (M0)
├── interfaces.py     # Phase 1: AllocationDecision, AllocatorProtocol, InvalidStopQueueOverrideWarning
├── elevator.py       # Phase 1 (kinematics + LOOK) & Phase 2 (dynamic doors + capacity)
├── building.py       # Phase 3: Building fleet manager & cached BuildingSnapshot
├── recorder.py       # Phase 4: BenchmarkResult & SimulationRecorder (Item 10 CSV)
└── engine.py         # Phase 5: SimulationEngine orchestrator & Option 2 override guardrails

tests/unit/
├── test_elevator_physics.py   # Phase 1
├── test_door_physics.py       # Phase 2
├── test_capacity.py           # Phase 2
├── test_building.py           # Phase 3
├── test_recorder.py           # Phase 4
└── test_engine.py             # Phase 5
```

---

## Testing Methodology & Efficiency Guidelines

- **Strict TDD per Phase:** Write the phase's failing tests first (Red), run `pytest` to confirm failure, implement the minimal idiomatic module(s) (Green), run the full `pytest` suite + `ruff check src tests`, then commit and push.
- **Why 3-leg obligation-driven LOOK rebuild (`rebuild_default_look_queue`):** Splicing `(src, target)` incrementally into arbitrary existing queues is notorious for stranding counter-direction calls or dropping return stops. Rebuilding the `stop_queue` directly from the elevator's active obligations (`onboard` targets + `assigned_waiting` `(src, target)` pairs) partitioned around `current_commit_floor` and `direction` guarantees `src` always precedes `target`, never drops an obligation, and matches `SmartDestinationDispatchAllocator`'s M3 estimator identically.
- **Why `Building` caches frozen `config_summary` once:** Calling `SimulationConfig.summary_dict()` recomputes SHA-256 on every call; freezing it once in `Building.__init__` keeps 20 Hz `to_snapshot()` calls allocation-cheap.

---

## Phase 1 (Task 1): Core Allocator Contracts (`interfaces.py`) & `Elevator` Kinematics + 3-Leg LOOK (`elevator.py` Part 1)

**Files:**
- Create: `src/elevator_sim/core/interfaces.py`
- Create: `src/elevator_sim/core/elevator.py`
- Create: `tests/unit/test_elevator_physics.py`

**Interfaces:**
- Consumes (M0): `BuildingConfig`, `DoorsConfig`, `ElevatorsConfig` from `config.py`; `CallRequest`, `CallState`, `Direction`, `ElevatorSnapshot`, `ElevatorState`, `CallEvent`, `CallEventType`, `StopEvent` from `models.py`.
- Produces in `src/elevator_sim/core/interfaces.py`:
  - `InvalidStopQueueOverrideWarning(UserWarning)`
  - `AllocationDecision(@dataclass(frozen=True, slots=True))`: `(elevator_id: int, stop_queue_override: list[int] | tuple[int, ...] | None = None, metadata: Mapping[str, Any] = field(default_factory=dict))` (frozen via `_freeze_value` or `MappingProxyType` + `tuple` coercion when `stop_queue_override` is non-None)
  - `AllocatorProtocol(Protocol)`: `name: str`, `version: str`, `on_simulation_start(config: SimulationConfig) -> None`, `allocate(request: CallRequestSnapshot, building: BuildingSnapshot) -> AllocationDecision | int`, `on_tick(building: BuildingSnapshot) -> None`
- Produces in `src/elevator_sim/core/elevator.py`:
  - `Elevator`:
    - Public fields: `id: int`, `position_m: float`, `velocity_mps: float`, `direction: Direction`, `state: ElevatorState`, `door_open_ratio: float`, `door_timer_s: float`, `door_reopen_count_this_stop: int`, `door_obstructed: bool`, `stop_queue: list[int]`, `onboard: list[CallRequest]`, `assigned_waiting: list[CallRequest]`, `total_distance_m: float`, `total_stops: int`, `total_door_reopens: int`, `capacity_overflow_count: int`
    - Constructor: `Elevator(elevator_id: int, initial_floor: int, elevators_cfg: ElevatorsConfig, building_cfg: BuildingConfig)`
    - Public methods: `braking_distance_m() -> float`, `can_stop_at_floor(floor: int) -> bool`, `nearest_floor() -> int`, `current_passenger_count() -> int`, `current_weight_kg() -> float`, `can_fit(request: CallRequest) -> bool`, `assign_call(request: CallRequest, use_default_look: bool = True) -> None`, `insert_call_default_look(src: int, target: int) -> None`, `rebuild_default_look_queue() -> None`, `set_stop_queue(new_queue: Sequence[int]) -> None`, `step(dt: float, current_time: float, doors_cfg: DoorsConfig) -> list[StopEvent | CallEvent]`, `to_snapshot() -> ElevatorSnapshot`

### Key Non-Obvious Algorithms (Locked Here for Unambiguous Implementation)
1. **Kinematics `_step_motion(dt: float, doors_cfg: DoorsConfig)`:**
   - Target height $y_{\text{target}} = \text{stop\_queue}[0] \cdot h$; signed delta $\Delta y = y_{\text{target}} - y$; $d = |\Delta y|$; sign $s \in \{-1, +1\}$ toward $\Delta y$; $d_{\text{stop}} = \frac{v^2}{2 a_{\max}}$.
   - **Commit & Arrive tolerance:** $\epsilon = 0.01\text{ m}$. When $d \le \epsilon$ and $|v| \le a_{\max} \cdot dt + 0.05$, or if advancing by $\Delta x = v \cdot dt + \frac{1}{2} a_{\text{step}} dt^2$ would cross $y_{\text{target}}$ while decelerating (or $d \le \epsilon$), snap `position_m = y_target`, accumulate exact remaining distance `abs(y_target - prev_pos)`, set `velocity_mps = 0.0`, pop `stop_queue[0]`, increment `total_stops`, transition to `DOORS_OPENING` with `door_timer_s = doors_cfg.open_time_s`, and reset per-stop door accumulators.
   - **Accel / Cruise / Decel transitions:**
     - If $v \cdot s < 0$ (moving opposite target): decelerate toward `0` at rate $a_{\max}$, clamping to `0.0` if crossed.
     - Else if $d \le d_{\text{stop}} + \epsilon$: state = `DECELERATING`; compute $a_{\text{req}} = \frac{v^2}{2 \max(d, 10^{-9})}$ clamped to $[a_{\max}, 2 a_{\max}]$ ONLY for final sub-tick alignment if $d \le d_{\text{stop}}$ so the car stops smoothly right on target without creeping or overshooting; update $v_{\text{new}} = \max(0, |v| - a_{\text{applied}} \cdot dt) \cdot s$, move by trapezoidal midpoint $\frac{v + v_{\text{new}}}{2} dt$.
     - Else if $|v| < v_{\max}$: state = `ACCELERATING`; $v_{\text{new}} = \min(v_{\max}, |v| + a_{\max} \cdot dt) \cdot s$, move by $\frac{v + v_{\text{new}}}{2} dt$ (transition to `CRUISING` once $|v_{\text{new}}| == v_{\max}$).
     - Else: state = `CRUISING`; move by $v \cdot dt$.
   - Always add `abs(new_pos - prev_pos)` to `total_distance_m`.

2. **Braking-Commit Rule (`can_stop_at_floor(floor: int)`):**
   - If `state in {IDLE, DOORS_OPENING, BOARDING, DOORS_CLOSING}`: `True` iff `floor == nearest_floor()` or car is stopped (`velocity_mps == 0.0`).
   - While moving (`velocity_mps != 0.0`): let $\Delta y = \text{floor\_to\_meters}(floor) - y$ and $s = \text{sign}(v)$. Returns `True` iff $\Delta y \cdot s \ge \text{braking\_distance\_m}() - 0.02$.

3. **3-Leg Obligation-Driven Directional LOOK (`rebuild_default_look_queue()`):**
   - Determines active sweep direction $D_{\text{sweep}}$: if moving, `Direction.UP` if $v > 0$ else `Direction.DOWN`; else if `direction != IDLE`, `direction`; else pick direction of earliest obligation `(call_time, id)`.
   - Collects all active obligations:
     - `onboard` targets: each must appear in Leg 1 (if ahead of braking commit in $D_{\text{sweep}}$) or Leg 2 (reverse sweep).
     - `assigned_waiting` `(src, target)` pairs:
       - If `req.direction == D_sweep` and `can_stop_at_floor(req.src)` (or already stopped at `req.src` with `DOORS_OPENING`/`BOARDING`): place `src` and `target` in **Leg 1** (sorted ascending for `UP`, descending for `DOWN`).
       - Else if `req.direction != D_sweep`: place `src` and `target` in **Leg 2** (reverse sweep, sorted opposite $D_{\text{sweep}}$).
       - Else (`req.direction == D_sweep`, but `req.src` is already behind braking commit): place `src` and `target` in **Leg 3** (second turnaround back in $D_{\text{sweep}}$).
   - Concatenate `Leg 1 + Leg 2 + Leg 3` and compress consecutive duplicates (`[f for f in seq if not out or out[-1] != f]`), dropping a leading floor if the elevator is currently `DOORS_OPENING`/`BOARDING` at that exact floor and that floor is only needed for the current stop.
   - `insert_call_default_look(src: int, target: int)` calls `rebuild_default_look_queue()` when obligations are already in `onboard`/`assigned_waiting` (and also supports direct unit-test insertion on a standalone queue when no `CallRequest` objects were attached, by applying the same 3-leg rule to `(src, target)`).

- [ ] **Step 1: Write failing unit tests in `tests/unit/test_elevator_physics.py` (TDD Red)**

Include concrete assertions for:
- `test_allocation_decision_immutable`: `AllocationDecision(elevator_id=1, stop_queue_override=[3, 5], metadata={"a": 1})` freezes `stop_queue_override` as `tuple` and `metadata` as `MappingProxyType`, raising `FrozenInstanceError`/`TypeError` on mutation.
- `test_single_floor_triangle_and_multi_floor_trapezoid_motion` *(Review Focus #1)*:
  - 1-floor trip (`0 -> 1`, `3.5 m`, `v_max=2.5`, `a=1.0`) reaches `CRUISING` never (stays triangular), snaps cleanly to `position_m == 3.5`, `velocity_mps == 0.0`, `total_distance_m == pytest.approx(3.5)`, `total_stops == 1`, `state == ElevatorState.DOORS_OPENING`.
  - 6-floor trip (`0 -> 6`, `21.0 m`) enters `ACCELERATING` → `CRUISING` (`velocity_mps == 2.5`) → `DECELERATING` → `DOORS_OPENING` at `position_m == 21.0`, `total_distance_m == pytest.approx(21.0)`.
- `test_braking_distance_commit_rule`: accelerate car to `2.5 m/s` (`d_stop = 3.125 m`); check `can_stop_at_floor` returns `False` for a floor `1.5 m` ahead and `True` for a floor `>= 3.105 m` ahead. Verify assigning a close same-direction call behind braking commit defers it to the return cycle rather than snapping/overshooting.
- `test_three_leg_directional_look_canonical_cases` *(Review Focus #2)*:
  1. IDLE at `0` + `(5 -> 2)` → `stop_queue == [5, 2]`
  2. Moving UP at `2` heading to `[10]` + `(5 -> 2)` → `stop_queue == [10, 5, 2]`
  3. Moving UP at `1` heading to `[3]` + `(5 -> 2)` → `stop_queue == [3, 5, 2]`
  4. Moving UP at `1` (`velocity=0.5`, braking distance `0.125 m`, floor `3` at `10.5 m` ahead) heading to `[10]` + `(3 -> 7)` → `stop_queue == [3, 7, 10]`
  5. Moving UP at `8` heading to `[10]` + `(3 -> 7)` → `stop_queue == [10, 3, 7]`
  6. Moving UP at `1` with onboard dropoff `(1 -> 5)` AND assigned waiting `(5 -> 2)` + `(2 -> 10)` → `stop_queue == [5, 10, 5, 2]` (same floor appears once per directional leg, no adjacent duplicates).

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_elevator_physics.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'elevator_sim.core.interfaces'`.

- [ ] **Step 3: Implement `src/elevator_sim/core/interfaces.py` and `src/elevator_sim/core/elevator.py` (Part 1)**

Implement `interfaces.py` and `elevator.py` (kinematics, braking commit, 3-leg directional LOOK, `assign_call`, `set_stop_queue`, `to_snapshot`, and minimal stop arrival -> `DOORS_OPENING`).

- [ ] **Step 4: Run full pytest suite and ruff check to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All tests pass, `All checks passed!`.

- [ ] **Step 5: Commit and push Phase 1**

```powershell
git add src/elevator_sim/core/interfaces.py src/elevator_sim/core/elevator.py tests/unit/test_elevator_physics.py
git commit -m "feat(core): add AllocatorProtocol, Elevator kinematics, and 3-leg LOOK routing"
git push origin main
```

---

## Phase 2 (Task 2): `Elevator` Dynamic Door State Machine & Capacity Overflow (`elevator.py` Part 2)

**Files:**
- Modify: `src/elevator_sim/core/elevator.py`
- Create: `tests/unit/test_door_physics.py`
- Create: `tests/unit/test_capacity.py`

**Interfaces:**
- Consumes: `Elevator` & `interfaces.py` from Phase 1; `DoorsConfig` from `config.py`; `CallEvent`, `CallEventType`, `StopEvent` from `models.py`.
- Produces (completed `Elevator` door & boarding behavior in `elevator.py`):
  - `Elevator.step(dt: float, current_time: float, doors_cfg: DoorsConfig) -> list[StopEvent | CallEvent]` handling full `DOORS_OPENING` → `BOARDING` → `DOORS_CLOSING` → next departure / `IDLE` cycle.
  - Same-floor `assign_call` handling when `IDLE`, `DOORS_OPENING`, `BOARDING`, or `DOORS_CLOSING` at `request.src`.

### Dynamic Door & Boarding Rules (Pinned Against Spec Section 6.3 & Builder Check)
- **Entering `BOARDING` (when `DOORS_OPENING` finishes, `door_open_ratio = 1.0`):**
  1. Alight all `onboard` requests with `target == floor`: set `req.dropoff_time = current_time`, `req.state = COMPLETED`, emit `CallEvent(ALIGHT, ...)`. Count `n_alighting_pax`.
  2. Determine departure direction `departure_dir`:
     - First, if `stop_queue` is non-empty, `Direction.UP` if `stop_queue[0] > floor` else `Direction.DOWN`.
     - Otherwise, inspect earliest waiting request at `floor` (FIFO by `(call_time, id)`); if none, check remaining `assigned_waiting` elsewhere; if still none, `Direction.IDLE`.
  3. Board eligible `assigned_waiting` requests at `floor` sorted by `(call_time, id)`:
     - Eligible iff `(departure_dir == Direction.IDLE or req.direction == departure_dir)` AND `can_fit(req)` is `True`.
     - If `departure_dir == Direction.IDLE`, lock `departure_dir = req.direction` for the remaining riders at this stop.
     - Upon boarding: move from `assigned_waiting` to `onboard`, set `req.pickup_time = current_time`, `req.state = ONBOARD`, emit `CallEvent(BOARD, ...)`, update `n_boarding_pax`, ensure `req.target` is scheduled via `rebuild_default_look_queue()` (preserving any non-conflicting custom stops if `stop_queue` was overridden).
  4. Initial dwell timer:
     `door_timer_s = max(doors_cfg.min_dwell_s, n_alighting_pax * doors_cfg.alighting_time_per_person_s + n_boarding_pax * doors_cfg.boarding_time_per_person_s)`.
  5. Track `stop_boarded_pax = n_boarding_pax`, `stop_alighted_pax = n_alighting_pax`, `stop_dwell_accum_s = 0.0`.
  6. If unboarded `assigned_waiting` remain at `floor`:
     - If rejected due to capacity (`not can_fit`), increment `capacity_overflow_count`.
     - Ensure `floor` remains in `stop_queue` for a return visit via `rebuild_default_look_queue()`.
- **During `BOARDING`:**
  - Any newly arrived eligible `assigned_waiting` request at `floor` boards immediately (if `can_fit` and matching `departure_dir`), emits `CallEvent(BOARD, ...)`, adds `req.passenger_count * doors_cfg.boarding_time_per_person_s` to `door_timer_s` and `stop_boarded_pax += req.passenger_count`.
  - When `door_timer_s <= 0.0`: emit `StopEvent(time_s=current_time, elevator_id=self.id, stop_floor=floor, boarded=stop_boarded_pax, alighted=stop_alighted_pax, dwell_s=stop_dwell_accum_s)` and transition to `DOORS_CLOSING` with total close duration `t_close = doors_cfg.close_time_s + stop_boarded_pax * doors_cfg.close_extra_per_person_s`.
- **During `DOORS_CLOSING`:**
  - **Late-Arrival Interruption Rule:** If any `assigned_waiting` request at `floor` is eligible (`can_fit(req)` and direction-compatible with `stop_queue` or car empty) AND `door_reopen_count_this_stop < doors_cfg.max_door_reopens`:
    - Set `door_obstructed = True`, increment `door_reopen_count_this_stop` and `total_door_reopens`.
    - Transition to `DOORS_OPENING` with `door_timer_s = (1.0 - door_open_ratio) * doors_cfg.open_time_s`.
  - Otherwise decrement `door_open_ratio` linearly over `t_close`. Once `door_open_ratio <= 0.0`: reset `door_open_ratio = 0.0`, `door_reopen_count_this_stop = 0`, `door_obstructed = False`, set `direction` toward `stop_queue[0]` (`ACCELERATING`) if `stop_queue` is non-empty, else `IDLE`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_door_physics.py` and `tests/unit/test_capacity.py` (TDD Red)**

Include concrete assertions for:
- `test_dwell_time_scales_with_boarding_and_alighting_counts`: 1 passenger boarding (`0.8s < min_dwell_s=2.0`) dwells `2.0s`; 4 alighting + 4 boarding (`2.4 + 3.2 = 5.6s`) dwells `~5.6s` and emits `StopEvent` with `boarded=4, alighted=4`.
- `test_door_closing_duration_scales_with_boarded_crowd`: closing after 0 boarded (`1.8s`) vs 6 boarded (`1.8 + 6*0.25 = 3.3s`) takes strictly `3.3s`.
- `test_late_arrival_during_boarding_boards_and_extends_dwell`: assigning an eligible call at the same floor mid-`BOARDING` sets `ONBOARD` immediately and extends remaining `door_timer_s` by `passenger_count * boarding_time_per_person_s`.
- `test_late_arrival_during_doors_closing_triggers_reopen_and_cap` *(Review Focus #3)*:
  - Assigning a passenger while `DOORS_CLOSING` sets `door_obstructed=True`, increments `total_door_reopens` & `door_reopen_count_this_stop`, re-opens proportionally from `door_open_ratio`, and boards them.
  - Repeating late arrivals past `max_door_reopens = 2` caps re-opens at `2`, ignores the 3rd interruption during that close cycle (leaving that 3rd rider waiting for return stop), closes doors, and resets `door_reopen_count_this_stop == 0` upon departure.
- `test_counter_direction_rider_waits_for_return_sweep` *(Review Focus #2)*: `UP`-bound car carrying `(0 -> 8)` stops at `5` for another rider `(5 -> 8)` while a `(5 -> 1)` rider is also assigned at `5`; verifies `(5 -> 1)` does NOT board during the UP stop, remains `WAITING`, and boards on the return `DOWN` stop at `5`.
- `test_idle_elevator_at_source_opens_doors_without_moving`: assigning `(3 -> 7)` to an `IDLE` car at floor `3` transitions immediately to `DOORS_OPENING` with `total_distance_m == 0.0`.
- `test_passenger_count_overflow_requeues_and_serves_all` (`test_capacity.py`, *Review Focus #4*): elevator with `capacity_passengers=4` assigned two `3`-person requests at floor `0 -> 5` boards only the first (`3 pax`), leaves the second `WAITING`, increments `capacity_overflow_count == 1`, re-queues `0`, drops off at `5`, returns to `0`, and delivers the second group.
- `test_weight_capacity_overflow_requeues_and_serves_all` (`test_capacity.py`, *Review Focus #4*): elevator with `capacity_passengers=10, capacity_kg=150.0` assigned two `90.0 kg` solo requests (`180 kg > 150 kg`) boards only the first (`1` pax), leaves the second `WAITING`, increments `capacity_overflow_count == 1`, and serves both over two trips.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_door_physics.py tests/unit/test_capacity.py -v`
Expected: FAIL (`BOARDING` / `DOORS_CLOSING` / overflow logic not yet implemented).

- [ ] **Step 3: Implement full dynamic door state machine and capacity overflow in `src/elevator_sim/core/elevator.py`**

Implement the `DOORS_OPENING`, `BOARDING`, and `DOORS_CLOSING` branches in `Elevator.step()` and same-floor handling in `assign_call()`.

- [ ] **Step 4: Run full pytest suite and ruff check to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All tests across M0 + Phase 1 + Phase 2 PASS, `All checks passed!`.

- [ ] **Step 5: Commit and push Phase 2**

```powershell
git add src/elevator_sim/core/elevator.py tests/unit/test_door_physics.py tests/unit/test_capacity.py
git commit -m "feat(core): implement dynamic door physics, re-opening cap, and capacity overflow"
git push origin main
```

---

## Phase 3 (Task 3): `Building` Fleet Manager & Cached Frozen Snapshots (`building.py`)

**Files:**
- Create: `src/elevator_sim/core/building.py`
- Create: `tests/unit/test_building.py`

**Interfaces:**
- Consumes: `SimulationConfig` (`config.py`), `BuildingSnapshot`, `CallRequest` (`models.py`), `Elevator` (`elevator.py`).
- Produces in `src/elevator_sim/core/building.py`:
  - `Building`:
    - Constructor: `Building(config: SimulationConfig)` — initializes `elevators: list[Elevator]` at `config.resolved_initial_floors()`, `waiting_by_floor: dict[int, list[CallRequest]]`, and caches `_cached_config_summary = _freeze_value(config.summary_dict())` once (M0 Review M5 optimization).
    - Public methods: `get_elevator(elevator_id: int) -> Elevator`, `add_waiting_request(req: CallRequest) -> None`, `remove_waiting_request(req: CallRequest) -> None`, `active_waiting_count() -> int`, `to_snapshot(current_time_s: float) -> BuildingSnapshot`, `reset() -> None`.

- [ ] **Step 1: Write failing unit tests in `tests/unit/test_building.py` (TDD Red)**

Include concrete assertions for:
- `test_building_initializes_fleet_at_resolved_initial_floors`: tests both `default_building.json` (`(0, 0, 7, 14)`) and `stress_heavy_6elev.json` (`(0, 0, 0, 0, 0, 0)` with `min_floor=-2`).
- `test_waiting_floor_validation_and_queue_operations`: `add_waiting_request` accepts valid floors (including negative `-2`), tracks `active_waiting_count()`, removes cleanly via `remove_waiting_request` (idempotent if already removed), and raises `ValueError` if `src` or `target` is outside `[min_floor, max_floor]`.
- `test_get_elevator_bounds_check`: returns matching `Elevator` for `0..count-1` and raises `IndexError` for `-1` or `count`.
- `test_to_snapshot_is_frozen_and_caches_config_summary`: calling `to_snapshot()` twice yields deeply immutable `BuildingSnapshot`s sharing the exact cached `config_summary` object (`snap1.config_summary is snap2.config_summary`) without mutating live queues.
- `test_building_reset_restores_initial_state`: after moving elevators and adding waiting calls, `building.reset()` restores every elevator to its `resolved_initial_floors()` position, `IDLE`, `0` telemetry, and clears `waiting_by_floor`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_building.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'elevator_sim.core.building'`.

- [ ] **Step 3: Implement `src/elevator_sim/core/building.py`**

Implement `Building` cleanly with floor-bounds validation, cached frozen `config_summary`, `to_snapshot(current_time_s)`, and `reset()`.

- [ ] **Step 4: Run full pytest suite and ruff check to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All tests PASS, `All checks passed!`.

- [ ] **Step 5: Commit and push Phase 3**

```powershell
git add src/elevator_sim/core/building.py tests/unit/test_building.py
git commit -m "feat(core): add Building fleet manager with cached frozen snapshots"
git push origin main
```

---

## Phase 4 (Task 4): `SimulationRecorder`, `BenchmarkResult` & Ex3 Item 10 CSV Export (`recorder.py`)

**Files:**
- Create: `src/elevator_sim/core/recorder.py`
- Create: `tests/unit/test_recorder.py`

**Interfaces:**
- Consumes: `Building` (`building.py`), `CallEvent`, `CallEventType`, `CallRequest`, `CallState`, `StopEvent` (`models.py`), `SimulationConfig` (`config.py`).
- Produces in `src/elevator_sim/core/recorder.py`:
  - `BenchmarkResult(@dataclass(frozen=True, slots=True))`:
    - Fields: `algorithm_name: str`, `algorithm_version: str`, `config_hash: str`, `random_seed: int`, `total_requests: int`, `completed_requests: int`, `unserved_requests: int`, `avg_wait_time_s: float`, `p50_wait_time_s: float`, `p95_wait_time_s: float`, `max_wait_time_s: float`, `avg_ride_time_s: float`, `avg_total_time_s: float`, `p95_total_time_s: float`, `max_total_time_s: float`, `throughput_req_per_min: float`, `total_distance_m: float`, `total_stops: int`, `total_door_reopens: int`, `capacity_overflow_count: int`, `compute_time_ms: float`, `warnings_count: int`
    - Method: `to_dict() -> dict[str, Any]`
  - `SimulationRecorder`:
    - Public attributes: `call_events: list[CallEvent]`, `stop_events: list[StopEvent]`, `warnings: list[str]`
    - Public methods: `record_call_event(event: CallEvent) -> None`, `record_stop_event(event: StopEvent) -> None`, `record_warning(message: str) -> None`, `build_result(building: Building, requests: Sequence[CallRequest], algorithm_name: str, algorithm_version: str, sim_duration_s: float, compute_time_ms: float) -> BenchmarkResult`, `to_item10_csv_string() -> str`, `export_item10_csv(path: str | Path) -> None`, `reset() -> None`

### Ex3 Item 10 CSV Format (Exact Schema from Spec Section 6.9)
Header:
`event_type,time_s,request_id,src,target,passenger_count,elevator_id,stop_floor,boarded,alighted,dwell_s`
- Included events: `CALL` events (`CallEvent` with `event_type == CallEventType.CALL`) interleaved chronologically by `(time_s, kind_order, id)` with `STOP` events (`StopEvent`). (`BOARD` and `ALIGHT` internal events remain available in `call_events` for telemetry/replay without cluttering the Item 10 `CALL`/`STOP` log.)
- Formatting: `time_s` and `dwell_s` formatted cleanly (e.g., `f"{val:.2f}"`), empty string `""` for unused columns on each row type, UTF-8 encoding (`newline=""` with `csv.writer`).

- [ ] **Step 1: Write failing unit tests in `tests/unit/test_recorder.py` (TDD Red)**

Include concrete assertions for:
- `test_item10_csv_format_chronological_call_and_stop_rows`: feeds out-of-order `CALL` and `STOP` events (plus a `BOARD` event verifying it does not pollute Item 10 rows), checks exact CSV header, chronological sorting, `CALL` row column layout (`CALL,0.45,1,0,11,1,2,,,,`), and `STOP` row column layout (`STOP,1.95,,,,,2,0,3,0,4.20`).
- `test_item10_csv_utf8_file_export_and_reset`: exports to `tmp_path / "לוג_תוצאות.csv"`, reads back with `csv.DictReader`, verifies row counts, then calls `recorder.reset()` and confirms empty log.
- `test_benchmark_result_metrics_and_percentiles`: constructs completed + 1 unserved `CallRequest`s with known wait/ride/total times and fleet stats, asserts exact `avg`, `p50`, `p95`, `max`, `throughput_req_per_min`, `total_distance_m`, `total_stops`, `total_door_reopens`, `capacity_overflow_count`, and `to_dict()` JSON serializability.
- `test_benchmark_result_handles_empty_requests_safely`: 0 requests / 0 completed produces `0.0` metrics without raising `ZeroDivisionError` or `StatisticsError`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_recorder.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'elevator_sim.core.recorder'`.

- [ ] **Step 3: Implement `src/elevator_sim/core/recorder.py`**

Implement `BenchmarkResult` and `SimulationRecorder` (using linear-interpolation or sorted-index `p95` helper that handles `n >= 1` cleanly without needing external numpy).

- [ ] **Step 4: Run full pytest suite and ruff check to verify Green**

Run:
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: All tests PASS, `All checks passed!`.

- [ ] **Step 5: Commit and push Phase 4**

```powershell
git add src/elevator_sim/core/recorder.py tests/unit/test_recorder.py
git commit -m "feat(core): add SimulationRecorder, BenchmarkResult, and Item 10 CSV export"
git push origin main
```

---

## Phase 5 (Task 5): `SimulationEngine` Orchestrator, Override Guardrails, Public Exports & M1 Exit Gate (`engine.py`)

**Files:**
- Create: `src/elevator_sim/core/engine.py`
- Create: `tests/unit/test_engine.py`
- Modify: `src/elevator_sim/core/__init__.py`
- Modify: `tests/unit/test_presets_and_boundaries.py`
- Modify: `docs/MASTER_ROADMAP.md` (update M1 status to `Done` and Total to `28% Complete` only after all tests pass)

**Interfaces:**
- Consumes: `SimulationConfig` (`config.py`), `Building` (`building.py`), `Elevator` (`elevator.py`), `AllocationDecision`, `AllocatorProtocol`, `InvalidStopQueueOverrideWarning` (`interfaces.py`), `CallEvent`, `CallEventType`, `CallRequest`, `CallState`, `StopEvent` (`models.py`), `BenchmarkResult`, `SimulationRecorder` (`recorder.py`).
- Produces in `src/elevator_sim/core/engine.py`:
  - `validate_stop_queue_override(elevator: Elevator, new_request: CallRequest, override: Sequence[int], min_floor: int, max_floor: int) -> tuple[bool, str | None]`
  - `SimulationEngine`:
    - Constructor: `SimulationEngine(config: SimulationConfig, allocator: AllocatorProtocol, requests: Sequence[CallRequest] | None = None)`
    - Public attributes: `config`, `building`, `allocator`, `recorder`, `current_time_s`, `tick_count`, `is_finished`, `recent_events: deque[dict[str, Any]]`
    - Public methods: `step() -> None`, `run_headless() -> BenchmarkResult`, `inject_live_call(src: int, target: int, passenger_count: int = 1, weight_kg: float | None = None) -> CallRequest` (when `weight_kg is None`, defaults to `passenger_count * config.traffic.avg_passenger_weight_kg`), `reset(requests: Sequence[CallRequest] | None = None) -> None`, `get_ui_frame(is_playing: bool = False, speed: float = 1.0) -> dict[str, Any]`
- Updated `src/elevator_sim/core/__init__.py`: exports `AllocationDecision`, `AllocatorProtocol`, `InvalidStopQueueOverrideWarning`, `Elevator`, `Building`, `BenchmarkResult`, `SimulationRecorder`, `SimulationEngine` alongside M0 exports.

### Critical Engine & Guardrail Rules
1. **Fresh Request Clones on `reset()`:** `SimulationEngine` stores clean initial specs of `requests` and instantiates fresh `CallRequest` objects (all `PENDING`, timestamps `None`) on init and `reset()`, so running multiple algorithms sequentially or resetting a live simulation never leaks mutated `CallRequest` state across runs.
2. **Tick Order (`step()`):**
   - Release all pending calls with `call_time <= current_time_s + 1e-9` (using a `heapq` keyed by `(call_time, id)`).
   - For each released call: take `building.to_snapshot(current_time_s)`, call `allocator.allocate(req.to_snapshot(), building_snap)`, wrap `int` → `AllocationDecision`, validate `0 <= elevator_id < count` (raising `ValueError` if out of range), set `req.assigned_elevator_id`, `req.assignment_time = current_time_s`, `req.state = CallState.WAITING`, record `CallEvent(CALL, ...)`, add to `building.add_waiting_request(req)`, assign to `elevator`. If `decision.stop_queue_override is not None`, run `validate_stop_queue_override(...)`; if valid, call `elevator.set_stop_queue(override)`, else emit `warnings.warn(..., InvalidStopQueueOverrideWarning)` + `recorder.record_warning(...)` and keep default LOOK.
   - Call `allocator.on_tick(building.to_snapshot(current_time_s))` (only if requests remain active or elevator moving, or every tick while running).
   - Step every `elevator` by `dt_s`; for each `CallEvent(BOARD, ...)` remove request from `building.waiting_by_floor`; forward `StopEvent`s to `recorder.record_stop_event` and `CallEvent`s to `recorder.record_call_event`.
   - Advance `current_time_s = round((tick_count + 1) * dt_s, 9)` (avoids floating-point `0.05` drift!) and increment `tick_count`.
   - Termination check: all active calls `COMPLETED`, OR `current_time_s >= max_call_time + config.simulation.drain_timeout_s` (marking any remaining `PENDING`/`WAITING`/`ONBOARD` requests `UNSERVED`).
3. **`validate_stop_queue_override` Checks (Review Focus #5):**
   - Every floor is a strict `int` within `[min_floor, max_floor]`, with no consecutive duplicate floors.
   - Every `target` of `elevator.onboard` appears in `override`.
   - Every `req` in `elevator.assigned_waiting` (which includes `new_request`):
     - If `elevator` is currently `DOORS_OPENING`/`BOARDING` at `req.src` and eligible to board at this stop, `req.target` must appear in `override`.
     - Otherwise, `req.src` must appear at index `i` in `override` AND `req.target` must appear at some index `j > i` in `override`.
   - If `elevator.state in {ACCELERATING, CRUISING, DECELERATING}` and `override` is non-empty: `elevator.can_stop_at_floor(override[0])` must be `True` (or `override[0] == elevator.stop_queue[0]`).

- [ ] **Step 1: Write failing tests in `tests/unit/test_engine.py` and expand `tests/unit/test_presets_and_boundaries.py` (TDD Red)**

Include concrete assertions for:
- `test_headless_e2e_completes_all_requests_deterministically`: runs 6 multi-floor UP/DOWN/group calls across 3 elevators with a dummy round-robin allocator; verifies `result.completed_requests == 6`, `result.unserved_requests == 0`, `result.avg_total_time_s > result.avg_wait_time_s > 0`, Item 10 CSV has 6 `CALL` rows and `>= 6` `STOP` rows, and calling `engine.reset()` + `engine.run_headless()` yields the exact same `BenchmarkResult` and CSV string.
- `test_allocator_int_return_wraps_cleanly_and_out_of_range_id_raises`: plain `int` allocator succeeds; returning `elevator_id = 99` raises `ValueError`.
- `test_valid_stop_queue_override_is_honored` *(Review Focus #5)*: allocator returns `AllocationDecision(elevator_id=0, stop_queue_override=[5, 2, 7])` when safe; verifies elevator follows `[5, 2, 7]`.
- `test_invalid_stop_queue_overrides_warn_and_fallback` *(Review Focus #5)*: tests 5 invalid override cases (missing onboard target, `target` placed before `src`, out-of-bounds floor `99`, consecutive duplicate `[2, 2, 5]`, and breaking braking-commit distance); asserts each triggers `InvalidStopQueueOverrideWarning`, increments `recorder.warnings`, falls back to LOOK, and still completes 100% of calls.
- `test_inject_live_call_assigns_immediately_and_completes`: steps engine partway, calls `engine.inject_live_call(src=0, target=8, passenger_count=2)`, verifies immediate `assigned_elevator_id is not None`, `CallState.WAITING`, then finishes simulation and verifies `completed_requests` includes the live call.
- `test_on_tick_receives_frozen_snapshot_every_tick`: verifies `on_simulation_start` runs on init/reset and `on_tick` receives frozen `BuildingSnapshot` each tick.
- `test_drain_timeout_marks_remaining_calls_unserved`: uses tiny `drain_timeout_s=1.0` with a high floor trip (`0 -> 14`), verifies `is_finished` becomes `True` cleanly and uncompleted request ends as `CallState.UNSERVED` with `unserved_requests == 1`.
- `test_get_ui_frame_shape_is_json_serializable`: calls `json.dumps(engine.get_ui_frame(is_playing=True, speed=2.0))` and verifies expected Spec Section 7.3 keys (`t`, `is_playing`, `speed`, `is_finished`, `active_allocator`, `elevators`, `waiting_requests`, `recent_events`, `metrics`).
- Update `test_core_public_exports` in `tests/unit/test_presets_and_boundaries.py` to check all M1 public symbols on `elevator_sim.core`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\pytest.exe tests/unit/test_engine.py tests/unit/test_presets_and_boundaries.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'elevator_sim.core.engine'` / `ImportError`).

- [ ] **Step 3: Implement `src/elevator_sim/core/engine.py` and update `src/elevator_sim/core/__init__.py`**

Implement `validate_stop_queue_override` and `SimulationEngine` cleanly, and export all M1 public classes/protocols in `src/elevator_sim/core/__init__.py`.

- [ ] **Step 4: Run full M1 verification gate**

Run:
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
Expected: 100% of tests across all M0 + M1 unit & boundary test files PASS with zero skips/errors, and `ruff` reports `All checks passed!`.

- [ ] **Step 5: Update `docs/MASTER_ROADMAP.md` M1 status, commit, and push**

Update `docs/MASTER_ROADMAP.md` Master Progress Table: M1 status `Not Started` → `Done`, Total `10% Complete` → `28% Complete`, then:
```powershell
git add src/elevator_sim/core/__init__.py src/elevator_sim/core/engine.py tests/unit/test_engine.py tests/unit/test_presets_and_boundaries.py docs/MASTER_ROADMAP.md
git commit -m "feat(m1): add SimulationEngine, override guardrails, core exports, and close M1"
git push origin main
git status
```
Expected: Clean working tree (`nothing to commit, working tree clean`).
