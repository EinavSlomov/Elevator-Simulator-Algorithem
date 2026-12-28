# Simulator Core Unit Testing, Code Review & Perfection Roadmap

**Date:** 2026-12-02  
**Scope:** Core discrete-time simulator package ([src/elevator_sim/core/](../../src/elevator_sim/core/__init__.py)) and its unit/integration verification suites ([tests/unit/](../../tests/unit), [test_item10_reconciliation.py](../../tests/integration/test_item10_reconciliation.py), [test_multi_fleet_stress.py](../../tests/integration/test_multi_fleet_stress.py))  
**Method:** Direct source audit (`config.py`, `models.py`, `interfaces.py`, `building.py`, `elevator.py`, `engine.py`, `recorder.py`), independent read-only subagent review (`Simulator Core Reviewer`), full unit/integration test execution, and Python AST statement-level execution tracing across all 11 core simulator unit test files.

---

## 1. Test & Statement-Coverage Baseline

### 1.1 Suite Execution Results
- **Full Unit Test Suite (`pytest tests/unit -v`):** **183 passed** in `26.34 s` (`0` failed, `0` skipped).
- **Simulator Physics & Item 10 Reconciliation Integration (`pytest tests/integration/test_item10_reconciliation.py tests/integration/test_multi_fleet_stress.py -v`):** **63 passed** in `18.50 s` (`0` failed, `0` skipped).

### 1.2 Core Module Statement Coverage (`tests/unit` Core Modules, `107 passed` in `32.63 s`)

Measured via `sys.settrace` over `ast.stmt` statement-header lines during execution of the 11 core simulator unit test files (`test_allocator_base.py`, `test_building.py`, `test_capacity.py`, `test_config.py`, `test_door_physics.py`, `test_edge_cases_and_invariants.py`, `test_elevator_physics.py`, `test_engine.py`, `test_models.py`, `test_presets_and_boundaries.py`, `test_recorder.py`):

| Module | Executed / Total Stmts | Coverage | Uncovered Line Numbers |
|---|---:|---:|---|
| [__init__.py](../../src/elevator_sim/core/__init__.py) | 8 / 8 | 100.0% | `—` |
| [building.py](../../src/elevator_sim/core/building.py) | 52 / 52 | 100.0% | `—` |
| [config.py](../../src/elevator_sim/core/config.py) | 107 / 107 | 100.0% | `—` |
| [interfaces.py](../../src/elevator_sim/core/interfaces.py) | 24 / 24 | 100.0% | `—` |
| [recorder.py](../../src/elevator_sim/core/recorder.py) | 98 / 98 | 100.0% | `—` |
| [models.py](../../src/elevator_sim/core/models.py) | 181 / 182 | 99.5% | `284` |
| [engine.py](../../src/elevator_sim/core/engine.py) | 213 / 220 | 96.8% | `118, 145, 220, 221, 269, 297, 357` |
| [elevator.py](../../src/elevator_sim/core/elevator.py) | 406 / 452 | 89.8% | `99, 103, 106, 163, 227, 228, 230, 252-254, 267-273, 320, 321, 340, 345-348, 366-372, 405, 406, 418, 419, 627, 664, 665, 676, 685-688, 716, 717, 730` |
| **Total Core Package** | **1,089 / 1,143** | **95.3%** | **54 uncovered statements** |

---

## 2. What Is Already Strong

- **Strict Immutable Config & Canonical Hashing ([config.py](../../src/elevator_sim/core/config.py)):** Frozen Pydantic v2 models (`extra="forbid"`, `allow_inf_nan=False`, `StrictInt`), cross-field group/weight capacity invariants, and deterministic `config_hash()` normalizing `initial_floors=None` against explicit lobby floors (`100%` core unit statement coverage).
- **Deep Snapshot Isolation ([models.py](../../src/elevator_sim/core/models.py), [building.py](../../src/elevator_sim/core/building.py)):** Recursive `_freeze_value()` (`MappingProxyType`, `tuple`, `frozenset`, `bytes`) plus cached `_cached_config_summary` isolate allocators from live state while avoiding per-tick SHA-256 recomputation.
- **Drift-Free Clock & Atomic Dispatch ([engine.py](../../src/elevator_sim/core/engine.py)):** `current_time_s = round(tick_count * dt, 9)` eliminates floating-point drift, and `_dispatch_request()` invokes `allocator.allocate(...)` before mutating `Building.waiting_by_floor`.
- **3-Leg LOOK Routing & Runtime Fallback ([elevator.py](../../src/elevator_sim/core/elevator.py)):** Separates reachable Leg 1 stops, counter-direction Leg 2 stops, and deferred Leg 3 stops while catching braking-commit violations and capacity overflows cleanly across normal runs.
- **Enforced Layer Boundaries ([test_presets_and_boundaries.py](../../tests/unit/test_presets_and_boundaries.py)):** AST checks guarantee `core/` stays free of web, network, hardware, and UI runtime dependencies.

---

## 3. Code Review Findings (`src/elevator_sim/core/`)

### P0 — Critical Correctness & Kinematics Bugs

#### C1. Phantom Re-Stop & Double Overflow on `stop_queue_override` with Full Car at Open Door
- **Locations:** `validate_stop_queue_override` ([engine.py:127-166](../../src/elevator_sim/core/engine.py#L127-L166)), `Elevator._step_doors_closing` ([elevator.py:611-641](../../src/elevator_sim/core/elevator.py#L611-L641))
- **Root Cause:** When `at_open_door` (`DOORS_OPENING` or `BOARDING`) is `True` at `cur_floor` and `new_request` (`src == cur_floor`) exceeds remaining capacity (`can_board_now == False`), `validate_stop_queue_override` falls through to the directional-pair loop (`engine.py:148-164`). Passing `stop_queue_override=[cur_floor, ..., target]` lets index `0` (`floors[0] == cur_floor`) satisfy `has_valid_pair = True`.
  - During `BOARDING`, `new_request` overflows (`_deferred_ids.add(req.id)`, `capacity_overflow_count += 1`).
  - At the end of `DOORS_CLOSING` (`elevator.py:611-638`), `_has_directional_pair` still matches `[cur_floor, ..., target]`, line `630` retains `cur_floor` because `req` remains in `assigned_waiting`, and lines `637-638` see `abs(next_y - position_m) <= _POSITION_EPS_M` and immediately call `_arrive_at_stop(next_y, doors_cfg)` at the **same floor**.
- **Impact:** Duplicate open-door cycle while still full, phantom `StopEvent`, inflated `total_stops`, and double-counted `capacity_overflow_count` before reverting to LOOK.
- **Fix:** In `validate_stop_queue_override`, when `at_open_door and req.src == cur_floor and not can_board_now`, require `idx > 0` (`floors[idx] == cur_floor` on a *subsequent* return visit after leaving `cur_floor`), rejecting `floors[0] == cur_floor` alone as proof of a valid deferred pickup.

#### C2. Speed-Unchecked Floor Snapping / Overshoot Teleportation in `_step_motion`
- **Locations:** `Elevator._step_motion` ([elevator.py:356](../../src/elevator_sim/core/elevator.py#L356), [383-393](../../src/elevator_sim/core/elevator.py#L383-L393), [404-406](../../src/elevator_sim/core/elevator.py#L404-L406), [417-419](../../src/elevator_sim/core/elevator.py#L417-L419)), `Elevator._arrive_at_stop` ([elevator.py:424-441](../../src/elevator_sim/core/elevator.py#L424-L441))
- **Root Cause:** Line `356` properly guards stationary/slow arrivals with `abs(self.velocity_mps) <= a_max * dt + 0.05`. However, arrival checks inside `DECELERATING` (`389`), `ACCELERATING` (`404`), and `CRUISING` (`417`) only evaluate `(target_m - new_pos) * sign <= _POSITION_EPS_M` with **no velocity bound**, and `DECELERATING` caps `a_applied` at `2.0 * a_max` (`384`). Notice lines `405-406` and `418-419` are also uncovered in core unit tests.
- **Impact:** If a fast-moving car overshoots a close stop (for instance after direct `set_stop_queue` or aggressive `(max_speed_mps, acceleration_mps2, dt_s, floor_height_m)` settings), `(target_m - new_pos) * sign` turns negative and `_arrive_at_stop` instantaneously zeros arbitrary velocity and snaps `position_m = target_m`.
- **Fix:** Enforce a physical arrival velocity bound (`abs(new_v) <= a_applied * dt + 0.05`) on arrival transitions (using exact sub-step braking intersection when crossing slowly), and allow unphysical high-speed overshoots to decelerate smoothly to zero and reverse rather than teleporting.

#### C3. `_resolve_departure_direction` Can Return `Direction.IDLE` with Non-Empty `onboard`
- **Locations:** `Elevator._resolve_departure_direction` ([elevator.py:675-688](../../src/elevator_sim/core/elevator.py#L675-L688)) — currently uncovered lines `676, 685-688`
- **Root Cause:** Line `681` checks `req.target > cur_floor if self.direction == Direction.UP else req.target < cur_floor`. If `self.direction` is `Direction.IDLE` when `_enter_boarding` resolves departure with onboard passengers (for example, after direct state/queue setup or mid-stop queue reset), the `else` branch filters `req.target < cur_floor`, finds `ahead` non-empty, and line `686` returns `self.direction` (`Direction.IDLE`) instead of `Direction.DOWN`.
- **Impact:** `_stop_departure_dir` remains `Direction.IDLE`, allowing opposing `UP` hall callers to board first (`elevator.py:713-717`) and carry `DOWN` onboard passengers away from their destination.
- **Fix:** Check `if self.direction in (Direction.UP, Direction.DOWN):` before scanning `ahead`, falling back directly to `first_onboard.target > cur_floor` (`687-688`) whenever `self.direction is Direction.IDLE`.

---

### P1 — Important Edge Cases, Lifecycle & Clean-Architecture Gaps

#### I1. Early Dispatch via `+ 1e-9` Tolerance Can Violate `assignment_time >= call_time`
- **Locations:** `SimulationEngine.step` ([engine.py:361-363](../../src/elevator_sim/core/engine.py#L361-L363)), `_dispatch_request` ([engine.py:310](../../src/elevator_sim/core/engine.py#L310)), `CallRequest` ([models.py:186-210](../../src/elevator_sim/core/models.py#L186-L210))
- **Problem:** Popping `_pending_heap` with `<= self.current_time_s + 1e-9` dispatches requests whose `call_time` lies in `(current_time_s, current_time_s + 1e-9]` slightly before `call_time`, recording `assignment_time = current_time_s < call_time` and potentially producing `req.wait_time < 0.0` if boarded on that tick during `BOARDING`.
- **Fix:** Restrict dispatch tolerance to float-grid representation slack without popping strictly future fractional times ahead of `current_time_s`, or clamp recorded `assignment_time`/`pickup_time` via `max(event_time, req.call_time)`.

#### I2. `validate_stop_queue_override` Ignores Imminent Reopen During `DOORS_CLOSING`
- **Locations:** [engine.py:87, 132-138](../../src/elevator_sim/core/engine.py#L87) vs `Elevator._step_doors_closing` ([elevator.py:570-580](../../src/elevator_sim/core/elevator.py#L570-L580))
- **Problem:** `at_open_door` excludes `ElevatorState.DOORS_CLOSING`, so `validate_stop_queue_override` assumes a newly assigned request at `cur_floor` cannot board immediately — even though `_step_doors_closing` *will* reopen the doors and board it whenever it fits and `door_reopen_count_this_stop < max_door_reopens`.
- **Fix:** Either model the `DOORS_CLOSING` reopen budget explicitly inside `validate_stop_queue_override` or document that overrides during `DOORS_CLOSING` must still preserve the return pair (`cur_floor -> ... -> target`) until LOOK takes over cleanly.

#### I3. Post-Timeout `inject_live_call()` Deadlocks Early Termination
- **Locations:** `SimulationEngine.inject_live_call` ([engine.py:254-284](../../src/elevator_sim/core/engine.py#L254-L284)), `SimulationEngine.step` ([engine.py:394-409](../../src/elevator_sim/core/engine.py#L394-L409))
- **Problem:** Hitting `drain_deadline` marks open requests `CallState.UNSERVED` (`406-408`) without clearing elevator queues (`assigned_waiting`, `onboard`, `stop_queue`) or `building.waiting_by_floor`. Calling `inject_live_call()` afterward clears `self.is_finished = False` (`283`), causing `all(req.state is CallState.COMPLETED ...)` (`394-396`) to stay permanently `False` until a second full `drain_timeout_s` elapses.
- **Fix:** Reject `inject_live_call()` after drain-timeout termination with a clear `RuntimeError` (or treat terminal states `{COMPLETED, UNSERVED}` consistently and purge timed-out calls from physical queues).

#### I4. `SimulationRecorder.build_result()` Telemetry Blind Spots on Partial / Timed-Out Runs
- **Locations:** [recorder.py:123-168](../../src/elevator_sim/core/recorder.py#L123-L168)
- **Problem:** `build_result()` partitions only `COMPLETED` vs `UNSERVED`: mid-run inspections silently omit `PENDING`/`WAITING`/`ONBOARD` calls (`completed + unserved < total_requests`), and `UNSERVED` requests that already boarded (`pickup_time is not None`) contribute `0` signal to wait statistics, making overloaded timed-out runs look artificially fast on wait time.
- **Fix:** Expose explicit counts (`in_flight_requests` or enforce terminal assertion) and consider reporting censored wait metrics (`unserved_boarded_count` / lower-bound wait time).

#### I5. Missing `dt` Guard in `Elevator.step()` & Unscaled Millimeter Tolerances
- **Locations:** [elevator.py:19-21, 305-340](../../src/elevator_sim/core/elevator.py#L305-L340), `BuildingConfig.floor_height_m` ([config.py:50](../../src/elevator_sim/core/config.py#L50))
- **Problem:** Direct callers of `Elevator.step(dt, ...)` bypass `SimulationSettings`' `[0.01, 0.2]` constraint; `dt <= 0` or `NaN` silently corrupts position/timers. Meanwhile, `BuildingConfig.floor_height_m` accepts any float `> 0.0`, so sub-centimeter floor heights collapse below `_POSITION_EPS_M = 0.01`.
- **Fix:** Validate `math.isfinite(dt) and dt > 0.0` at entry to `Elevator.step()`, and set a realistic physical lower bound on `BuildingConfig.floor_height_m` (e.g. `ge=1.0`) or derive tolerances relative to `floor_height_m`.

#### I6. Encapsulation Leaks, Duplication & Mixed Responsibilities
- **Private Attribute Coupling:** `validate_stop_queue_override` reaches into `elevator._stop_departure_dir` and `elevator._deferred_ids` ([engine.py:112, 135](../../src/elevator_sim/core/engine.py#L112)), while tests must inspect `engine._all_requests` ([test_edge_cases_and_invariants.py:136](../../tests/unit/test_edge_cases_and_invariants.py#L136)) due to missing read-only public properties.
- **Duplicated Logic & Test Scaffolding in `Elevator`:** `_standalone_calls` ([elevator.py:78, 158-170, 217-230, 267-273](../../src/elevator_sim/core/elevator.py#L217-L230)) duplicates the `assigned_waiting` 3-leg LOOK loop and accounts for 11 uncovered lines; `_has_directional_pair` ([elevator.py:650-657](../../src/elevator_sim/core/elevator.py#L650-L657)) is duplicated inside `validate_stop_queue_override` ([engine.py:148-157](../../src/elevator_sim/core/engine.py#L148-L157)).
- **UI Frame Serialization Inside Core Engine:** `SimulationEngine.get_ui_frame()` ([engine.py:428-484](../../src/elevator_sim/core/engine.py#L428-L484)) couples `core/` to WebSocket UI concerns (`is_playing`, `speed`, 4-decimal formatting, alert strings).
- **`CallRequest.state` Validation Gap:** `CallRequest.__post_init__` ([models.py:174-199](../../src/elevator_sim/core/models.py#L174-L199)) does not validate `CallState(self.state)` (unlike `CallEvent` normalizing `CallEventType` at [models.py:277](../../src/elevator_sim/core/models.py#L277)).

---

### P2 — Performance, Scalability & Physical Fidelity Polish

#### O1. Per-Tick `O(N)` Completion Scans & Unconditional 20 Hz Snapshot Churn
- **Locations:** [engine.py:365, 394-396, 430-432](../../src/elevator_sim/core/engine.py#L365), [building.py:93-108](../../src/elevator_sim/core/building.py#L93-L108), [elevator.py:115-122, 751-771](../../src/elevator_sim/core/elevator.py#L751-L771)
- **Detail:** Once `_pending_heap` empties, `step()` walks all `N` requests every tick (`394-396`) even while cars remain active, and unconditionally constructs frozen `BuildingSnapshot` / `ElevatorSnapshot` / `CallRequestSnapshot` tuples for `allocator.on_tick(...)` (`365`) even when `on_tick` is a no-op (`FCFS`, `Nearest`, `SCANLook`, `SmartDD`). In `Elevator`, `current_passenger_count()` and `current_weight_kg()` rescan `self.onboard` on every fit check.
- **Fix:** Short-circuit completion checks via `all_elevators_idle` or an incremental `_completed_count`, skip `to_snapshot()` when an allocator does not override `Allocator.on_tick`, and cache onboard passenger/kg running totals.

#### O2. Unbounded `SimulationRecorder.call_events` Memory Growth
- **Locations:** [recorder.py:91-93, 174-176](../../src/elevator_sim/core/recorder.py#L91-L93)
- **Detail:** `SimulationRecorder` stores every `CALL`, `BOARD`, and `ALIGHT` `CallEvent` (`3 * N`) in memory even though `to_item10_csv_string()` discards `BOARD`/`ALIGHT` and `build_result()` ignores `call_events`. Offering a lightweight `record_boarding_events: bool = False` option bounds memory on large stress sweeps.

#### O3. Minor Kinematics & Edge-Case Refinements
- **Pluggable Motion Profile:** Extract motion integration out of `Elevator._step_motion` so trapezoidal acceleration can optionally swap to jerk-limited (S-curve) kinematics without touching LOOK or door logic.
- **Zero-Dwell & Door-Reopen Sub-Tick Alignment:** Document/refine the `1 * dt` minimum dwell when `min_dwell_s=0.0` ([elevator.py:545-556](../../src/elevator_sim/core/elevator.py#L545-L556)) and 1-tick pause when triggering reopen inside `_step_doors_closing` ([576-580](../../src/elevator_sim/core/elevator.py#L576-L580)).
- **Explicit Empty-Queue Lifecycle Docs:** Clarify why `step()` leaves `is_finished=False` on empty initial requests (for live kiosk injection) whereas `run_headless()` finishes immediately ([engine.py:393, 414-415](../../src/elevator_sim/core/engine.py#L393)).

---

## 4. Prioritized "Path to Perfection" Action Plan

| Phase | Target Findings | Concrete Engineering Work | Exit Criterion |
|---|---|---|---|
| **S1: P0 Correctness & Safety** | **C1, C2, C3** | Fix `at_open_door` `idx > 0` override guard in `validate_stop_queue_override`; add arrival velocity bounds & clean overshoot reversal in `Elevator._step_motion`; guard `self.direction` in `_resolve_departure_direction`. Add targeted unit reproducers for all 3 bugs. | Zero double-overflows, zero velocity teleports, zero wrong-direction onboard captures; regression tests pass across `seed=0..29`. |
| **S2: P1 Invariants & Boundary Tests** | **I1–I5** + Coverage Gaps | Enforce `assignment_time >= call_time` (`I1`), clarify/handle `DOORS_CLOSING` override reopen (`I2`), guard post-timeout `inject_live_call()` (`I3`), add `in_flight_requests` (`I4`), validate `dt` & `floor_height_m >= 1.0` (`I5`). Add unit tests for `dt_s ∈ {0.01, 0.2}`, `engine.reset(requests=...)`, `models.py:284`, and uncovered lines in `elevator.py` & `engine.py`. | Core AST statement coverage increases from **95.3%** to **>= 98.5%**, covering `engine.py:220-221, 269, 297, 357` and `elevator.py:366-372, 405-419, 664-688`. |
| **S3: Clean Architecture & Hot-Loop Speed** | **I6, O1, O2** | Expose read-only `Elevator.stop_departure_direction`, `Elevator.deferred_request_ids`, and `SimulationEngine.requests`; unify `_has_directional_pair`; remove `_standalone_calls` duplication in `Elevator`; extract UI frame serialization out of `SimulationEngine`; optimize `_completed_count` and lazy `on_tick()` snapshots. | Zero private cross-module reads (`_deferred_ids`, `_all_requests`), >= 25% faster headless ticks on large sweeps, `test_presets_and_boundaries.py` green. |
| **S4: Physics Fidelity & Regression Gate** | **O3** + CI | Extract `MotionProfile` strategy (supporting trapezoidal & optional jerk-limited S-curve), add optional `record_boarding_events` flag to `SimulationRecorder`, and add minimum core unit-coverage & property-based physics checks to verification suite. | Deterministic conservation (`boarded == alighted == total_pax`) verified across all profiles, `dt` bounds, and motion modes. |
